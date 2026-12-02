"use strict";

const byId = id => document.getElementById(id);
const canvas = byId("cad-surface");
const sectionPickType = byId("section-pick-type");
const ctx = canvas.getContext("2d");
const layerColors = ["#395867", "#698187", "#53779a", "#658876", "#928267", "#8b758a"];
const numberFormat = new Intl.NumberFormat("ko-KR", {maximumFractionDigits: 4});
const headFormat = new Intl.NumberFormat("ko-KR",{minimumFractionDigits:3,maximumFractionDigits:3});
const origin = document.referrer ? new URL(document.referrer).origin : "*";

let view = null;
let bounds = [0, 0, 1, 1];
let layers = [];
let targets = [];
let byTarget = new Map();
let bySelected = new Map();
let roads = new Map();
let active = null;
let activeRoad = null;
let hover = null;
let hoverRoad = null;
let drag = null;
let blocked = false;
let frame = 0;
let width = 1, height = 1;
let camera = {x: 0, y: 0, scale: 1};
let fitted = true;
let labelBoxes = [];
let history = [];
let lastHeight = 0;
let roadMode = false;
let firstMarker = null;
let hoverLine = null;
let lastClick = null;
let lineIndex = null;
let water = null, waterMode = null, waterHover = null, waterOutline = null;
let waterGraphics = {};
let soil = null;
let soilRegions = [];
let soilMode = false;
let soilChoice = null;

function activeSoil() {
  return soil?.options?.find(option=>option.id===soilChoice) ||
         {name:soil?.active_name,color:soil?.active_color};
}
let hoverSoil = null;
const waterGuides = {
  water_reference:"기준 표고를 적용할 CAD 선 위의 지점을 클릭하세요.",
  water_profile:"지하수위를 나타내는 선을 클릭하세요. 꺾인 폴리선은 전체 형상을 사용합니다.",
  water_pump:"단면에서 양수 위치를 클릭하세요.",
  water_boundary_left:"계산에 사용할 좌측 경계의 X 위치를 클릭하세요.",
  water_boundary_right:"계산에 사용할 우측 경계의 X 위치를 클릭하세요."
};
const waterButtons = Object.fromEntries(Object.keys(waterGuides).map(key=>[key,byId(key.replaceAll("_","-"))]));
let overviewGroups = [];
const overviewCanvas = document.createElement("canvas");
let overviewCamera = null;

function send(type, data) {
  window.parent.postMessage({isStreamlitMessage: true, type, ...data}, origin === "null" ? "*" : origin);
}

function setHeight() {
  const next = Math.ceil(document.body.getBoundingClientRect().height);
  if (next !== lastHeight) {
    lastHeight = next;
    send("streamlit:setFrameHeight", {height: next});
  }
}

function fitScale() {
  const spanX = bounds[2] - bounds[0], spanY = bounds[3] - bounds[1];
  const sx = spanX ? Math.max(1, width-64) / spanX : Infinity;
  const sy = spanY ? Math.max(1, height-64) / spanY : Infinity;
  return Number.isFinite(Math.min(sx, sy)) ? Math.min(sx, sy) : 1;
}

function fit() {
  camera = {x: (bounds[0]+bounds[2])/2, y: (bounds[1]+bounds[3])/2, scale: fitScale()};
  fitted = true;
  schedule();
}

function world(px, py) {
  return [camera.x+(px-width/2)/camera.scale, camera.y-(py-height/2)/camera.scale];
}

function screen(x, y) {
  return [(x-camera.x)*camera.scale+width/2, -(y-camera.y)*camera.scale+height/2];
}

function zoom(factor, x=width/2, y=height/2) {
  const before = world(x, y);
  const base = fitScale();
  camera.scale = Math.min(base*1e5, Math.max(base/12, camera.scale*factor));
  const after = world(x, y);
  camera.x += before[0]-after[0];
  camera.y += before[1]-after[1];
  fitted = false;
  schedule();
}

function addPath(path, points, closed=false) {
  if (!points || !points.length) return;
  // Subtract the drawing origin before Path2D stores coordinates as floats.
  path.moveTo(points[0][0]-bounds[0], points[0][1]-bounds[1]);
  for (let i=1; i<points.length; ++i) path.lineTo(points[i][0]-bounds[0], points[i][1]-bounds[1]);
  if (closed) path.closePath();
}

function startLineIndex(extent,xy,pathCount) {
  bounds=extent;
  const n=xy.byteLength/16, span=Math.max(extent[2]-extent[0],extent[3]-extent[1]) || 1;
  const levels=[];
  for (let side=1; side<=256; side*=2) {
    levels.push({side,cell:span/side,heads:new Uint32Array(side*side),used:false});
  }
  lineIndex={xy,levels,starts:new Uint32Array(pathCount+1),profiles:new Uint8Array(pathCount),owner:new Uint32Array(n),
             end:new Uint32Array(n),next:new Uint32Array(n)};
  lineIndex.starts[pathCount]=n;
}

function markProfile(path,start,end,closed) {
  if (closed || end-start<2) return;
  const {xy}=lineIndex;
  const direction=Math.sign(xy.getFloat64((end-1)*16,true)-xy.getFloat64(start*16,true));
  for (let i=start; i<end-1; ++i) {
    const dx=xy.getFloat64((i+1)*16,true)-xy.getFloat64(i*16,true);
    if (lineIndex.end[i]!==i+1 || direction*dx<=0) return;
  }
  lineIndex.profiles[path]=1;
}

function indexLine(path,start,end) {
  const {xy,levels}=lineIndex;
  const x1=xy.getFloat64(start*16,true), y1=xy.getFloat64(start*16+8,true);
  const dx=xy.getFloat64(end*16,true)-x1, dy=xy.getFloat64(end*16+8,true)-y1;
  const span=Math.max(Math.abs(dx),Math.abs(dy));
  if (!span) return;
  // At this level a line spans at most one cell width. Its midpoint indexes it once.
  const level=levels[Math.min(levels.length-1,Math.max(0,Math.floor(Math.log2(levels[0].cell/span))))];
  const col=Math.max(0,Math.min(level.side-1,Math.floor(((x1-bounds[0])+dx/2)/level.cell)));
  const row=Math.max(0,Math.min(level.side-1,Math.floor(((y1-bounds[1])+dy/2)/level.cell)));
  const bucket=row*level.side+col;
  lineIndex.owner[start]=path; lineIndex.end[start]=end;
  lineIndex.next[start]=level.heads[bucket]; level.heads[bucket]=start+1; level.used=true;
}

