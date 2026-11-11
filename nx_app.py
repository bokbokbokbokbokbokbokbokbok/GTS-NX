# GeoNX standalone Streamlit app
# 2D linear elastic staged analysis; not validated as GTS NX nonlinear results.
from __future__ import annotations


# ---------- model ----------
import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
import numpy as np

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

class Material(StrictModel):
    name: str
    E: float = Field(gt=0, description="kPa")
    nu: float = Field(gt=-1, lt=0.499)
    gamma: float = Field(ge=0, description="kN/m³")

class Element(StrictModel):
    id: int = Field(gt=0)
    kind: Literal["triangle", "beam", "truss"]
    nodes: list[int]
    material: str
    group: str
    thickness: float = Field(default=1, gt=0)
    area: float = Field(default=1, gt=0)
    inertia: float = Field(default=1, gt=0)
    embedded: bool = False
    initial_stress: tuple[float, float, float] = (0, 0, 0)

class Stage(StrictModel):
    name: str
    activate: list[str] = Field(default_factory=list)
    deactivate: list[str] = Field(default_factory=list)
    material_changes: dict[str, str] = Field(default_factory=dict)
    load_factor: float = 1
    reset_displacement: bool = False

class Model(StrictModel):
    schema_version: Literal[1] = 1
    name: str
    units: Literal["m-kN-kPa"] = "m-kN-kPa"
    analysis: Literal["linear-elastic-plane-strain"] = "linear-elastic-plane-strain"
    nodes: dict[int, tuple[float, float]]
    materials: dict[str, Material]
    elements: list[Element]
    constraints: dict[int, list[Literal["x", "y", "r"]]]
    nodal_loads: dict[int, tuple[float, float]] = Field(default_factory=dict)
    stages: list[Stage]
    probes: dict[str, int] = Field(default_factory=dict)
    metadata: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_mesh(self):
        if not self.nodes or not self.elements or not self.stages:
            raise ValueError("절점·요소·시공단계가 필요합니다.")
        if len(self.nodes)>30000 or len(self.elements)>60000:
            raise ValueError("웹 계산 한도: 절점 30,000개 / 요소 60,000개")
        ids=[e.id for e in self.elements]
        if len(ids)!=len(set(ids)): raise ValueError("요소 번호가 중복됩니다.")
        used=set()
        for e in self.elements:
            count=3 if e.kind=="triangle" else 2
            if len(e.nodes)!=count or len(set(e.nodes))!=count:
                raise ValueError(f"요소 {e.id}: 절점 개수가 잘못되었습니다.")
            if e.material not in self.materials or any(n not in self.nodes for n in e.nodes):
                raise ValueError(f"요소 {e.id}: 재료 또는 절점 참조가 없습니다.")
            p=np.array([self.nodes[n] for n in e.nodes])
            if e.kind=="triangle":
                if np.linalg.det(np.array([p[1]-p[0],p[2]-p[0]]))<=1e-12:
                    raise ValueError(f"요소 {e.id}: 반시계 방향이 아니거나 면적이 0입니다.")
            elif np.linalg.norm(p[1]-p[0])<=1e-8:
                raise ValueError(f"요소 {e.id}: 길이가 0입니다.")
            if e.embedded and e.kind!="truss": raise ValueError("매입 연결은 트러스만 지원합니다.")
            used.update(e.nodes)
        groups={e.group for e in self.elements}; active=set()
        for s in self.stages:
            refs=set(s.activate+s.deactivate)|set(s.material_changes)
            if refs-groups: raise ValueError(f"{s.name}: 존재하지 않는 요소망세트 {refs-groups}")
            if set(s.activate)&set(s.deactivate): raise ValueError("동시 활성·비활성화는 불가합니다.")
            if set(s.activate)&active or set(s.deactivate)-active:
                raise ValueError(f"{s.name}: 세트 활성 상태를 확인하세요.")
            active.update(s.activate); active.difference_update(s.deactivate)
            if not active: raise ValueError(f"{s.name}: 활성 요소가 없습니다.")
            if set(s.material_changes)-active: raise ValueError("활성 재료만 변경할 수 있습니다.")
            if any(v not in self.materials for v in s.material_changes.values()):
                raise ValueError("변경 재료가 없습니다.")
        for n,axes in self.constraints.items():
            if n not in used or not axes: raise ValueError("경계조건 참조가 잘못되었습니다.")
        for n in set(self.nodal_loads)|set(self.probes.values()):
            if n not in used: raise ValueError(f"하중·관측점 {n}이 요소에 연결되지 않았습니다.")
        return self

    def to_json(self):
        return json.dumps(self.model_dump(mode="json"),ensure_ascii=False,indent=2)


# ---------- solver ----------
"""Small-strain linear staged FEM. Tension-positive stress; Y upward.
CST soil, Euler-Bernoulli beams, barycentric embedded trusses. Activations
are stress-free; material changes preserve accumulated element stress/force.
This is neither a plasticity solver nor a GTS emulator.
"""
import warnings
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import MatrixRankWarning,spsolve

class AnalysisError(ValueError): pass

def constitutive(E,nu):
    return E/((1+nu)*(1-2*nu))*np.array([[1-nu,nu,0],[nu,1-nu,0],[0,0,(1-2*nu)/2]])

def triangle_matrix(p):
    x,y=p[:,0],p[:,1]
    area2=np.linalg.det(np.array([p[1]-p[0],p[2]-p[0]]))
    b=np.roll(y,-1)-np.roll(y,-2); c=np.roll(x,-2)-np.roll(x,-1)
    B=np.zeros((3,6)); B[0,0::2]=b; B[1,1::2]=c; B[2,0::2]=c; B[2,1::2]=b
    return B/area2,area2/2

