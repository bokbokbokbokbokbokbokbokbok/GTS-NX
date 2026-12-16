아래 첨부한 GeoNX 단일 Python 코드를 바탕으로 Streamlit Community Cloud에서 실행 가능한 통합 웹앱을 완성해 줘. 대상은 https://gts-nx-egpcczduxskal8k73xctb7.streamlit.app/ 이다. 계획 설명에서 멈추지 말고 실행 가능한 전체 코드와 requirements.txt를 작성하고 테스트해 줘. 저장소가 열려 있다면 실제 진입점과 배포 브랜치를 확인하고 최신 기능을 보존하며 통합해 줘. 연결을 확인하지 못한 저장소에는 배포하지 마.

기존 GTS 모델·결과 기능, 해석 한계 경고, 입력·출력 동작을 유지하고 사이드바에 ‘연도변조사·지하수위’를 추가해 줘. st.set_page_config는 한 번만 호출하고 두 화면의 세션 키를 분리해 줘. 신규 기능은 별도 로컬 서버나 Windows 프로그램 없이 동작해야 한다. 기존 조사 앱 소스가 있으면 확인해 재사용하고, 없으면 아래 명세에 맞춰 구현해 줘.

1. 한국어 화면 상단에 ‘종평도 한 번으로 건물과 관측소 조회’를 표시해 줘. 도면 업로드, 중심선 레이어 선택, 도면 좌표계·단위 지정, 조사 반경(m) 입력을 한 번만 받고 두 조사에 같은 중심선을 사용해 줘. DXF는 ezdxf로 읽고 곡선과 여러 구간도 처리해 줘. DWG는 실제 변환기가 있을 때 지원하고 없으면 DXF로 저장하는 방법을 안내해 줘. 좌표계가 불명확하면 임의 추정하지 마.

2. 미터 단위 투영좌표계에서 터널 중심선 전체와 건물 외곽 폴리곤의 최단거리를 계산해 줘. 경계에 닿거나 일부만 걸쳐도 거리가 입력 반경 이하이면 모두 포함해 줘. 건물 중심점으로 제외하지 마. 중복을 제거하고 2D 지도에 중심선, 조사 범위, 건물명과 층수를 표시해 줘. 명칭이 비어 있으면 주소를 사용하고 누락 정보는 미확인으로 표시해 줘. 3D 보기에서는 실제 높이가 있는 건물만 입체로 보여 고층 건물 분포를 확인하게 해 줘. 건물 선택 시 표와 지도를 연결해 줘.

3. 사용 권한이 있는 건물 외곽 GeoJSON과 건축물대장 CSV 또는 XLSX를 업로드할 수 있도록 해 줘. 건축HUB 등 공식 API는 실제 문서와 인증 설정을 확인한 경우에 연결하고 지번·건물 식별자가 모호하면 검토 대상으로 남겨 줘. 건물명, 주소, 층수, 높이(m), 용도, 구조, 중심선 거리(m), 출처를 정리해 줘. 기존 연도변조사 XLSX 양식을 업로드하면 시트와 열, 데이터 시작 행을 매핑하고 서식과 수식을 보존해 별도 파일로 내려받게 해 줘. 양식이 없으면 기본 조사표를 제공해 줘.

4. 관측소 좌표와 중심선의 최단거리로 국가관측망 최근접 1곳과 보조관측망 최근접 3곳을 각각 선정해 줘. 건물 조사 반경으로 관측소를 제한하지 마. 지도와 표에 관측망, 관측소명, 코드, 거리, 순위를 표시해 줘. 관측소가 부족하면 실제 개수와 사유를 표시해 줘. 국가관측망은 공공데이터포털 GIMS 일자료 API, 보조관측망은 관측소 제원 파일과 별도 CSV·엑셀 실측자료를 사용해 줘. API 미설정 시 국가관측망도 파일 입력을 제공해 줘. 관측소 코드로 연결하고 사용자가 지정한 3개년의 연도별 최고·최저 수위, 변동폭, 유효 관측일 수를 표와 그래프로 제공해 줘. 표고와 지표하 깊이를 구분하고 결측은 0으로 채우지 마. 관측값은 참고자료이며 최종 설계지하수위는 기술자가 검토한다는 문구를 표시해 줘.

5. 실제 API 경로, 키, 응답값을 추측하지 마. API 키는 st.secrets 또는 환경변수에서만 읽고 공개 저장소나 로그에 기록하지 마. 업로드 자료는 세션별로 격리하고 외부 전송 범위를 표시해 줘. 오류·인증 실패·자료 없음·일부 조회 성공을 구분해 줘. 공공 API가 없어도 예시 모드와 파일 모드가 작동하도록 해 줘. 합성 데이터는 ‘시연용 가상 자료’로 명시하고 실제 조회 결과와 섞지 마.

6. 반경 경계 접촉, 일부 교차, 범위 밖, 명칭 누락, 관측소 1+3 선정, 결측 수위, 엑셀 저장 후 재열기, 기존 GeoNX 화면을 검증해 줘. 실행하지 못한 테스트와 필요한 키·자료를 명시해 줘. 결과는 가능한 한 단일 앱 파일로 작성하고 생략 부호나 미구현 함수 없이 제공해 줘. 기존 서비스가 실제로 갱신되었는지 확인하지 못했다면 배포 완료로 보고하지 마.