function buildLayers(geometry,extent) {
  let xmin=Infinity, ymin=Infinity, xmax=-Infinity, ymax=-Infinity;
  let pointCount=0;
  for (const item of geometry) {
    pointCount+=item.points.length;
    for (const [x,y] of item.points) {
      xmin=Math.min(xmin,x); ymin=Math.min(ymin,y); xmax=Math.max(xmax,x); ymax=Math.max(ymax,y);
    }
  }
  const xy=new DataView(new ArrayBuffer(pointCount*16));
  startLineIndex(extent || (Number.isFinite(xmin) ? [xmin,ymin,xmax,ymax] : [0,0,1,1]),xy,geometry.length);
  const grouped = new Map();
  let index=0;
  for (const [path,item] of geometry.entries()) {
    if (!grouped.has(item.layer)) grouped.set(item.layer,new Path2D());
    addPath(grouped.get(item.layer),item.points,item.closed);
    const start=index;
    lineIndex.starts[path]=start;
    for (const [x,y] of item.points) {
      xy.setFloat64(index*16,x,true); xy.setFloat64(index*16+8,y,true);
      index++;
    }
    for (const leg of item.road_legs || []) {
      if (Number.isInteger(leg) && leg>=0 && start+leg+1<index) indexLine(path,start+leg,start+leg+1);
    }
    markProfile(path,start,index,item.closed);
  }
  layers = Array.from(grouped.values());
}

function unpackBase64(encoded) {
  const bytes=Uint8Array.fromBase64 ? Uint8Array.fromBase64(encoded)
        : Uint8Array.from(atob(encoded), letter=>letter.charCodeAt(0));
  return new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
}

function buildOverview(overview,extent) {
  const headers=unpackBase64(overview.paths), xy=unpackBase64(overview.xy);
  if (headers.byteLength%8 || xy.byteLength%16) throw new Error("Invalid CAD overview byte count");
  if (!extent) {
    let xmin=Infinity, ymin=Infinity, xmax=-Infinity, ymax=-Infinity;
    for (let off=0; off<xy.byteLength; off+=16) {
      const x=xy.getFloat64(off,true), y=xy.getFloat64(off+8,true);
      xmin=Math.min(xmin,x); ymin=Math.min(ymin,y); xmax=Math.max(xmax,x); ymax=Math.max(ymax,y);
    }
    extent=Number.isFinite(xmin) ? [xmin,ymin,xmax,ymax] : [0,0,1,1];
  }
  const mask=overview.road_legs ? unpackBase64(overview.road_legs) : null;
  if (mask && mask.byteLength!==Math.ceil(xy.byteLength/128)) throw new Error("Invalid CAD leg mask");
  startLineIndex(extent,xy,headers.byteLength/8);
  const [ox,oy]=bounds, tileWidth=(bounds[2]-ox)/16 || 1, tileHeight=(bounds[3]-oy)/16 || 1;
  const grouped=new Map();
  let off=0;
  for (let header=0; header<headers.byteLength; header+=8) {
    const layer=headers.getUint32(header,true), meta=headers.getUint32(header+4,true);
    const count=meta & 0x7fffffff, end=off+count*16;
    if (end>xy.byteLength || layer>=overview.layers.length) throw new Error("Invalid CAD overview path");
    const path=header/8;
    lineIndex.starts[path]=off/16;
    if (!count) continue;
    let left=Infinity, bottom=Infinity, right=-Infinity, top=-Infinity;
    for (let p=off; p<end; p+=16) {
      const x=xy.getFloat64(p,true), y=xy.getFloat64(p+8,true);
      left=Math.min(left,x); bottom=Math.min(bottom,y); right=Math.max(right,x); top=Math.max(top,y);
    }
    // Separate long outlines so that a frame around the sheet does not defeat viewport culling.
    const long=right-left>tileWidth*3 || top-bottom>tileHeight*3;
    const col=Math.floor(((left-ox)+(right-left)/2)/tileWidth);
    const row=Math.floor(((bottom-oy)+(top-bottom)/2)/tileHeight);
    const key=layer+":"+(long ? "long" : col+":"+row);
    let group=grouped.get(key);
    if (!group) {
      group={layer,path:new Path2D(),left,bottom,right,top}; grouped.set(key,group);
    } else {
      group.left=Math.min(group.left,left); group.right=Math.max(group.right,right);
      group.bottom=Math.min(group.bottom,bottom); group.top=Math.max(group.top,top);
    }
    for (let p=off; p<end; p+=16) {
      const x=xy.getFloat64(p,true), y=xy.getFloat64(p+8,true);
      if (p===off) group.path.moveTo(x-ox,y-oy); else group.path.lineTo(x-ox,y-oy);
      const start=p/16;
      if (mask && p+16<end && (mask.getUint8(start>>>3) & (1<<(start&7)))) indexLine(path,start,start+1);
    }
    if (meta>>>31) group.path.closePath();
    markProfile(path,off/16,end/16,Boolean(meta>>>31));
    off=end;
  }
  if (off!==xy.byteLength) throw new Error("Unreferenced CAD overview points");
  overviewGroups=Array.from(grouped.values()).sort((a,b)=>a.layer-b.layer);
}

function drawOverview() {
  const key=[canvas.width,canvas.height,camera.x,camera.y,camera.scale];
  if (!overviewCamera || key.some((v,i)=>v!==overviewCamera[i])) {
    overviewCanvas.width=canvas.width; overviewCanvas.height=canvas.height;
    const pen=overviewCanvas.getContext("2d");
    pen.setTransform(canvas.width/width,0,0,canvas.height/height,0,0);
    const [dx,dy]=screen(bounds[0],bounds[1]);
    pen.translate(dx,dy); pen.scale(camera.scale,-camera.scale);
    pen.lineJoin="round"; pen.lineCap="round"; pen.lineWidth=1.25/camera.scale;
    const [left,bottom]=world(-2,height+2), [right,top]=world(width+2,-2);
    for (const group of overviewGroups) {
      if (left>group.right || right<group.left || bottom>group.top || top<group.bottom) continue;
      pen.strokeStyle=layerColors[group.layer%layerColors.length]; pen.stroke(group.path);
    }
    overviewCamera=key;
  }
  ctx.drawImage(overviewCanvas,0,0,width,height);
}

function nearestLine(px,py,profileOnly=false) {
  if (!lineIndex) return null;
  const [x,y]=world(px,py), tolerance=6/camera.scale;
  const {xy,levels,owner,starts,end,next}=lineIndex;
  let best=tolerance*tolerance, winner=-1;
  for (const level of levels) {
    if (!level.used) continue;
    // A segment can reach half its cell size from its indexed midpoint on either axis.
    const pad=tolerance+level.cell/2;
    const col0=Math.max(0,Math.floor((x-bounds[0]-pad)/level.cell));
    const row0=Math.max(0,Math.floor((y-bounds[1]-pad)/level.cell));
    const col1=Math.min(level.side-1,Math.floor((x-bounds[0]+pad)/level.cell));
    const row1=Math.min(level.side-1,Math.floor((y-bounds[1]+pad)/level.cell));
    for (let row=row0; row<=row1; ++row) {
      for (let col=col0; col<=col1; ++col) {
        for (let link=level.heads[row*level.side+col]; link; link=next[link-1]) {
          const i=link-1, a=i*16, b=end[i]*16;
          if (profileOnly && !lineIndex.profiles[owner[i]]) continue;
          const ax=xy.getFloat64(a,true), ay=xy.getFloat64(a+8,true);
          const bx=xy.getFloat64(b,true), by=xy.getFloat64(b+8,true);
          const dx=bx-ax, dy=by-ay;
          const t=Math.min(1,Math.max(0,((x-ax)*dx+(y-ay)*dy)/(dx*dx+dy*dy)));
          const d=((x-ax)-t*dx)**2+((y-ay)-t*dy)**2;
          if (d<best || (d===best && (winner<0 || i<winner))) { best=d; winner=i; }
        }
      }
    }
  }
  if (winner<0) return null;
  const path=owner[winner], a=winner*16, b=end[winner]*16;
  return {id:path+":"+(winner-starts[path]),x1:xy.getFloat64(a,true),y1:xy.getFloat64(a+8,true),
          x2:xy.getFloat64(b,true),y2:xy.getFloat64(b+8,true)};
}