def beam_matrix(p,E,A,I):
    delta=p[1]-p[0]; L=np.linalg.norm(delta); c,s=delta/L
    R=np.array([[c,s,0],[-s,c,0],[0,0,1]])
    T=np.zeros((6,6)); T[:3,:3]=R; T[3:,3:]=R
    k=np.array([
        [E*A/L,0,0,-E*A/L,0,0],
        [0,12*E*I/L**3,6*E*I/L**2,0,-12*E*I/L**3,6*E*I/L**2],
        [0,6*E*I/L**2,4*E*I/L,0,-6*E*I/L**2,2*E*I/L],
        [-E*A/L,0,0,E*A/L,0,0],
        [0,-12*E*I/L**3,-6*E*I/L**2,0,12*E*I/L**3,-6*E*I/L**2],
        [0,6*E*I/L**2,2*E*I/L,0,-6*E*I/L**2,4*E*I/L]])
    return T.T@k@T,T

def solve(model:Model,progress=None):
    ids=sorted(model.nodes); index={n:i for i,n in enumerate(ids)}
    rotations=sorted({n for e in model.elements if e.kind=="beam" for n in e.nodes})
    rot={n:2*len(ids)+i for i,n in enumerate(rotations)}; ndof=2*len(ids)+len(rot)
    trans=lambda n:[2*index[n],2*index[n]+1]
    hosts=[(e,np.array([model.nodes[n] for n in e.nodes])) for e in model.elements if e.kind=="triangle"]
    def embedded_weights(n):
        point=np.array(model.nodes[n]); candidates=[]
        for e,p in hosts:
            if np.any(point<p.min(axis=0)-1e-7) or np.any(point>p.max(axis=0)+1e-7): continue
            w=np.linalg.solve(np.vstack([p.T,np.ones(3)]),np.r_[point,1])
            if min(w)>=-1e-7: candidates.append((e.id,e.nodes,w))
        if not candidates: raise AnalysisError(f"매입 트러스 절점 {n}의 지반 요소가 없습니다.")
        return candidates
    host_options={n:embedded_weights(n) for e in model.elements if e.embedded for n in e.nodes}
    fixed=set()
    for n,axes in model.constraints.items():
        for ax in axes:
            if ax=="r":
                if n not in rot: raise AnalysisError(f"절점 {n}에 회전 자유도가 없습니다.")
                fixed.add(rot[n])
            else: fixed.add(trans(n)[ax=="y"])
    active=set(); current_material={e.id:e.material for e in model.elements}
    stress={}; forces={}; u=np.zeros(ndof); reference=u.copy(); results=[]
    for stage_number,stage in enumerate(model.stages):
        active.update(stage.activate); active.difference_update(stage.deactivate)
        selected=[e for e in model.elements if e.group in active]; active_ids={e.id for e in selected}
        for e in selected:
            if e.group in stage.activate:
                stress[e.id]=np.array(e.initial_stress,float)
                forces[e.id]=np.zeros(4 if e.kind=="truss" else 6)
            if e.group in stage.material_changes: current_material[e.id]=stage.material_changes[e.group]
        rows=[]; cols=[]; values=[]; ext=np.zeros(ndof); internal=np.zeros(ndof); assembled=[]
        for e in selected:
            mat=model.materials[current_material[e.id]]; p=np.array([model.nodes[n] for n in e.nodes])
            local_dofs=[d for n in e.nodes for d in trans(n)]; mapping=np.eye(len(local_dofs))
            if e.kind=="triangle":
                B,area=triangle_matrix(p); D=constitutive(mat.E,mat.nu)
                ke=B.T@D@B*area*e.thickness; fi=B.T@stress[e.id]*area*e.thickness
                body=np.tile([0,-mat.gamma*area*e.thickness/3],3); aux=(B,D)
            elif e.kind=="beam":
                local_dofs=[d for n in e.nodes for d in (*trans(n),rot[n])]; mapping=np.eye(6)
                ke,aux=beam_matrix(p,mat.E,e.area,e.inertia); fi=forces[e.id]; body=np.zeros(6)
            else:
                delta=p[1]-p[0]; L=np.linalg.norm(delta); c,s=delta/L; v=np.array([-c,-s,c,s])
                ke=mat.E*e.area/L*np.outer(v,v); fi=forces[e.id]; body=np.zeros(4); aux=v
                if e.embedded:
                    choices=[]
                    for n in e.nodes:
                        valid=[h for h in host_options[n] if h[0] in active_ids]
                        if not valid: raise AnalysisError(f"{stage.name}: 매입 연결 지반이 굴착되었습니다.")
                        choices.append(valid[0])
                    local_dofs=sorted({d for _,ns,_ in choices for n in ns for d in trans(n)})
                    loc={d:i for i,d in enumerate(local_dofs)}; mapping=np.zeros((4,len(local_dofs)))
                    for end,(_,ns,weights) in enumerate(choices):
                        for n,w in zip(ns,weights):
                            for axis,d in enumerate(trans(n)): mapping[2*end+axis,loc[d]]+=w
            global_k=mapping.T@ke@mapping; dofs=np.array(local_dofs)
            rows.extend(np.repeat(dofs,len(dofs))); cols.extend(np.tile(dofs,len(dofs))); values.extend(global_k.ravel())
            np.add.at(ext,dofs,mapping.T@body); np.add.at(internal,dofs,mapping.T@fi)
            assembled.append((e,dofs,mapping,ke,aux))
        for n,(fx,fy) in model.nodal_loads.items(): ext[trans(n)]+=np.array([fx,fy])*stage.load_factor
        K=coo_matrix((values,(rows,cols)),shape=(ndof,ndof)).tocsr(); diag=K.diagonal()
        live=np.flatnonzero(np.abs(diag)>0); dormant=np.flatnonzero(diag==0)
        if np.any(np.abs(ext[dormant])>1e-9): raise AnalysisError(f"{stage.name}: 비활성 절점에 하중이 있습니다.")
        free=np.array(sorted(set(live)-fixed),dtype=int)
        if not len(free): raise AnalysisError("구속되지 않은 활성 자유도가 없습니다.")
        rhs=ext-internal; du=np.zeros(ndof)
        with warnings.catch_warnings():
            warnings.simplefilter("error",MatrixRankWarning)
            try: du[free]=spsolve(K[free][:,free],rhs[free])
            except (MatrixRankWarning,RuntimeError) as exc:
                raise AnalysisError(f"{stage.name}: 강성행렬이 특이합니다. 연결·경계조건을 확인하세요.") from exc
        if not np.isfinite(du).all(): raise AnalysisError("유한한 변위를 계산하지 못했습니다.")
        residual=np.linalg.norm((K@du-rhs)[free])/max(np.linalg.norm(ext[free]),np.linalg.norm(internal[free]),1.)
        if residual>1e-7: raise AnalysisError(f"평형 잔차가 허용치를 초과했습니다: {residual:g}")
        u+=du; element_results=[]
        for e,dofs,M,ke,aux in assembled:
            local_du=M@du[dofs]
            if e.kind=="triangle":
                B,D=aux; stress[e.id]+=D@B@local_du
                element_results.append({"id":e.id,"kind":e.kind,"stress_kPa":stress[e.id].tolist()})
            else:
                forces[e.id]+=ke@local_du
                if e.kind=="beam": element_results.append({"id":e.id,"kind":e.kind,"local_end_forces":(aux@forces[e.id]).tolist()})
                else: element_results.append({"id":e.id,"kind":e.kind,"axial_kN":float(aux@forces[e.id]/2)})
        if stage.reset_displacement: reference=u.copy()
        relative=(u-reference)[:2*len(ids)].reshape(-1,2)
        active_nodes={n for e in selected if not e.embedded for n in e.nodes}
        node_rows=[{"id":n,"ux_m":float(relative[index[n],0]),"uy_m":float(relative[index[n],1])} for n in ids if n in active_nodes]
        reaction=internal+K@du-ext
        results.append({"name":stage.name,"max_settlement_mm":max(0.,-min(r["uy_m"] for r in node_rows))*1000,
            "max_displacement_mm":float(max(np.linalg.norm(relative[index[n]]) for n in active_nodes))*1000,
            "relative_residual":float(residual),"active_elements":len(selected),"nodes":node_rows,"elements":element_results,
            "reactions":[{"dof":int(d),"force":float(reaction[d])} for d in sorted(fixed)],
            "probes":{name:{"ux_mm":float(relative[index[n],0]*1000),"uy_mm":float(relative[index[n],1]*1000),"active":n in active_nodes} for name,n in model.probes.items()}})
        if progress: progress((stage_number+1)/len(model.stages),stage.name)
    return {"engine":"GeoNX independent 0.1","analysis":model.analysis,"gts_validated":False,"model":model.name,
        "limitations":["2D 선형탄성 평면변형률. Mohr–Coulomb 소성·침투·3D 효과 미지원.","굴착은 완전 응력 해방. 부분 하중분담률 미지원.","GTS NX 결과와 대조 검증되지 않았습니다."],
        "metadata":model.metadata,"stages":results}