아래는 기존 GeoNX 원본이다.
```python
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
# Small-strain staged FEM with tension-positive stress and Y upward. Elements
# activate stress-free. Material changes retain accumulated stress and force.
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
# Conforming PSLG mesh for the specified layered circular tunnel.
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
    surface_edges=[]
    nodal_loads={}; pressure=float(spec.get("surface_pressure_kPa",0))
    for a,b in data["segments"]:
        if abs(xy[a,1]-top)<1e-7 and abs(xy[b,1]-top)<1e-7:
            surface_edges.append([int(a)+1,int(b)+1])
            length=max(0,min(max(xy[a,0],xy[b,0]),span[1])-max(min(xy[a,0],xy[b,0]),span[0]))
            if length:
                for node in (a+1,b+1): nodal_loads[int(node)]=(0,nodal_loads.get(int(node),(0,0))[1]-pressure*length/2)
    soil_groups=sorted({e["group"] for e in elements if e["kind"]=="triangle"})
    probes={name:int(np.argmin(np.linalg.norm(xy-np.array(p),axis=1)))+1 for name,p in {
        "천단":[cx,cy+radius],"지표 중앙":[cx,top],"좌측 측벽":[cx-radius,cy],"우측 측벽":[cx+radius,cy]}.items()}
    return Model.model_validate({"name":spec["name"],"nodes":nodes,"materials":materials,"elements":elements,
        "constraints":constraints,"nodal_loads":nodal_loads,"probes":probes,
        "metadata":{"K0":k0,"source":"explicit-parametric-spec","surface_edges":surface_edges,"strip_width_m":1.0,"initial_stress":"layered overburden + K0; equilibrated before displacement reset","spec":spec},
        "stages":[{"name":"01 원지반","activate":soil_groups},
                  {"name":"02 변위 초기화","reset_displacement":True},
                  {"name":"03 상반 굴착","deactivate":["exc_upper"]},
                  {"name":"04 상반 연성 지보","activate":["shot_upper","bolts"]},
                  {"name":"05 상반 경성 지보","material_changes":{"shot_upper":"shot_hard"}},
                  {"name":"06 하반 굴착","deactivate":["exc_lower"]},
                  {"name":"07 하반 연성 지보","activate":["shot_lower"]},
                  {"name":"08 하반 경성 지보","material_changes":{"shot_lower":"shot_hard"}}]})


# ---------- importers ----------
# Read-only model and interchange file inspection.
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
from urllib.parse import quote
from nfxp_artifacts import MAX_ARCHIVE_BYTES

class GTSClient:
    def __init__(self,url,token=''):
        self.url=url.rstrip('/'); self.session=requests.Session()
        if token: self.session.headers['Authorization']='Bearer '+token
    def request(self,method,path,**kwargs):
        response=self.session.request(method,self.url+path,timeout=(5,30),allow_redirects=False,**kwargs)
        if response.status_code>=300:
            try: detail=response.json().get('detail','접속 오류')
            except (ValueError,AttributeError): detail='접속 오류'
            finally: response.close()
            raise ValueError(f'로컬 에이전트: {response.status_code} {detail}')
        return response
    def health(self): return self.request('GET','/health').json()
    def submit(self, name, data, operation=None, building_plan=None, *, analysis_type=None, groundwater_plan=None,
               soil_plan=None):
        payload = {'filename': name, 'input_base64': base64.b64encode(data).decode('ascii'),
                   'sha256': hashlib.sha256(data).hexdigest()}
        if operation:
            payload.update(operation=operation, input_format='geonx-model-v1')
        if analysis_type is not None:
            payload['analysis_type'] = analysis_type
        if building_plan:
            field = 'surface_loads' if building_plan['payload']['schema'] == 'gts-surface-surcharge-v2' else 'building_loads'
            payload[field] = building_plan['payload']
            payload[field + '_sha256'] = building_plan['sha256']
        if groundwater_plan:
            payload['groundwater'] = groundwater_plan['payload']
            payload['groundwater_sha256'] = groundwater_plan['sha256']
        if soil_plan:
            payload['soil_materials'] = soil_plan['payload']
            payload['soil_materials_sha256'] = soil_plan['sha256']
        return self.request('POST', '/jobs', json=payload).json()

    def status(self, job_id):
        return self.request('GET', '/jobs/' + quote(job_id, safe='')).json()

    def artifacts(self, job_id):
        path = '/jobs/' + quote(job_id, safe='') + '/artifacts'
        with self.request('GET', path, stream=True) as response, io.BytesIO() as body:
            length = response.headers.get('Content-Length')
            if length and int(length) > MAX_ARCHIVE_BYTES:
                raise ValueError('작업 파일이 256 MiB 다운로드 한도를 초과합니다.')
            for chunk in response.iter_content(256 * 1024):
                if body.tell() + len(chunk) > MAX_ARCHIVE_BYTES:
                    raise ValueError('작업 파일이 256 MiB 다운로드 한도를 초과합니다.')
                body.write(chunk)
            return body.getvalue()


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
    from drawing_workspace import render_drawing
    from native_workspace import render_analysis_choice

    st.set_page_config(page_title='GTS 모델·결과', layout='wide')
    st.title('GTS 모델·결과')
    analysis_type = render_analysis_choice()
    render_drawing(analysis_type)
    gts_page(analysis_type)

def gts_page(analysis_type):
    from native_workspace import render
    url = _secret('NX_AGENT_URL')
    token = _secret('NX_AGENT_TOKEN')
    client = GTSClient(url or 'http://127.0.0.1:8765', token)
    try:
        render(client, bool(token), analysis_type, bridge_configured=bool(url))
    finally:
        client.session.close()


if __name__ == '__main__':
    app()
```