function isMarker(line) {
  const dy=Math.abs(line.y2-line.y1);
  return dy>0 && Math.abs(line.x2-line.x1)<=dy*1e-8;
}

function markerX(line) {
  return line.x1+(line.x2-line.x1)/2;
}

function status(message) {
  let guide="건물 안을 클릭해 선택하세요.";
  if (roadMode) guide=firstMarker ? "첫 경계선을 선택했습니다. 도로 반대편의 수직 경계선을 클릭하세요."
                                 : "도로선을 클릭하세요. 수직 경계선으로 표시된 도로는 양쪽 선을 하나씩 클릭하세요.";
  if (waterMode) guide=waterGuides[waterMode];
  if (soilMode) {
    const name=activeSoil().name;
    guide=name==="배정 해제" ? "배정을 해제할 지층 내부를 클릭하세요."
                           : "배정할 지반 ‘"+name+"’ · 지층 내부를 클릭하세요.";
  }
  byId("pick-status").textContent=message || guide;
  byId("cancel-road").hidden=!firstMarker;
  for (const [key,button] of Object.entries(waterButtons)) button.setAttribute("aria-pressed",String(key===waterMode));
}

function clearRoadMode(message) {
  roadMode=false; firstMarker=null; hoverLine=null; lastClick=null;
  soilMode=false; hoverSoil=null;
  soilChoice=null; sectionPickType.value="building";
  renderSoilSettings(true);
  waterMode=null; waterHover=null; waterOutline=null;
  status(message); schedule();
}

function signedArea(ring) {
  if (ring.length < 3) return 0;
  const [ox,oy] = ring[0];
  let sum = 0;
  for (let i=1; i<ring.length; ++i) {
    sum += (ring[i-1][0]-ox)*(ring[i][1]-oy) - (ring[i][0]-ox)*(ring[i-1][1]-oy);
  }
  return sum/2;
}

function prepareTarget(t) {
  const stroke = new Path2D();
  for (const path of t.paths) addPath(stroke,path);
  const fills = (t.polygons || []).map(rings => {
    const shape = new Path2D();
    for (const ring of rings) addPath(shape,ring,true);
    const area = Math.abs(signedArea(rings[0])) - rings.slice(1).reduce((a,r) => a+Math.abs(signedArea(r)),0);
    return {shape, rings, area};
  });
  return {...t, stroke, fills};
}

function updateViewport() {
  const lo = world(0,height), hi = world(width,0);
  [canvas.dataset.xmin,canvas.dataset.ymin] = lo;
  [canvas.dataset.xmax,canvas.dataset.ymax] = hi;
}

function schedule() {
  if (!frame) frame=requestAnimationFrame(draw);
}

function resize() {
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const nextWidth=Math.round(rect.width*dpr), nextHeight=Math.round(rect.height*dpr);
  if (nextWidth<1 || nextHeight<1) {
    width=0; height=0;
    setHeight();
    return;
  }
  if (canvas.width!==nextWidth || canvas.height!==nextHeight ||
      width!==rect.width || height!==rect.height) {
    width=Math.max(1,rect.width); height=Math.max(1,rect.height);
    canvas.width=nextWidth; canvas.height=nextHeight;
    if (fitted) fit(); else schedule();
  }
  setHeight();
}

function niceStep(value) {
  const base = 10**Math.floor(Math.log10(value));
  return ([1,2,5,10].find(k => k >= value/base) || 10)*base;
}

function grid() {
  const [xmin,ymin]=world(0,height), [xmax,ymax]=world(width,0);
  const step=niceStep(70/camera.scale);
  ctx.strokeStyle="#e6edef"; ctx.lineWidth=1; ctx.beginPath();
  const x0=Math.ceil(xmin/step)*step, y0=Math.ceil(ymin/step)*step;
  for (let i=0; i<=Math.ceil((xmax-xmin)/step); i++) {
    const x=screen(x0+i*step,ymin)[0];
    ctx.moveTo(x,0); ctx.lineTo(x,height);
  }
  for (let i=0; i<=Math.ceil((ymax-ymin)/step); i++) {
    const y=screen(xmin,y0+i*step)[1];
    ctx.moveTo(0,y); ctx.lineTo(width,y);
  }
  ctx.stroke();
}

function drawTarget(t, color, fill, weight) {
  ctx.fillStyle=fill;
  for (const {shape} of t.fills) ctx.fill(shape,"evenodd");
  ctx.strokeStyle=color; ctx.lineWidth=weight/camera.scale;
  ctx.stroke(t.stroke);
}

function drawBadge(item, x, y, isActive, road=false) {
  const label=road ? "도로 "+item.number : item.number+"번";
  ctx.font="600 12px sans-serif";
  const bw=ctx.measureText(label).width+13, bh=21;
  const bx=x-bw/2;
  let by=road ? y+5 : y-bh-4;
  if (road && by+bh>height) by=y-bh-5;
  if (road) {
    for (const box of labelBoxes) {
      if (bx<box.x+box.w && bx+bw>box.x && by<box.y+box.h && by+bh>box.y) {
        by=box.y+box.h+3;
      }
    }
  }
  if (bx+bw < 0 || bx>width || by+bh < 0 || by>height) return;
  ctx.fillStyle=road ? (isActive ? "#253b82" : "#48649d") : (isActive ? "#914817" : "#21695f");
  ctx.beginPath(); ctx.roundRect(bx,by,bw,bh,5); ctx.fill();
  ctx.fillStyle="white"; ctx.textAlign="center"; ctx.textBaseline="middle";
  ctx.fillText(label,x,by+bh/2);
  labelBoxes.push({id:item.id,road,x:bx,y:by,w:bw,h:bh});
}

function drawRoad(item) {
  const focused=item.id===activeRoad || item.id===hoverRoad;
  for (const s of item.segments || []) drawRoadLine(s,focused ? "#253b82" : "#48649d",focused ? 3 : 2);
  const yMax=item.y_max ?? bounds[3], yMin=item.y_min ?? yMax;
  const [x,y]=screen(item.x_min+(item.x_max-item.x_min)/2, yMin+(yMax-yMin)/2);
  drawBadge(item,x,y,focused,true);
}

function drawRoadLine(line,color,weight) {
  const [ax,ay]=screen(line.x1,line.y1), [bx,by]=screen(line.x2,line.y2);
  ctx.save(); ctx.lineCap="round"; ctx.strokeStyle=color; ctx.lineWidth=weight;
  ctx.beginPath(); ctx.moveTo(ax,ay); ctx.lineTo(bx,by); ctx.stroke();
  ctx.restore();
}