# ---------- mesh ----------
"""Conforming PSLG mesh for an explicitly defined layered circular tunnel."""
import math
import numpy as np
import triangle
from shapely.geometry import Polygon,LineString,Point,box
from shapely.ops import unary_union,polygonize,nearest_points

def default_spec():
    return {"name":"예제 · 2D 원형터널", "bounds":[-30,30,-40,0],
        "layers":[{"bottom":-12,"material":"weathered"},{"bottom":-40,"material":"rock"}],
        "materials":{"weathered":{"name":"풍화암 (예제)","E":250000,"nu":0.30,"gamma":21},
                     "rock":{"name":"암반 (예제)","E":2000000,"nu":0.27,"gamma":24}},
        "tunnel":{"center":[0,-23],"radius":4},"max_area":4,
        "support":{"thickness":0.12,"soft_E":6455000,"hard_E":19365000,
                   "bolt_E":210000000,"bolt_area":0.000490873852,"bolt_length":4,"bolt_count":13},
        "surface_pressure_kPa":13,"load_span":[-12,12]}

def build_tunnel(spec,k0=1.0):
    if not math.isfinite(k0) or k0<0: raise ValueError("K는 0 이상의 유한한 값이어야 합니다.")
    xmin,xmax,bottom,top=map(float,spec["bounds"])
    cx,cy=map(float,spec["tunnel"]["center"]); radius=float(spec["tunnel"]["radius"])
    area=float(spec.get("max_area",4)); supports=spec["support"]
    if not all(math.isfinite(v) for v in [xmin,xmax,bottom,top,cx,cy,radius,area]):
        raise ValueError("형상 수치는 유한해야 합니다.")
    if not xmin<cx-radius<cx+radius<xmax or not bottom<cy-radius<cy+radius<top:
        raise ValueError("터널은 해석영역 내부에 있어야 합니다.")
    if area<0.1 or area>100: raise ValueError("최대 요소 면적은 0.1~100m²입니다.")
    if radius<0.1 or (xmax-xmin)*(top-bottom)/area>15000:
        raise ValueError("해석영역/요소 크기 비율이 웹 계산 한도를 초과합니다.")
    if not 1<=int(supports["bolt_count"])<=50 or supports["bolt_length"]<=0:
        raise ValueError("록볼트 개수(1~50)와 길이를 확인하세요.")
    if radius+float(supports["bolt_length"])>=min(xmax-cx,cx-xmin,top-cy):
        raise ValueError("록볼트가 해석영역 밖으로 나갑니다.")
    layers=spec["layers"]; materials=dict(spec["materials"])
    last=top
    for layer in layers:
        if not bottom<=layer["bottom"]<=last-0.05 or layer["material"] not in materials:
            raise ValueError("지층은 위에서 아래 순서로, 유효한 재료명을 지정하세요.")
        last=layer["bottom"]
    if abs(last-bottom)>1e-8: raise ValueError("마지막 지층은 영역 하단까지 이어져야 합니다.")
    span=spec.get("load_span",[xmin,xmax])
    if len(span)!=2 or not xmin<=span[0]<span[1]<=xmax: raise ValueError("상재하중 구간이 잘못되었습니다.")
    top_x=sorted(set([xmin,xmax,*span]))
    domain=Polygon([(xmin,bottom),(xmax,bottom),*[(x,top) for x in reversed(top_x)]])
    ring=Polygon([(cx+radius*math.cos(a),cy+radius*math.sin(a)) for a in np.linspace(0,2*math.pi,97)[:-1]])
    lines=[domain.boundary,ring.boundary,LineString([(cx-radius,cy),(cx+radius,cy)])]
    lines += [LineString([(xmin,l["bottom"]),(xmax,l["bottom"])]) for l in layers[:-1]]
    noded=unary_union(lines); regions=list(polygonize(noded))
    points=[]; point_index={}; segments=[]
    def point_id(p):
        key=(round(float(p[0]),8),round(float(p[1]),8))
        if key not in point_index: point_index[key]=len(points); points.append(key)
        return point_index[key]
    for line in noded.geoms:
        coords=list(line.coords)
        for a,b in zip(coords,coords[1:]):
            dist=np.linalg.norm(np.array(a)-np.array(b)); count=max(1,math.ceil(dist/2.5))
            chain=[point_id(np.array(a)+(np.array(b)-a)*t/count) for t in range(count+1)]
            segments.extend((u,v) for u,v in zip(chain,chain[1:]) if u!=v)
    region_data=[]
    for i,poly in enumerate(regions):
        p=poly.representative_point(); max_area=min(area,0.35) if p.distance(ring)<radius else area
        region_data.append([p.x,p.y,i+1,max_area])
    data=triangle.triangulate({"vertices":points,"segments":segments,"regions":region_data},"pAq25a")
    xy=data["vertices"]; nodes={i+1:tuple(p) for i,p in enumerate(xy)}; elements=[]
    def material_at(y):
        return next(l["material"] for l in layers if y>=l["bottom"]-1e-8)
    def overburden(y):
        upper=top; total=0
        for layer in layers:
            depth=max(0,upper-max(y,layer["bottom"]))
            total+=depth*materials[layer["material"]]["gamma"]; upper=layer["bottom"]
        return total
    attrs=data["triangle_attributes"].ravel()
    for tri,attr in zip(data["triangles"],attrs):
        p=xy[tri].mean(axis=0); mat=material_at(p[1]); poly=regions[int(attr)-1]
        if ring.covers(poly.representative_point()): group="exc_upper" if p[1]>=cy else "exc_lower"
        else: group="soil_"+mat
        ns=(tri+1).tolist()
        if np.linalg.det(np.array([xy[tri[1]]-xy[tri[0]],xy[tri[2]]-xy[tri[0]]]))<0: ns[1],ns[2]=ns[2],ns[1]
        sv=overburden(p[1])
        elements.append({"id":len(elements)+1,"kind":"triangle","nodes":ns,"material":mat,"group":group,"initial_stress":[-k0*sv,-sv,0]})
    materials.update({"shot_soft":{"name":"연성 숏크리트","E":supports["soft_E"],"nu":0.2,"gamma":0},
                      "shot_hard":{"name":"경성 숏크리트","E":supports["hard_E"],"nu":0.2,"gamma":0},
                      "bolt":{"name":"록볼트","E":supports["bolt_E"],"nu":0.3,"gamma":0}})
    t=float(supports["thickness"])
    if t<=0: raise ValueError("숏크리트 두께는 양수여야 합니다.")
    for a,b in data["segments"]:
        midpoint=(xy[a]+xy[b])/2
        if ring.boundary.distance(Point(midpoint))<1e-7:
            group="shot_upper" if midpoint[1]>cy else "shot_lower"
            elements.append({"id":len(elements)+1,"kind":"beam","nodes":[int(a+1),int(b+1)],"material":"shot_soft","group":group,"area":t,"inertia":t**3/12})
    for angle in np.linspace(0.05,math.pi-0.05,int(supports["bolt_count"])):
        direction=np.array([math.cos(angle),math.sin(angle)])
        start=nearest_points(ring.boundary,Point(np.array([cx,cy])+radius*direction))[0]
        p=np.array(start.coords[0]); end=p+supports["bolt_length"]*direction
        n1=len(nodes)+1; n2=n1+1; nodes[n1]=tuple(p); nodes[n2]=tuple(end)
        elements.append({"id":len(elements)+1,"kind":"truss","nodes":[n1,n2],"material":"bolt","group":"bolts","area":supports["bolt_area"],"embedded":True})
    constraints={}
    for n,(x,y) in nodes.items():
        if abs(y-bottom)<1e-7: constraints[n]=["x","y"]
        elif abs(x-xmin)<1e-7 or abs(x-xmax)<1e-7: constraints[n]=["x"]
    nodal_loads={}; pressure=float(spec.get("surface_pressure_kPa",0))
    for a,b in data["segments"]:
        if abs(xy[a,1]-top)<1e-7 and abs(xy[b,1]-top)<1e-7:
            length=max(0,min(max(xy[a,0],xy[b,0]),span[1])-max(min(xy[a,0],xy[b,0]),span[0]))
            if length:
                for node in (a+1,b+1): nodal_loads[int(node)]=(0,nodal_loads.get(int(node),(0,0))[1]-pressure*length/2)
    soil_groups=sorted({e["group"] for e in elements if e["kind"]=="triangle"})
    probes={name:int(np.argmin(np.linalg.norm(xy-np.array(p),axis=1)))+1 for name,p in {
        "천단":[cx,cy+radius],"지표 중앙":[cx,top],"좌측 측벽":[cx-radius,cy],"우측 측벽":[cx+radius,cy]}.items()}
    return Model.model_validate({"name":spec["name"],"nodes":nodes,"materials":materials,"elements":elements,
        "constraints":constraints,"nodal_loads":nodal_loads,"probes":probes,
        "metadata":{"K0":k0,"source":"explicit-parametric-spec","initial_stress":"layered overburden + K0; equilibrated before displacement reset","spec":spec},
        "stages":[{"name":"01 원지반","activate":soil_groups},
                  {"name":"02 변위 초기화","reset_displacement":True},
                  {"name":"03 상반 굴착","deactivate":["exc_upper"]},
                  {"name":"04 상반 연성 지보","activate":["shot_upper","bolts"]},
                  {"name":"05 상반 경성 지보","material_changes":{"shot_upper":"shot_hard"}},
                  {"name":"06 하반 굴착","deactivate":["exc_lower"]},
                  {"name":"07 하반 연성 지보","activate":["shot_lower"]},
                  {"name":"08 하반 경성 지보","material_changes":{"shot_lower":"shot_hard"}}]})


