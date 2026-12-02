"use strict";

const byId = id => document.getElementById(id);
const canvas = byId("cad-surface");
const roadButton = byId("road-mode");
const ctx = canvas.getContext("2d");
const layerColors = ["#395867", "#698187", "#53779a", "#658876", "#928267", "#8b758a"];
const numberFormat = new Intl.NumberFormat("ko-KR", {maximumFractionDigits: 4});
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
let spanMode = null;
let startPoint = null;
let spanPreview = null;
let lastClick = null;
let vertices = null;
let cellSize = 1;
const gridSide = 162;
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

function indexVertices(extent,xy) {
  bounds=extent;
  // One-based indices keep empty cells at zero. Large drawings reuse their packed XY buffer.
  vertices={xy,heads:new Uint32Array(gridSide*gridSide),next:new Uint32Array(xy.byteLength/16)};
  cellSize=Math.max(bounds[2]-bounds[0],bounds[3]-bounds[1],1e-10)/160;
}

function rememberVertex(index,x,y) {
  const col=Math.max(0,Math.min(gridSide-1,Math.floor((x-bounds[0])/cellSize)));
  const row=Math.max(0,Math.min(gridSide-1,Math.floor((y-bounds[1])/cellSize)));
  const cell=row*gridSide+col;
  vertices.next[index]=vertices.heads[cell];
  vertices.heads[cell]=index+1;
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
  indexVertices(extent || (Number.isFinite(xmin) ? [xmin,ymin,xmax,ymax] : [0,0,1,1]),xy);
  const grouped = new Map();
  let index=0;
  for (const item of geometry) {
    if (!grouped.has(item.layer)) grouped.set(item.layer,new Path2D());
    addPath(grouped.get(item.layer),item.points,item.closed);
    for (const [x,y] of item.points) {
      xy.setFloat64(index*16,x,true); xy.setFloat64(index*16+8,y,true);
      rememberVertex(index++,x,y);
    }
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
  indexVertices(extent,xy);
  const [ox,oy]=bounds, tileWidth=(bounds[2]-ox)/16 || 1, tileHeight=(bounds[3]-oy)/16 || 1;
  const grouped=new Map();
  let off=0;
  for (let header=0; header<headers.byteLength; header+=8) {
    const layer=headers.getUint32(header,true), meta=headers.getUint32(header+4,true);
    const count=meta & 0x7fffffff, end=off+count*16;
    if (end>xy.byteLength || layer>=overview.layers.length) throw new Error("Invalid CAD overview path");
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
      rememberVertex(p/16,x,y);
    }
    if (meta>>>31) group.path.closePath();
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

function endpoint(px,py,confirm=false) {
  const [x,y]=world(px,py);
  const tol=6/camera.scale;
  const xlo=Math.max(0,Math.floor((x-tol-bounds[0])/cellSize));
  const ylo=Math.max(0,Math.floor((y-tol-bounds[1])/cellSize));
  const xhi=Math.min(161,Math.floor((x+tol-bounds[0])/cellSize));
  const yhi=Math.min(161,Math.floor((y+tol-bounds[1])/cellSize));
  let nearest=null, best=tol*tol, visited=0;
  if (vertices && (confirm || (xhi-xlo+1)*(yhi-ylo+1)<=256)) {
    for (let i=xlo; i<=xhi; i++) {
      for (let j=ylo; j<=yhi; j++) {
        for (let link=vertices.heads[j*gridSide+i]; link; link=vertices.next[link-1]) {
          // Bound pointer-move work at sheet scale. A deliberate click checks all nearby vertices.
          if (!confirm && ++visited>3000) return insideDrawing(x,y) ? {x,y} : null;
          const off=(link-1)*16;
          const vx=vertices.xy.getFloat64(off,true), vy=vertices.xy.getFloat64(off+8,true);
          const distance=(vx-x)**2+(vy-y)**2;
          if (distance<best) { best=distance; nearest={x:vx,y:vy,snapped:true}; }
          if (distance===0) return nearest;
        }
      }
    }
  }
  return nearest || (insideDrawing(x,y) ? {x,y} : null);
}

function insideDrawing(x,y) {
  return x>=bounds[0] && x<=bounds[2] && y>=bounds[1] && y<=bounds[3];
}

function status(message) {
  const road=spanMode==="road";
  const guide=road ? (startPoint ? "도로의 첫 끝점을 찍었습니다. 도로의 반대쪽 끝을 클릭하세요."
                                : "교통하중을 적용할 도로의 한쪽 끝을 클릭하세요.")
         : (startPoint
    ? "첫 끝점을 찍었습니다. 반대쪽 끝을 클릭하세요."
    : spanMode ? "건물의 한쪽 끝을 클릭하세요."
                : "건물 안을 클릭하세요. 선이 끊긴 건물은 양 끝을 찍으세요.");
  byId("pick-status").textContent=message || guide;
  byId("cancel-span").hidden=!startPoint;
  byId("span-mode").setAttribute("aria-pressed",String(spanMode==="building"));
  roadButton?.setAttribute("aria-pressed",String(road));
}

function cancelSpan(message) {
  startPoint=null; spanPreview=null; lastClick=null;
  status(message);
  schedule();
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
  const y=item.y_max ?? bounds[3];
  const [left,base]=screen(item.x_min,y), [right]=screen(item.x_max,y);
  const focused=item.id===activeRoad || item.id===hoverRoad;
  ctx.save();
  ctx.fillStyle=focused ? "rgba(55,87,179,.24)" : "rgba(55,87,179,.13)";
  ctx.fillRect(left,base-3,right-left,6);
  ctx.strokeStyle=focused ? "#253b82" : "#48649d"; ctx.lineWidth=focused ? 2.5 : 1.75;
  ctx.beginPath(); ctx.moveTo(left,base); ctx.lineTo(right,base);
  ctx.moveTo(left,base-5); ctx.lineTo(left,base+5);
  ctx.moveTo(right,base-5); ctx.lineTo(right,base+5); ctx.stroke();
  ctx.restore();
  drawBadge(item,(left+right)/2,base,focused,true);
}

function drawSpanPreview() {
  if (!startPoint && !spanPreview?.snapped) return;
  ctx.save();
  const road=spanMode==="road";
  ctx.strokeStyle=road ? "#334f99" : "#a24810"; ctx.fillStyle="#fafcfd"; ctx.lineWidth=2;
  const mark = (point) => {
    const [x,y]=screen(point.x,point.y);
    ctx.beginPath(); ctx.arc(x,y,4.5,0,Math.PI*2); ctx.fill(); ctx.stroke();
  };
  if (startPoint && spanPreview) {
    const [ax,ay]=screen(startPoint.x,startPoint.y);
    const [bx,by]=screen(spanPreview.x,spanPreview.y);
    ctx.fillStyle=road ? "rgba(58,95,185,.12)" : "rgba(218,140,57,.11)";
    ctx.fillRect(Math.min(ax,bx),0,Math.abs(bx-ax),height);
    ctx.beginPath(); ctx.setLineDash([6,4]); ctx.moveTo(ax,ay); ctx.lineTo(bx,by); ctx.stroke();
    ctx.setLineDash([]); ctx.fillStyle="#fafcfd";
  }
  if (startPoint) mark(startPoint);
  if (spanPreview) mark(spanPreview);
  ctx.restore();
}

function draw() {
  frame=0;
  if (!width || !height || !canvas.width || !canvas.height) return;
  ctx.setTransform(canvas.width/width,0,0,canvas.height/height,0,0);
  ctx.fillStyle="#f7fafb"; ctx.fillRect(0,0,width,height);
  grid();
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
  labelBoxes=[];
  for (const item of bySelected.values()) {
    const t=byTarget.get(item.id) || item;
    if (!Number.isFinite(t.x_min) || !Number.isFinite(t.x_max)) continue;
    const p=screen((t.x_min+t.x_max)/2,t.y_max ?? bounds[3]);
    drawBadge(item,p[0],p[1],item.id===active);
  }
  for (const item of roads.values()) drawRoad(item);
  drawSpanPreview();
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
  let id=null,roadId=null;
  if (!spanMode && !startPoint) {
    const badge=hitBadge(x,y);
    if (badge?.road) roadId=badge.id;
    else id=badge ? badge.id : hit(x,y);
    if (id==null && roadId==null) {
      const [wx,wy]=world(x,y), reach=4/camera.scale;
      for (const item of roads.values()) {
        if (wx>=item.x_min-reach && wx<=item.x_max+reach && Math.abs(wy-(item.y_max ?? bounds[3]))<=reach) {
          roadId=item.id; break;
        }
      }
    }
  }
  const previous=spanPreview;
  const found=id!=null || roadId!=null;
  spanPreview=found ? null : endpoint(x,y);
  const at=spanPreview ? [spanPreview.x,spanPreview.y] : world(x,y);
  const snap=spanPreview?.snapped ? " · 꼭짓점" : "";
  byId("coordinates").value="X "+numberFormat.format(at[0])+"   Y "+numberFormat.format(at[1])+snap;
  canvas.style.cursor=found ? "pointer" : (spanPreview ? "crosshair" : "grab");
  writeHoverName(id,roadId);
  if (startPoint || previous?.snapped || spanPreview?.snapped || hover!==id || hoverRoad!==roadId) schedule();
  hover=id; hoverRoad=roadId;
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
  spanMode=null;
  cancelSpan();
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
  if (lastClick && time-lastClick.time<400 && Math.hypot(x-lastClick.x,y-lastClick.y)<=4) {
    if (lastClick.startedSpan) cancelSpan();
    else lastClick=null;
    return;
  }
  lastClick={x,y,time,startedSpan:false};
  if (!spanMode && !startPoint && (hover!=null || hoverRoad!=null)) {
    choose(hoverRoad ?? hover,hoverRoad!=null);
    lastClick={x,y,time,startedSpan:false};
    return;
  }
  const p=endpoint(x,y,true);
  const road=spanMode==="road", name=road ? "도로" : "건물";
  if (!p) {
    status("도면 안에서 "+name+"의 "+(startPoint ? "반대쪽 " : "한쪽 ")+"끝을 클릭하세요.");
    return;
  }
  if (!startPoint) {
    startPoint=p; spanPreview=p; lastClick.startedSpan=true; hover=null; hoverRoad=null;
    status(); schedule();
    return;
  }
  if (p.x===startPoint.x) {
    status(name+" 폭을 정할 수 있도록 다른 X 위치의 끝점을 클릭하세요.");
    return;
  }
  const a=startPoint;
  startPoint=null; spanPreview=null; spanMode=null;
  emitPick({kind:road ? "road_span" : "span",x1:a.x,y1:a.y,x2:p.x,y2:p.y});
  status(road ? "도로 양 끝을 지정했습니다. 도로 번호를 클릭하면 교통하중을 편집할 수 있습니다."
              : "건물 양 끝을 지정했습니다. 다음 건물도 도면에서 선택할 수 있습니다.");
  schedule();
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
      hover=null; hoverRoad=null; spanPreview=null; lastClick=null; fitted=false; canvas.style.cursor="grabbing"; schedule();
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
  if (!drag) { hover=null; hoverRoad=null; spanPreview=null; byId("hover-name").value=""; schedule(); }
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
function cancelMode() {
  spanMode=null;
  cancelSpan("선택을 취소했습니다. 건물이나 도로를 다시 선택하세요.");
}
document.addEventListener("keydown", e=>{
  if (e.key==="Escape" && (spanMode || startPoint)) {
    e.preventDefault(); cancelMode();
  }
});
function toggleMode(mode) {
  spanMode=spanMode===mode ? null : mode;
  cancelSpan();
  hover=null; hoverRoad=null; writeHoverName(null);
  canvas.style.cursor=spanMode ? "crosshair" : "grab";
  canvas.focus({preventScroll:true});
}
byId("span-mode").onclick=()=>toggleMode("building");
if (roadButton) roadButton.onclick=()=>toggleMode("road");
byId("cancel-span").onclick=()=>{ cancelMode(); canvas.focus({preventScroll:true}); };
byId("zoom-in").onclick=()=>zoom(1.5);
byId("zoom-out").onclick=()=>zoom(1/1.5);
byId("fit").onclick=fit;
byId("choose").onclick=()=>choose(byId("candidate").value);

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
    spanMode=null; cancelSpan();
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
  byId("span-mode").disabled=blocked;
  if (roadButton) {
    roadButton.hidden=!Array.isArray(args.roads);
    roadButton.disabled=blocked;
    if (roadButton.hidden && spanMode==="road") cancelMode();
  }
  if (!byTarget.has(hover) && !bySelected.has(hover)) hover=null;
  if (!roads.has(hoverRoad)) hoverRoad=null;
  writeHoverName(hover,hoverRoad);
  listChoices(); schedule(); setHeight();
});
new ResizeObserver(resize).observe(canvas);
new ResizeObserver(setHeight).observe(document.body);
resize();
send("streamlit:componentReady",{apiVersion:1});