function validPoint(p) {
  return Array.isArray(p) && p.length===2 && p.every(Number.isFinite);
}

function containsSoil(region,x,y) {
  return x>=region.left && x<=region.right && y>=region.bottom && y<=region.top &&
         pointInRing(x,y,region.rings[0]) && !region.rings.slice(1).some(hole=>pointInRing(x,y,hole));
}

function setSoil(props) {
  const next=props && typeof props.scope_id==="string" && props.scope_id ? props : null;
  const changed=next?.scope_id!==soil?.scope_id || next?.active_name!==soil?.active_name;
  if (changed) {
    lastClick=null; hoverSoil=null;
    history=history.filter(e=>e.soil_scope_id===undefined);
  }
  soil=next;
  const groups=new Map();
  for (const option of soil?.options || []) {
    if (!groups.has(option.category)) {
      const group=document.createElement("optgroup");
      group.label=option.category;
      groups.set(option.category,group);
    }
    groups.get(option.category).append(new Option(option.name,option.id));
  }
  if (soilChoice && !soil?.options?.some(option=>option.id===soilChoice)) clearRoadMode();
  sectionPickType.replaceChildren(new Option("건물","building"),new Option("도로 선","road"),...groups.values());
  sectionPickType.value=soilChoice || (roadMode ? "road" : "building");
  sectionPickType.disabled=blocked;
  soilRegions=[];
  for (const item of soil?.regions || []) {
    const rings=item.rings;
    if (typeof item.id!=="string" || !rings?.length ||
        !rings.every(ring=>Array.isArray(ring) && ring.length>=3 && ring.every(validPoint))) continue;
    const path=new Path2D();
    for (const ring of rings) addPath(path,ring,true);
    let left=Infinity,right=-Infinity,bottom=Infinity,top=-Infinity;
    for (const [x,y] of rings[0]) {
      left=Math.min(left,x); right=Math.max(right,x); bottom=Math.min(bottom,y); top=Math.max(top,y);
    }
    const area=Math.abs(signedArea(rings[0]))-rings.slice(1).reduce((sum,r)=>sum+Math.abs(signedArea(r)),0);
    if (!(area>0)) continue;
    const label=validPoint(item.label_point) ? item.label_point : [(left+right)/2,(bottom+top)/2];
    soilRegions.push({id:item.id,rings,path,left,right,bottom,top,area,label});
  }
  soilRegions.sort((a,b)=>a.area-b.area);
  if (!soil || !activeSoil().name || !soilRegions.length) {
    if (soilMode) clearRoadMode();
  } else if (soilMode && changed) status();
  renderSoilSettings(false);
}

function soilColor(color) {
  return typeof color==="string" && /^#(?:[a-f\d]{3}|[a-f\d]{6})$/i.test(color) ? color : "#90765a";
}

function drawSoil() {
  if (!soil) return;
  const [left,bottom]=world(0,height),[right,top]=world(width,0);
  const [ox,oy]=screen(bounds[0],bounds[1]);
  ctx.save();ctx.translate(ox,oy);ctx.scale(camera.scale,-camera.scale);
  for (let i=soilRegions.length-1;i>=0;i--) {
    const r=soilRegions[i];
    if (r.left>right || r.right<left || r.bottom>top || r.top<bottom) continue;
    const assignment=soil.assignments?.[r.id], hovered=soilMode && hoverSoil===r.id;
    if (assignment || hovered) {
      ctx.fillStyle=soilColor(hovered ? activeSoil().color : assignment.color);
      ctx.globalAlpha=hovered ? .38 : .23;
      ctx.fill(r.path,"evenodd");
    }
    if (soilMode) {
      ctx.strokeStyle=hovered ? "#714629" : "#876c54";
      ctx.globalAlpha=hovered ? 1 : .42;
      ctx.lineWidth=(hovered ? 3 : .85)/camera.scale;
      ctx.stroke(r.path);
    }
  }
  ctx.restore();
}

function drawSoilNames() {
  if (!soil) return;
  ctx.save();ctx.font="600 12px sans-serif";ctx.textAlign="center";ctx.textBaseline="middle";
  ctx.lineJoin="round";ctx.lineWidth=3;ctx.strokeStyle="rgba(255,255,255,.93)";ctx.fillStyle="#493b32";
  for (const r of soilRegions) {
    const name=soil.assignments?.[r.id]?.name;
    if (!name) continue;
    const [x,y]=screen(...r.label);
    if (x<0 || x>width || y<0 || y>height) continue;
    ctx.strokeText(name,x,y);ctx.fillText(name,x,y);
  }
  ctx.restore();
}

function overlayPaths(lines) {
  const path=new Path2D();
  let count=0;
  for (const line of lines || []) {
    if (Array.isArray(line) && line.length>=2 && line.every(validPoint)) { addPath(path,line); count++; }
  }
  return count ? path : null;
}

function setWater(props) {
  const next=props && typeof props.scope_id==="string" && props.scope_id ? props : null;
  const changedScope=next?.scope_id!==water?.scope_id;
  if (changedScope) {
    if (!roadMode && !soilMode) clearRoadMode();
    history=history.filter(e=>e.water_scope_id===undefined);
  }
  water=next;
  byId("water-tools").hidden=!water;
  const available={
    water_reference:water && (!water.pick_kind || water.pick_kind==="water_reference"),
    water_profile:water && (!water.pick_kind || water.pick_kind==="water_profile"),
    water_pump:water?.allow_pump,water_boundary_left:water?.bounds_pick,water_boundary_right:water?.bounds_pick
  };
  for (const [kind,button] of Object.entries(waterButtons)) {
    button.hidden=!available[kind]; button.disabled=blocked;
  }
  if (waterMode && !available[waterMode]) clearRoadMode();
  waterButtons.water_reference.textContent=water?.reference_label || "기준점 선택";
  const xlines=[];
  for (const item of water?.xlines || []) {
    if (typeof item.id!=="string" || !item.id.startsWith("xline:") || !Array.isArray(item.points) || item.points.length!==2 ||
        !item.points.every(validPoint) || item.points[0][0]===item.points[1][0]) continue;
    const [[x1,y1],[x2,y2]]=item.points;
    xlines.push({id:item.id,x1,y1,x2,y2});
  }
  waterGraphics={input:overlayPaths([water?.profile]),results:overlayPaths(water?.result_paths),xlines,heads:[]};
  if (waterGraphics.input && Array.isArray(water.heads_m)) {
    let ends=[water.profile[0],water.profile[water.profile.length-1]];
    if (ends[0][0]>ends[1][0]) ends.reverse();
    for (let i=0; i<2; ++i) {
      if (Number.isFinite(water.heads_m[i])) {
        waterGraphics.heads.push({point:ends[i],right:i===1,label:(i===0?"좌 ":"우 ")+headFormat.format(water.heads_m[i])+" m"});
      }
    }
  }
  byId("water-heads").textContent=waterGraphics.heads.map(h=>h.label).join(" · ");
  byId("legend-profile").hidden=!waterGraphics.input;
  byId("legend-result").hidden=!waterGraphics.results;
  byId("water-legend").hidden=!waterGraphics.input && !waterGraphics.results;
}