# ---------- importers ----------
"""Read-only interchange inspection. Never treats .gts as FPN or solver input."""
from collections import Counter
import csv,io,json,math
from pathlib import Path
import os
from itertools import islice

MAX_BYTES=25*1024*1024

def decode(data):
    if len(data)>MAX_BYTES: raise ValueError("파일은 25MB 이하로 제한됩니다.")
    if data.startswith((b'\xff\xfe',b'\xfe\xff')): return data.decode('utf-16')
    for encoding in ('utf-8-sig','cp949'):
        try: return data.decode(encoding)
        except UnicodeDecodeError: pass
    raise ValueError("UTF-8 또는 CP949 텍스트 파일이 필요합니다.")

def local_file(path):
    if os.getenv('NX_ALLOW_LOCAL_PATHS')!='1':
        raise ValueError("로컬 경로는 로컬 실행 모드에서만 사용할 수 있습니다. 클라우드에서는 파일을 업로드하세요.")
    root=os.getenv('NX_DATA_ROOT')
    if not root: raise ValueError("서버 관리자가 NX_DATA_ROOT를 지정해야 합니다.")
    base=Path(root).resolve(strict=True); target=Path(path).resolve(strict=True)
    if not target.is_relative_to(base) or not target.is_file(): raise ValueError("허용된 데이터 폴더 내부 파일만 읽을 수 있습니다.")
    if target.stat().st_size>MAX_BYTES: raise ValueError("파일은 25MB 이하여야 합니다.")
    return target.name,target.read_bytes()