function lineProjection(line,x,y) {
  const dx=line.x2-line.x1,dy=line.y2-line.y1;
  const t=Math.min(1,Math.max(0,((x-line.x1)*dx+(y-line.y1)*dy)/(dx*dx+dy*dy)));
  const sx=line.x1+t*dx,sy=line.y1+t*dy;
  return {line,t,x:sx,y:sy,d2:(sx-x)**2+(sy-y)**2};
}

function waterHit(px,py) {
  const [x,y]=world(px,py), profile=waterMode==="water_profile";
  const line=nearestLine(px,py,profile);
  let snap=line ? lineProjection(line,x,y) : null;
  if (profile) {
    for (const xl of waterGraphics.xlines) {
      const hit=lineProjection(xl,x,y);
      if (hit.d2<=(6/camera.scale)**2 && (!snap || hit.d2<=snap.d2)) snap=hit;
    }
  }
  if (snap || profile || waterMode==="water_reference") return snap;
  return x>=bounds[0] && x<=bounds[2] && y>=bounds[1] && y<=bounds[3] ? {x,y} : null;
}

function profileOutline(line) {
  const path=new Path2D();
  if (line.id.startsWith("xline:")) {
    addPath(path,[[line.x1,line.y1],[line.x2,line.y2]]);
  } else {
    const id=Number(line.id.split(":")[0]),{xy,starts}=lineIndex;
    for (let i=starts[id]; i<starts[id+1]; ++i) {
      const x=xy.getFloat64(i*16,true)-bounds[0],y=xy.getFloat64(i*16+8,true)-bounds[1];
      if (i===starts[id]) path.moveTo(x,y); else path.lineTo(x,y);
    }
  }
  return path;
}

function waterStroke(path,color,weight,dash=[]) {
  if (!path) return;
  const [x,y]=screen(bounds[0],bounds[1]);
  ctx.save(); ctx.translate(x,y); ctx.scale(camera.scale,-camera.scale);
  ctx.lineJoin="round"; ctx.strokeStyle=color; ctx.lineWidth=weight/camera.scale;
  ctx.setLineDash(dash.map(v=>v/camera.scale)); ctx.stroke(path); ctx.restore();
}

function pointMark(x,y,color,label) {
  const [px,py]=screen(x,y);
  ctx.save(); ctx.fillStyle="white";ctx.strokeStyle=color;ctx.lineWidth=2;
  ctx.beginPath();ctx.arc(px,py,4.5,0,2*Math.PI);ctx.fill();ctx.stroke();
  if (label) {
    ctx.font="600 11px sans-serif"; ctx.textBaseline="bottom"; ctx.textAlign="left";
    ctx.lineWidth=3;ctx.strokeStyle="white";ctx.strokeText(label,px+7,py-3);
    ctx.fillStyle=color;ctx.fillText(label,px+7,py-3);
  }
  ctx.restore();
}

function drawHeadLabels() {
  ctx.save();ctx.font="600 11px sans-serif";ctx.textAlign="left";ctx.textBaseline="middle";
  let previous=null;
  for (const head of waterGraphics.heads) {
    const [x,y]=screen(...head.point);
    if (x<0 || x>width || y<0 || y>height) continue;
    const w=ctx.measureText(head.label).width+10;
    const left=Math.max(1,Math.min(width-w-1,head.right ? x-w-4 : x+4));
    let top=Math.max(1,Math.min(height-19,y-23));
    if (previous && left<previous.right && left+w>previous.left && Math.abs(top-previous.top)<18) {
      top=top+18<height-18 ? top+18 : top-18;
    }
    ctx.fillStyle="rgba(246,253,255,.95)";ctx.fillRect(left,top,w,17);
    ctx.fillStyle="#075e76";ctx.fillText(head.label,left+5,top+8.5);
    previous={left,right:left+w,top};
  }
  ctx.restore();
}

function drawWater() {
  if (!water) return;
  if (water?.extent?.length===2) {
    ctx.save(); ctx.strokeStyle="#708397"; ctx.lineWidth=1; ctx.setLineDash([3,6]); ctx.beginPath();
    for (const x of water.extent) {
      if (!Number.isFinite(x)) continue;
      const [px]=screen(x,0); ctx.moveTo(px,0); ctx.lineTo(px,height);
    }
    ctx.stroke(); ctx.restore();
  }
  if (waterMode==="water_profile") {
    for (const xl of waterGraphics.xlines) drawRoadLine(xl,"#579daa",1.4);
  }
  // Paint the dashed input last so coincident computed and input heads are both legible.
  waterStroke(waterGraphics.results,"#a64164",3.5);
  waterStroke(waterGraphics.input,"#087594",2.2,[8,5]);
  drawHeadLabels();
  if (validPoint(water.reference)) pointMark(...water.reference,"#087594","기준점");
  if (validPoint(water.pump)) pointMark(...water.pump,"#873c5f","양수");
  if (waterHover && waterMode) {
    if (waterMode==="water_profile") waterStroke(waterOutline,"#03768e",4);
    else {
      if (waterHover.line) drawRoadLine(waterHover.line,"#087594",2);
      pointMark(waterHover.x,waterHover.y,"#087594");
    }
  }
}

function draw() {
  frame=0;
  if (!width || !height || !canvas.width || !canvas.height) return;
  ctx.setTransform(canvas.width/width,0,0,canvas.height/height,0,0);
  ctx.fillStyle="#f7fafb"; ctx.fillRect(0,0,width,height);
  grid();
  drawSoil();
  if (overviewGroups.length) drawOverview();
  ctx.save();
  const [dx,dy]=screen(bounds[0],bounds[1]);
  ctx.translate(dx,dy); ctx.scale(camera.scale,-camera.scale);
  ctx.lineJoin="round"; ctx.lineCap="round"; ctx.lineWidth=1.25/camera.scale;
  layers.forEach((path,i) => {
    ctx.strokeStyle=layerColors[i%layerColors.length]; ctx.stroke(path);
  });
  for (const target of targets) {
    if (target.automatic && !bySelected.has(target.id)) drawTarget(target,"#298579","rgba(62,156,139,.1)",1.5);
  }
  for (const item of bySelected.values()) {
    const t=byTarget.get(item.id);
    if (t) {
      if (item.id===active) drawTarget(t,"#b76323","rgba(233,157,70,.27)",2.6);
      else drawTarget(t,"#176d63","rgba(53,147,130,.21)",2.2);
    }
    if ((!t || item.x_min!==t.x_min || item.x_max!==t.x_max) &&
        Number.isFinite(item.x_min) && Number.isFinite(item.x_max)) {
      const y=(item.y_max ?? bounds[3])-bounds[1];
      ctx.strokeStyle="#ae672c"; ctx.lineWidth=2.5/camera.scale;
      if (t) ctx.setLineDash([6/camera.scale,3/camera.scale]);
      ctx.beginPath(); ctx.moveTo(item.x_min-bounds[0],y); ctx.lineTo(item.x_max-bounds[0],y); ctx.stroke();
      ctx.setLineDash([]);
    }
  }
  if (hover && byTarget.has(hover)) drawTarget(byTarget.get(hover),"#c36a29","rgba(226,144,58,.18)",2.5);
  ctx.restore();
  drawSoilNames();
  drawWater();
  labelBoxes=[];
  for (const item of bySelected.values()) {
    const t=byTarget.get(item.id) || item;
    if (!Number.isFinite(t.x_min) || !Number.isFinite(t.x_max)) continue;
    const p=screen((t.x_min+t.x_max)/2,t.y_max ?? bounds[3]);
    drawBadge(item,p[0],p[1],item.id===active);
  }
  for (const item of roads.values()) drawRoad(item);
  if (firstMarker) drawRoadLine(firstMarker,"#213987",4);
  if (hoverLine && hoverLine.id!==firstMarker?.id) drawRoadLine(hoverLine,"#3078c2",4);
  updateViewport();
}