def fpn_records(data):
    records=[]
    for line in decode(data).splitlines():
        if not line.strip() or line.lstrip().startswith('$$'): continue
        row=next(csv.reader([line],skipinitialspace=True)); row=[v.strip() for v in row]
        tag=row[0].upper()
        if not tag:
            if not records: raise ValueError("FPN 연속행 앞에 레코드가 없습니다.")
            records[-1]['continuation'].append(row[1:])
        else: records.append({'tag':tag,'values':row[1:],'continuation':[]})
    if not any(r['tag']=='VER' for r in records): raise ValueError("GTS NX FPN 파일의 VER 헤더가 없습니다.")
    return records

def inspect_fpn(data):
    records=fpn_records(data); counts=Counter(r['tag'] for r in records)
    materials=[]; stages=[]; sets=[]; nodes=[]
    for r in records:
        v=r['values']; tag=r['tag']
        if tag=='MISO': materials.append({'id':v[0],'name':v[1],'model_code':v[2]})
        elif tag=='STAGE': stages.append({'id':v[0],'name':v[2]})
        elif tag=='MSET': sets.append({'id':v[0],'name':v[1]})
        elif tag=='NODE': nodes.append([float(x) for x in v[1:4]])
    units=next((r['values'][:3] for r in records if r['tag']=='UNIT'),None)
    nonlinear=any(t in counts for t in ['MNLMC','MNLDP','MNLHB'])
    return {'format':'GTS NX FPN','units':units,'counts':dict(counts),'materials':materials,'stages':stages,'mesh_sets':sets,
        'nodes':nodes,'records':records,
        'notices':['FPN의 존재는 GTS 계산 엔진 연결을 의미하지 않습니다.',
                   '중립 파일에서 누락될 수 있는 K0·재료변경·하중분담 설정은 원본 GTS와 대조해야 합니다.']+
                  (['비선형 재료가 포함됩니다. 독립 선형 해석으로 자동 치환하지 않습니다.'] if nonlinear else [])}

def inspect_dxf(data):
    import ezdxf
    from ezdxf import path as dxfpath
    # The temporary file is confined and removed; ezdxf handles DXF codepages itself.
    import tempfile
    with tempfile.TemporaryDirectory() as directory:
        p=Path(directory)/'drawing.dxf'; p.write_bytes(data); doc=ezdxf.readfile(p)
    counts=Counter(); geometry=[]; skipped=Counter(); units=int(doc.header.get('$INSUNITS',0))
    for e in doc.modelspace():
        kind=e.dxftype(); layer=e.dxf.layer; counts[(layer,kind)]+=1
        if len(geometry)>=20000: raise ValueError("형상 객체 20,000개를 초과합니다. 대상 단면만 내보내세요.")
        try:
            if kind=='LINE': pts=[list(e.dxf.start)[:2],list(e.dxf.end)[:2]]
            elif kind in ('LWPOLYLINE','POLYLINE','ARC','CIRCLE','ELLIPSE','SPLINE'):
                pts=[[v.x,v.y] for v in islice(dxfpath.make_path(e).flattening(0.01),10001)]
                if len(pts)>10000: raise ValueError("곡선 하나의 분할점이 10,000개를 초과합니다.")
            else: skipped[kind]+=1; continue
            if not all(math.isfinite(v) for p in pts for v in p): raise ValueError("유한하지 않은 좌표")
            geometry.append({'layer':layer,'type':kind,'points':pts})
        except (TypeError,ezdxf.DXFError,AttributeError) as exc:
            raise ValueError(f"{layer}/{kind} 형상을 읽을 수 없습니다: {exc}") from exc
    return {'format':'DXF','insunits':units,'counts':[{'layer':l,'type':t,'count':n} for (l,t),n in sorted(counts.items())],
        'geometry':geometry,'skipped':dict(skipped),'notices':['DXF 레이어는 재료·굴착단계가 아닙니다. 의미가 없는 레이어명은 자동 추정하지 않습니다.','DWG는 AutoCAD에서 대상 단면만 DXF로 내보내세요.']}