function pointInRing(x,y,ring) {
  let inside=false;
  for (let i=0,j=ring.length-1; i<ring.length; j=i++) {
    const [ax,ay]=ring[i], [bx,by]=ring[j];
    if ((ay>y)!==(by>y) && x<(bx-ax)*(y-ay)/(by-ay)+ax) inside=!inside;
  }
  return inside;
}

function distanceSquared(x,y,a,b) {
  const dx=b[0]-a[0],dy=b[1]-a[1],len=dx*dx+dy*dy;
  const s=len ? Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/len)) : 0;
  return (x-a[0]-s*dx)**2+(y-a[1]-s*dy)**2;
}

function hitBadge(px,py) {
  for (let i=labelBoxes.length-1; i>=0; --i) {
    const box=labelBoxes[i];
    if (px>=box.x && px<=box.x+box.w && py>=box.y && py<=box.y+box.h) return box;
  }
  return null;
}

function hit(px,py) {
  const [x,y]=world(px,py), reach=4/camera.scale;
  const hits=[];
  for (const t of targets) {
    if (x<t.x_min-reach || x>t.x_max+reach || y<t.y_min-reach || y>t.y_max+reach) continue;
    const containing=t.fills.filter(f => f.rings.reduce((inside,r) => inside!==pointInRing(x,y,r),false));
    let near=Infinity;
    for (const path of t.paths) {
      for (let i=1; i<path.length; i++) near=Math.min(near,distanceSquared(x,y,path[i-1],path[i]));
    }
    if (!containing.length && near>reach*reach) continue;
    const area=containing.length ? Math.min(...containing.map(f=>f.area)) : (t.x_max-t.x_min)*(t.y_max-t.y_min);
    hits.push({id:t.id,rank:(t.automatic ? 0 : 2)+(containing.length ? 0 : 1),near,area});
  }
  hits.sort((a,b) => a.rank-b.rank || (a.rank%2 ? a.near-b.near : 0) || a.area-b.area);
  if (hits.length) return hits[0].id;
  for (const item of bySelected.values()) {
    if (byTarget.has(item.id)) continue;
    const yBar=item.y_max ?? bounds[3];
    if (x>=item.x_min-reach && x<=item.x_max+reach && Math.abs(y-yBar)<=reach) return item.id;
  }
  return null;
}

function local(e) {
  const rect=canvas.getBoundingClientRect();
  return [e.clientX-rect.left,e.clientY-rect.top];
}

function writeHoverName(id, roadId=null) {
  const picked=roadId==null ? bySelected.get(id) : roads.get(roadId);
  let text="";
  if (picked) {
    text=roadId==null ? picked.number+"번 건물" : "도로 "+picked.number;
    if (Number.isFinite(picked.pressure_kpa)) text+=" · "+numberFormat.format(picked.pressure_kpa)+" kPa";
  } else if (byTarget.has(id)) {
    text="클릭하여 건물 선택";
  }
  byId("hover-name").value=text;
}

function updateHover(x,y) {
  let id=null,roadId=null,line=null;
  const [wx,wy]=world(x,y);
  let region=null;
  if (soilMode) {
    region=soilRegions.find(r=>containsSoil(r,wx,wy)) || null;
  } else if (waterMode) {
    const snap=waterHit(x,y);
    if (waterMode==="water_profile" && snap?.line.id!==waterHover?.line.id) {
      waterOutline=snap ? profileOutline(snap.line) : null;
    }
    waterHover=snap;
  } else if (roadMode) line=nearestLine(x,y);
  else {
    const badge=hitBadge(x,y);
    if (badge?.road) roadId=badge.id;
    else id=badge ? badge.id : hit(x,y);
    if (id==null && roadId==null) {
      const [wx,wy]=world(x,y), reach=4/camera.scale;
      for (const item of roads.values()) {
        const onSource=item.segments?.some(s=>distanceSquared(wx,wy,[s.x1,s.y1],[s.x2,s.y2])<=reach*reach);
        if (onSource) { roadId=item.id; break; }
      }
    }
  }
  const [cursorX,cursorY]=waterHover ? [waterHover.x,waterHover.y] : [wx,wy];
  byId("coordinates").value="X "+numberFormat.format(cursorX)+"   Y "+numberFormat.format(cursorY);
  canvas.style.cursor=waterHover ? "crosshair" : ((id!=null || roadId!=null || line || region) ? "pointer" : "grab");
  writeHoverName(id,roadId);
  if (line) byId("hover-name").value=isMarker(line) ? "수직 경계선" : "도로 선분 · X "+
        numberFormat.format(Math.min(line.x1,line.x2))+" ~ "+numberFormat.format(Math.max(line.x1,line.x2));
  if (waterHover?.line) byId("hover-name").value=waterMode==="water_profile" ? "수위선 전체 선택" : "CAD 선 위의 점";
  if (region) byId("hover-name").value=soil.assignments?.[region.id]?.name || "미배정 지층";
  if (waterMode || hover!==id || hoverRoad!==roadId || hoverLine?.id!==line?.id || hoverSoil!==(region?.id ?? null)) schedule();
  hover=id; hoverRoad=roadId; hoverLine=line;
  hoverSoil=region?.id ?? null;
}

function emitPick(value) {
  const nonce = crypto.randomUUID ? crypto.randomUUID() : Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
  const event={...value,view_id:view,nonce};
  history.push(event);
  if (history.length>32) history.shift();
  send("streamlit:setComponentValue",{value:{...event,events:history.slice()},dataType:"json"});
}

function choose(id,road=false) {
  if (blocked || !view || (road ? !roads.has(id) : !byTarget.has(id) && !bySelected.has(id))) return;
  clearRoadMode();
  if (road) {
    emitPick({kind:"road_focus",id});
    byId("announcement").textContent="도로 "+roads.get(id).number+" 교통하중을 선택했습니다.";
    return;
  }
  emitPick({id});
  byId("announcement").textContent=bySelected.has(id) ? bySelected.get(id).number+"번 건물을 선택했습니다." : "건물 선택을 보냈습니다.";
}

function pickAt(x,y,time) {
  if (blocked || !view) return;
  if (lastClick && time-lastClick.time<400 && Math.hypot(x-lastClick.x,y-lastClick.y)<=4 &&
      (!soilMode || hoverSoil===lastClick.region)) return;
  if (soilMode) {
    const material=activeSoil();
    if (!hoverSoil || !material.name) return;
    const removing=material.name==="배정 해제";
    if (removing && !soil.assignments?.[hoverSoil]) return;
    const hydraulic = soil.coupled && !removing ? {
      saturated_weight:readOptionalNumber("soil-saturated"), ky:readOptionalNumber("soil-ky")
    } : undefined;
    if (hydraulic && (hydraulic.saturated_weight === null || Object.values(hydraulic).some(v=>v!==null && !(v>0 && Number.isFinite(v))))) {
      status("포화단위중량과 입력한 수직 투수계수는 양수여야 합니다.");
      return;
    }
    emitPick({kind:"soil_region",id:hoverSoil,soil_scope_id:soil.scope_id,material_name:material.name,
              material_id:material.id,pipe:byId("pipe-variant").value,stage:byId("pipe-stage").value,hydraulic});
    status(removing ? "지층 배정 해제를 요청했습니다. 다른 지층도 클릭할 수 있습니다."
                    : "‘"+material.name+"’ 배정을 요청했습니다. 다른 지층도 클릭할 수 있습니다.");
  } else if (waterMode) {
    if (!waterHover || !water) { status(waterGuides[waterMode]); return; }
    const {line,t,x:cx,y:cy}=waterHover;
    const event={kind:waterMode,water_scope_id:water.scope_id};
    if (waterMode==="water_profile") {
      event.segment_id=line.id;
      if (!line.id.startsWith("xline:")) event.path_index=Number(line.id.split(":")[0]);
    } else {
      event.x=cx; event.y=cy;
      if (line) { event.segment_id=line.id; event.t=t; }
    }
    emitPick(event);
    clearRoadMode(waterButtons[event.kind].textContent+" 완료");
  } else if (!roadMode) {
    if (hover==null && hoverRoad==null) return;
    choose(hoverRoad ?? hover,hoverRoad!=null);
  } else if (!hoverLine) {
    status(firstMarker ? "반대편 수직 경계선 위를 클릭하세요." : "도로에 그려진 선 위를 클릭하세요.");
  } else if (firstMarker) {
    if (!isMarker(hoverLine) || markerX(firstMarker)===markerX(hoverLine) || firstMarker.id===hoverLine.id) {
      status("도로 반대편의 다른 수직 경계선을 클릭하세요.");
    } else {
      emitPick({kind:"road_line",segments:[firstMarker,hoverLine]});
      clearRoadMode("두 경계선 사이를 도로로 선택했습니다. 도로 번호를 클릭하면 교통하중을 편집할 수 있습니다.");
    }
  } else if (isMarker(hoverLine)) {
    firstMarker=hoverLine;
    status(); schedule();
  } else {
    emitPick({kind:"road_line",segments:[hoverLine]});
    clearRoadMode("도로선을 선택했습니다. 도로 번호를 클릭하면 교통하중을 편집할 수 있습니다.");
  }
  lastClick={x,y,time,region:hoverSoil};
}