def read_input(name,data):
    if len(data)>MAX_BYTES: raise ValueError("파일은 25MB 이하여야 합니다.")
    ext=Path(name).suffix.lower()
    if ext=='.json':
        obj=json.loads(decode(data))
        if 'nodes' in obj: return 'model',Model.model_validate(obj)
        return 'spec',obj
    if ext=='.fpn': return 'fpn',inspect_fpn(data)
    if ext=='.dxf': return 'dxf',inspect_dxf(data)
    if ext=='.gts': raise ValueError(".gts는 전용 이진 파일입니다. GTS NX에서 FPN을 내보내 모델 설정을 분석하세요.")
    raise ValueError("JSON·FPN·DXF 입력만 지원합니다.")


# ---------- report ----------
import csv,io,json,zipfile
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.tri import Triangulation

def summary_rows(result):
    return [{k:s[k] for k in ('name','max_settlement_mm','max_displacement_mm','active_elements','relative_residual')} for s in result['stages']]

def model_figure(model,stage=None):
    ids=sorted(model.nodes); idx={n:i for i,n in enumerate(ids)}
    xy=np.array([model.nodes[n] for n in ids]); active=None
    if stage: active={e['id'] for e in stage['elements']}
    triangles=[e for e in model.elements if e.kind=='triangle' and (active is None or e.id in active)]
    fig,ax=plt.subplots(figsize=(10,5.3),layout='constrained')
    if triangles:
        tri=Triangulation(xy[:,0],xy[:,1],[[idx[n] for n in e.nodes] for e in triangles])
        if stage:
            uy={n['id']:n['uy_m']*1000 for n in stage['nodes']}
            values=np.array([uy.get(n,0) for n in ids]); surface=ax.tripcolor(tri,values,shading='gouraud',cmap='RdYlBu')
            fig.colorbar(surface,ax=ax,label='Vertical displacement (mm)')
        ax.triplot(tri,color='#aac0cb',lw=.25,alpha=.6)
    lines=[np.array([model.nodes[n] for n in e.nodes]) for e in model.elements if e.kind!='triangle' and (active is None or e.id in active)]
    if lines: ax.add_collection(LineCollection(lines,colors='#ed9a44',linewidths=1.1))
    ax.autoscale(); ax.set_aspect('equal'); ax.set_xlabel('X (m)'); ax.set_ylabel('Y (m)')
    ax.set_facecolor('#f5f9fc'); ax.spines[['top','right']].set_visible(False)
    return fig