canvas.addEventListener("pointerdown",e=>{
  if (!e.isPrimary) { if (drag) drag.moved=true; return; }
  if (e.button!==0) return;
  canvas.focus({preventScroll:true});
  const [x,y]=local(e);
  drag={id:e.pointerId,x,y,cx:camera.x,cy:camera.y,moved:false};
  canvas.setPointerCapture(e.pointerId);
});
canvas.addEventListener("pointermove",e=>{
  const [x,y]=local(e);
  if (drag && drag.id===e.pointerId) {
    const dx=x-drag.x,dy=y-drag.y;
    if (Math.hypot(dx,dy)>4) drag.moved=true;
    if (drag.moved) {
      camera.x=drag.cx-dx/camera.scale; camera.y=drag.cy+dy/camera.scale;
      hover=null; hoverRoad=null; hoverLine=null; waterHover=null; waterOutline=null; hoverSoil=null;
      lastClick=null; fitted=false; canvas.style.cursor="grabbing"; schedule();
    }
  } else if (!drag) updateHover(x,y);
});
canvas.addEventListener("pointerup",e=>{
  if (!drag || drag.id!==e.pointerId) return;
  const [x,y]=local(e), click=!drag.moved && Math.hypot(x-drag.x,y-drag.y)<=4;
  drag=null;
  if (canvas.hasPointerCapture(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
  if (x<0 || y<0 || x>width || y>height) return;
  updateHover(x,y);
  if (click) pickAt(x,y,e.timeStamp);
});
canvas.addEventListener("lostpointercapture",()=>{drag=null;});
canvas.addEventListener("pointercancel",()=>{drag=null;});
canvas.addEventListener("pointerleave",()=>{
  if (!drag) { hover=null; hoverRoad=null; hoverLine=null; waterHover=null; waterOutline=null; hoverSoil=null; byId("hover-name").value=""; schedule(); }
});
canvas.addEventListener("wheel",e=>{
  e.preventDefault();
  lastClick=null;
  if (drag) drag.moved=true;
  const [x,y]=local(e);
  const delta=e.deltaY*(e.deltaMode===1 ? 16 : e.deltaMode===2 ? height : 1);
  zoom(Math.exp(-Math.max(-450,Math.min(450,delta))*.0015),x,y);
  updateHover(x,y);
},{passive:false});
canvas.addEventListener("keydown",e=>{
  if (e.key==="Home") fit();
  else if (e.key==="+" || e.key==="=") zoom(1.5);
  else if (e.key==="-") zoom(1/1.5);
  else if (["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(e.key)) {
    const step=35/camera.scale;
    if (e.key==="ArrowLeft") camera.x-=step;
    if (e.key==="ArrowRight") camera.x+=step;
    if (e.key==="ArrowUp") camera.y+=step;
    if (e.key==="ArrowDown") camera.y-=step;
    fitted=false; schedule();
  } else return;
  e.preventDefault();
});
document.addEventListener("keydown", e=>{
  if (e.key==="Escape" && (roadMode || waterMode || soilMode)) { e.preventDefault(); clearRoadMode(); }
});
const pipeChoices=[["small-2","소구경 · 2열"],["small-3","소구경 · 3열"],
                   ["large-2","대구경 · 2열"],["large-3","대구경 · 3열"]];
let soilSettingsKey="";
function readOptionalNumber(id) {
  const input=byId(id);
  if (input.validity.badInput) return NaN;
  return input.value==="" ? null : input.valueAsNumber;
}
function renderSoilSettings(reset) {
  const material=activeSoil();
  const show=soilMode && material.id && material.id!=="unassign";
  byId("soil-settings").hidden=!show;
  byId("soil-properties").hidden=!show;
  if (!show) {soilSettingsKey="";return;}
  const pipe=byId("pipe-variant");
  const key=material.id+":"+Boolean(soil.coupled);
  if (reset || key!==soilSettingsKey) {
    pipe.value="";
    byId("pipe-stage").value="";
    byId("soil-saturated").value=material.saturated_weight ?? "";
    byId("soil-ky").value=material.isotropic ? "" : material.ky ?? "";
    soilSettingsKey=key;
  }
  const value=pipe.value;
  pipe.replaceChildren(new Option("무보강",""),...pipeChoices.filter(([id])=>material.variants[id])
                       .map(([id,label])=>new Option(label,id)));
  pipe.value=material.variants[value] ? value : "";
  byId("pipe-stage-label").hidden=!pipe.value;
  for(const label of document.querySelectorAll(".hydraulic")) label.hidden=!soil.coupled;
  const variant=material.variants[pipe.value];
  const base="변형계수 "+numberFormat.format(material.young_modulus_mpa)+" MPa · 점착력 "+numberFormat.format(material.cohesion_kpa)+" kPa";
  byId("soil-properties").value=variant ? "원지반 "+base+" → 보강 후 변형계수 "+
    numberFormat.format(variant.young_modulus_mpa)+" MPa · 점착력 "+numberFormat.format(variant.cohesion_kpa)+" kPa" : base;
}
byId("pipe-variant").onchange=()=>renderSoilSettings(false);
sectionPickType.onchange=()=>{
  const choice=sectionPickType.value;
  clearRoadMode();
  if (choice==="building") return;
  if (choice==="road") {
    roadMode=true;
    sectionPickType.value=choice;
    hover=null;hoverRoad=null;
    status();schedule();
    return;
  }
  if (!soilRegions.length) {
    status("도면에서 닫힌 지층 영역을 찾지 못했습니다.");
    return;
  }
  soilChoice=choice;
  sectionPickType.value=choice;
  soilMode=true;
  hover=null; hoverRoad=null;
  renderSoilSettings(true);status();schedule();
};
for (const [kind,button] of Object.entries(waterButtons)) {
  button.onclick=()=>{
    const next=waterMode===kind ? null : kind;
    clearRoadMode();waterMode=next;hover=null;hoverRoad=null;
    writeHoverName(null);status();canvas.focus({preventScroll:true});
  };
}

byId("cancel-road").onclick=()=>{ clearRoadMode(); canvas.focus({preventScroll:true}); };
byId("zoom-in").onclick=()=>zoom(1.5);
byId("zoom-out").onclick=()=>zoom(1/1.5);
byId("fit").onclick=fit;
byId("choose").onclick=()=>choose(byId("candidate").value);

let renderedLoads="";
function renderLoadEditor() {
  const items=[...Array.from(bySelected.values(),item=>["building",item]),
               ...Array.from(roads.values(),item=>["road",item])];
  const panel=byId("loads-panel");
  panel.hidden=!items.length;
  const signature=JSON.stringify(items.map(([kind,item])=>[kind,item.id,item.number,item.pressure_kpa]));
  if (signature===renderedLoads) return;
  renderedLoads=signature;
  const rows=items.map(([kind,item])=>{
    const row=document.createElement("form");
    row.className="load-row";
    const label=document.createElement("label");
    label.textContent=item.number+"번 "+(kind==="road"?"도로 교통하중":"건물 하중")+" (kPa)";
    const input=document.createElement("input");
    input.id="load-"+kind+"-"+item.number;label.htmlFor=input.id;
    input.type="number";input.min="0";input.step="any";input.required=true;
    input.value=item.pressure_kpa ?? "";
    const save=document.createElement("button");save.type="submit";save.textContent="적용";
    const remove=document.createElement("button");remove.type="button";remove.textContent="제외";
    remove.setAttribute("aria-label",label.textContent+" 제외");
    row.onsubmit=e=>{
      e.preventDefault();
      if (!blocked && input.reportValidity() && Number.isFinite(input.valueAsNumber))
        emitPick({kind:"load_pressure",object_type:kind,id:item.id,pressure_kpa:input.valueAsNumber});
    };
    remove.onclick=()=>{if(!blocked)emitPick({kind:"load_remove",object_type:kind,id:item.id});};
    row.append(label,input,save,remove);
    return row;
  });
  byId("load-editor").replaceChildren(...rows);
  if (rows.length) panel.open=true;
}
function listChoices() {
  if (!byId("keyboard").open) return;
  const list=byId("candidate"), remembered=list.value;
  const options=document.createDocumentFragment();
  for (const t of targets) {
    const item=bySelected.get(t.id), option=document.createElement("option");
    option.value=t.id;
    const prefix=item ? item.number+"번 건물" : t.automatic ? "인식 후보" : "외곽선";
    option.textContent=prefix+" · X "+numberFormat.format(t.x_min)+" ~ "+numberFormat.format(t.x_max);
    options.appendChild(option);
  }
  list.replaceChildren(options);
  if (byTarget.has(remembered)) list.value=remembered;
  list.disabled=!targets.length || blocked;
  byId("choose").disabled=list.disabled;
}
byId("keyboard").addEventListener("toggle",()=>{listChoices();setHeight();});

window.addEventListener("message",event=>{
  if (event.source!==window.parent || event.data?.type!=="streamlit:render") return;
  if (origin!=="*" && origin!=="null" && event.origin!==origin) return;
  const args=event.data.args;
  const newView=view!==args.view_id;
  if (newView) {
    view=args.view_id; history=[]; hover=null; hoverRoad=null; drag=null;
    clearRoadMode();
    byId("coordinates").value="CAD 좌표"; byId("hover-name").value="";
    let extent=args.bounds;
    if (extent && !Array.isArray(extent)) {
      extent=[extent.x_min ?? extent.xmin,extent.y_min ?? extent.ymin,
              extent.x_max ?? extent.xmax,extent.y_max ?? extent.ymax];
    }
    if (!extent || extent.length!==4 || !extent.every(Number.isFinite) ||
        extent[0]>extent[2] || extent[1]>extent[3]) extent=null;
    overviewGroups=[]; overviewCamera=null; layers=[];
    if (args.overview) {
      try { buildOverview(args.overview,extent); }
      catch (error) {
        console.error("CAD overview",error);
        buildLayers(args.geometry || [],extent);
        status("전체 도면을 표시하지 못했습니다. 파일을 확인해 주세요.");
      }
    } else buildLayers(args.geometry || [],extent);
    fit();
  }
  targets=(args.targets || []).map(prepareTarget);
  byTarget=new Map(targets.map(t=>[t.id,t]));
  bySelected=new Map((args.selected || []).map(item=>[item.id,item]));
  roads=new Map((args.roads || []).map(item=>[item.id,item]));
  active=args.active_id;
  activeRoad=args.active_road_id;
  blocked=Boolean(event.data.disabled);
  setWater(args.water);
  setSoil(args.soil);
  if (!byTarget.has(hover) && !bySelected.has(hover)) hover=null;
  if (!roads.has(hoverRoad)) hoverRoad=null;
  writeHoverName(hover,hoverRoad);
  listChoices(); renderLoadEditor(); schedule(); setHeight();
});
new ResizeObserver(resize).observe(canvas);
new ResizeObserver(setHeight).observe(document.body);
resize();
send("streamlit:componentReady",{apiVersion:1});