def result_archive(model,result):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('model.json',model.to_json())
        z.writestr('results.json',json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
        output=io.StringIO(); rows=summary_rows(result)
        writer=csv.DictWriter(output,fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
        z.writestr('stage_summary.csv','\ufeff'+output.getvalue())
        for i,stage in enumerate(result['stages']):
            output=io.StringIO(); writer=csv.DictWriter(output,fieldnames=['id','ux_m','uy_m'])
            writer.writeheader(); writer.writerows(stage['nodes']); z.writestr(f'stage_{i+1:02d}_displacements.csv',output.getvalue())
        fig=model_figure(model,result['stages'][-1]); image=io.BytesIO(); fig.savefig(image,format='png',dpi=160); plt.close(fig)
        z.writestr('final_vertical_displacement.png',image.getvalue())
        z.writestr('METHOD.txt','\n'.join(result['limitations']))
    return buf.getvalue()


# ---------- gts_client ----------
import base64,hashlib
import requests

class GTSClient:
    def __init__(self,url,token=''):
        self.url=url.rstrip('/'); self.session=requests.Session()
        if token: self.session.headers['Authorization']='Bearer '+token
    def request(self,method,path,**kwargs):
        response=self.session.request(method,self.url+path,timeout=(5,30),allow_redirects=False,**kwargs)
        if response.status_code>=300:
            try: detail=response.json().get('detail','접속 오류')
            except ValueError: detail='접속 오류'
            raise ValueError(f'로컬 에이전트: {response.status_code} {detail}')
        return response
    def health(self): return self.request('GET','/health').json()
    def submit(self,name,data):
        return self.request('POST','/jobs',json={'filename':name,'input_base64':base64.b64encode(data).decode(),
            'sha256':hashlib.sha256(data).hexdigest()}).json()
    def status(self,job_id): return self.request('GET',f'/jobs/{job_id}').json()
    def artifacts(self,job_id): return self.request('GET',f'/jobs/{job_id}/artifacts').content


# ---------- ui ----------
import hashlib,json,os
import pandas as pd
import streamlit as st
import matplotlib.pyplot as plt

def _secret(name,default=''):
    value=os.getenv(name)
    if value is not None: return value
    try: return st.secrets.get(name,default)
    except (FileNotFoundError,st.errors.StreamlitSecretNotFoundError): return default

def app():
    st.set_page_config(page_title='GeoNX · 지반해석 워크벤치',page_icon='◈',layout='wide')
    st.markdown('''<style>
    .stApp{background:#f4f7fa}.block-container{padding-top:2rem;max-width:1450px}
    h1,h2,h3{color:#17384b!important}div[data-testid="stMetric"]{background:white;border:1px solid #dce6ed;padding:1rem;border-radius:10px}
    section[data-testid="stSidebar"]{background:#e9f0f4}div.stButton>button[kind="primary"]{background:#116c77;border-color:#116c77}
    </style>''',unsafe_allow_html=True)
    st.caption('GEONX / GEOTECHNICAL ANALYSIS WORKBENCH')
    st.title('모델 자료에서 계산 결과까지')
    st.write('도면과 모델 설정을 확인하고, 독립 계산 또는 로컬 GTS 엔진으로 작업을 실행합니다.')
    page=st.sidebar.radio('작업', ['모델 입력','독립 해석','GTS 엔진 연결','계산 범위'])
    st.sidebar.divider(); st.sidebar.caption('독립 엔진 0.1 · 2D 선형탄성\n\nGTS NX와 수치 결과 일치 검증 전')
    if page=='모델 입력': input_page()
    elif page=='독립 해석': independent_page()
    elif page=='GTS 엔진 연결': gts_page()
    else:
        st.subheader('계산 범위와 연결 상태')
        st.dataframe(pd.DataFrame([
            ['자료 분석','FPN 절점·재료·하중·시공단계 원문, DXF 레이어·형상','구현'],
            ['자동 요소망','JSON으로 정의한 수평 지층 + 원형 터널','구현'],
            ['독립 계산','CST 평면변형률, 보, 매입 트러스, 굴착·지보 경화','구현 / 선형탄성'],
            ['GTS 연결','인증된 로컬 에이전트, 작업 대기열, 로그·결과 회수','구현 / 실제 CLI 설정 필요'],
            ['GTS 일치 검증','실제 샘플 결과와 비교','미완료'],
            ['비선형 지반','Mohr–Coulomb, 소성영역, 파괴안전율','미지원'],
            ['자동 변환','임의 DWG/GTS → 완전한 해석 입력','미지원'],
            ['수리·3D','침투·유효응력 연성, 3D 막장 효과','미지원'],
        ],columns=['기능','범위','상태']),hide_index=True,width='stretch')
        st.info('FPN의 누락 설정이나 DXF의 레이어 의미를 임의로 추정하지 않습니다. 비선형 재료를 선형 해석 결과로 표시하지 않습니다.')

def input_page():
    st.subheader('01 / 모델 입력')
    left,right=st.columns([1,1.6],gap='large')
    with left:
        method=st.radio('입력 방식',['파일 업로드','로컬 경로'])
        blob=None; name=None
        if method=='파일 업로드':
            upload=st.file_uploader('입력 파일',type=['json','fpn','dxf','gts'],help='GTS 전용 이진 파일은 FPN으로 내보내야 합니다.')
            if upload: name,blob=upload.name,upload.getvalue()
        else:
            st.caption('이 웹앱을 실행하는 컴퓨터의 경로입니다. 클라우드는 사용자의 D: 드라이브에 접근할 수 없습니다.')
            path=st.text_input('파일 절대 경로',placeholder=r'D:\project\model.json')
            if st.button('경로에서 읽기'):
                try: name,blob=local_file(path)
                except (ValueError,OSError) as exc: st.error(str(exc))
        if blob is not None:
            try:
                kind,value=read_input(name,blob)
                st.session_state['inspected']=(name,kind,value)
                st.session_state['source_hash']=hashlib.sha256(blob).hexdigest()
                if kind=='model':
                    st.session_state['model']=value.to_json(); st.session_state.pop('results',None)
                    st.session_state['use_loaded']=True
                    st.success('계산 모델을 불러왔습니다.')
                elif kind=='spec':
                    st.session_state['spec_text']=json.dumps(value,ensure_ascii=False,indent=2)
                    st.success('형상·지반정수 설정을 불러왔습니다. 독립 해석에서 요소망을 생성하세요.')
            except (ValueError,KeyError,TypeError,OSError) as exc: st.error(str(exc))
        st.download_button('입력 양식 JSON 다운로드',json.dumps(default_spec(),ensure_ascii=False,indent=2),file_name='tunnel_spec.json')
        st.caption('양식의 수치는 기능 확인용 예제입니다. 실제 현장 자료를 포함하지 않습니다.')
    with right:
        inspected=st.session_state.get('inspected')
        if not inspected:
            st.info('JSON은 계산 모델 또는 자동 모델링 설정을 읽습니다. FPN·DXF는 형상과 설정을 먼저 검토합니다.')
            return
        name,kind,value=inspected; st.markdown(f'**선택 파일:** `{name}`')
        if kind=='fpn':
            cols=st.columns(3); cols[0].metric('절점',value['counts'].get('NODE',0)); cols[1].metric('삼각요소',value['counts'].get('TRIA',0)); cols[2].metric('시공단계',len(value['stages']))
            st.caption('원본 단위: '+str(value['units']))
            st.dataframe(value['materials'],hide_index=True,width='stretch'); st.dataframe(value['stages'],hide_index=True,width='stretch')
            for notice in value['notices']: st.warning(notice)
            st.download_button('FPN 분석 원문 JSON',json.dumps(value,ensure_ascii=False),file_name='fpn_inspection.json')
            st.caption('원문 보존용 분석 JSON이며 독립 계산 모델이 아닙니다. 요소 방향·단위·하중·재료 변경의 명시적 매핑이 필요합니다.')
        elif kind=='dxf':
            st.dataframe(value['counts'],hide_index=True,width='stretch')
            fig,ax=plt.subplots(figsize=(8,4))
            for e in value['geometry']:
                p=e['points']; ax.plot([x[0] for x in p],[x[1] for x in p],lw=.7)
            ax.set_aspect('equal'); st.pyplot(fig); plt.close(fig)
            st.caption(f"DXF INSUNITS={value['insunits']} · 문자·블록 등 제외: {value['skipped']}")
            for notice in value['notices']: st.info(notice)
            st.download_button('추출 좌표 JSON',json.dumps(value,ensure_ascii=False),file_name='dxf_geometry.json')
        elif kind=='model':
            st.json({'name':value.name,'nodes':len(value.nodes),'elements':len(value.elements),'stages':[s.name for s in value.stages]})
            fig=model_figure(value); st.pyplot(fig); plt.close(fig)
        else: st.json(value,expanded=False)

def independent_page():
    st.subheader('02 / 독립 해석')
    st.warning('2D 선형탄성 시공단계 계산입니다. GTS NX 비선형 해석을 대체하거나 소성영역·안전율을 산정하지 않습니다.')
    left,right=st.columns([1,1.6],gap='large')
    with left:
        use_json=st.checkbox('불러온 계산 모델 JSON 사용',value=False,key='use_loaded')
        if use_json:
            model_text=st.text_area('계산 모델 JSON',value=st.session_state.get('model',''),height=300)
            run_text=model_text
        else:
            text=st.text_area('형상·지반정수 JSON',value=st.session_state.get('spec_text',json.dumps(default_spec(),ensure_ascii=False,indent=2)),height=300)
            cases=st.multiselect('K0 계산 경우',[0.5,1.0,2.0],default=[1.0])
            run_text=text+str(cases)
            st.caption('단위: m · kN · kPa. 표면 상재하중과 지반 자중을 포함합니다.')
        fingerprint=hashlib.sha256(run_text.encode()).hexdigest()
        if st.button('요소망 생성 및 계산',type='primary',width='stretch'):
            st.session_state.pop('results',None)
            try:
                models=[Model.model_validate_json(model_text)] if use_json else [build_tunnel(json.loads(text),k) for k in cases]
                if not models: raise ValueError('K0 경우를 하나 이상 선택하세요.')
                bar=st.progress(0,text='요소망과 경계조건 확인 중')
                results=[]
                for i,model in enumerate(models):
                    result=solve(model,lambda p,label:bar.progress((i+p)/len(models),text=f'{i+1}/{len(models)} · {label}'))
                    results.append((model.to_json(),result))
                st.session_state['results']=results; st.session_state['result_input']=fingerprint
                st.session_state['model']=models[0].to_json()
                st.success('평형 잔차 검사를 통과했습니다. GTS 대조 검증과는 별개입니다.')
            except (ValueError,KeyError,TypeError,IndexError) as exc: st.error(str(exc))
    with right:
        results=st.session_state.get('results')
        if not results:
            st.info('왼쪽 예제로 계산 흐름을 확인하거나 실제 지반정수로 바꾼 JSON을 입력하세요.')
            return
        if fingerprint!=st.session_state.get('result_input'):
            st.warning('입력이 변경되었습니다. 아래 결과는 이전 입력의 결과입니다. 다시 계산하세요.')
        which=st.selectbox('계산 경우',range(len(results)),format_func=lambda i:f"K0={results[i][1]['metadata'].get('K0','사용자 정의')}")
        serialized,result=results[which]; model=Model.model_validate_json(serialized)
        rows=summary_rows(result); final=rows[-1]; a,b,c=st.columns(3)
        a.metric('최종 최대 침하',f"{final['max_settlement_mm']:.3f} mm"); b.metric('활성 요소',final['active_elements']); c.metric('평형 잔차',f"{final['relative_residual']:.1e}")
        stage_idx=st.select_slider('결과 단계',options=list(range(len(result['stages']))),value=len(result['stages'])-1,format_func=lambda i:result['stages'][i]['name'])
        fig=model_figure(model,result['stages'][stage_idx]); st.pyplot(fig); plt.close(fig)
        st.dataframe(pd.DataFrame(rows).rename(columns={'name':'시공단계','max_settlement_mm':'최대침하(mm)','max_displacement_mm':'최대변위(mm)','active_elements':'활성요소','relative_residual':'평형잔차'}),hide_index=True,width='stretch')
        st.dataframe(pd.DataFrame(result['stages'][stage_idx]['probes']).T,width='stretch')
        st.download_button('결과·입력·등고선 ZIP',result_archive(model,result),file_name=f'geonx_result_{which+1}.zip',mime='application/zip')
        st.download_button('계산 모델 JSON',serialized,file_name=f'model_{which+1}.json')
        st.caption('최대침하는 해당 단계의 활성 절점 전체 기준입니다. 천단침하는 관측점 표에서 확인하세요.')

def gts_page():
    st.subheader('03 / GTS 엔진 연결')
    st.write('GTS NX가 설치되고 라이선스가 확보된 컴퓨터에서 로컬 에이전트를 실행합니다. 웹앱은 해석 입력을 보내고 로그·결과를 받습니다.')
    url=_secret('NX_AGENT_URL','http://127.0.0.1:8765'); token=_secret('NX_AGENT_TOKEN')
    st.caption('에이전트 주소: '+url)
    client=GTSClient(url,token)
    if st.button('연결 상태 확인'):
        try:
            health=client.health(); st.session_state['agent_health']=health
            if health['configured'] and health['token_configured']: st.success('에이전트와 서버 실행 설정을 확인했습니다. 실제 GTS 계산 검증은 별도입니다.')
            else: st.warning('에이전트는 응답하지만 실행 명령 또는 인증 설정이 필요합니다.')
        except Exception as exc: st.error(str(exc))
    with st.expander('연결 설정 안내'):
        st.code('python -m uvicorn geonx.agent:app --host 127.0.0.1 --port 8765',language='bash')
        st.write('NX_AGENT_TOKEN과 NX_GTS_CONFIG를 설정하세요. 실행 명령은 설치 버전에서 확인한 인수만 사용합니다. 저장소 docs/GTS_BRIDGE.md에 설정 예제가 있습니다.')
        st.info('클라우드 서버의 127.0.0.1은 사용자 PC가 아닙니다. 원격 배포 시 인증된 HTTPS 경로로 로컬 에이전트에 연결해야 합니다.')
    deck=st.file_uploader('GTS solver 입력 파일',type=['dat','inp'])
    health=st.session_state.get('agent_health',{})
    ready=bool(health.get('configured') and health.get('token_configured') and token)
    if st.button('GTS 엔진에 계산 제출',type='primary',disabled=not(deck and ready)):
        try:
            job=client.submit(deck.name,deck.getvalue()); st.session_state['gts_job']=job['id']; st.success('작업을 제출했습니다.')
        except Exception as exc: st.error(str(exc))
    if 'gts_job' in st.session_state:
        job_id=st.session_state['gts_job']
        if st.button('작업 상태 새로고침'):
            try: st.session_state['gts_status']=client.status(job_id)
            except Exception as exc: st.error(str(exc))
        status=st.session_state.get('gts_status')
        if status and status['id']==job_id:
            st.write('상태:',status['status']); st.write(status.get('message','')); st.code(status.get('log','로그 대기 중'))
            if status['status']=='finished':
                if st.button('결과 파일 가져오기'):
                    try: st.session_state['gts_artifacts']=(job_id,client.artifacts(job_id))
                    except Exception as exc: st.error(str(exc))
                stored=st.session_state.get('gts_artifacts')
                if stored and stored[0]==job_id: st.download_button('GTS 결과 ZIP 다운로드',stored[1],file_name='gts_results.zip')


app()
