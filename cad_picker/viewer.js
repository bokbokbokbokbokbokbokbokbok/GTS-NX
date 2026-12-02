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
let roadMode = false;
let firstMarker = null;
let hoverLine = null;
let lastClick = null;
let lineIndex = null;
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
  lineIndex={xy,levels,starts:new Uint32Array(pathCount),owner:new Uint32Array(n),
             end:new Uint32Array(n),next:new Uint32Array(n)};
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

function nearestLine(px,py) {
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
  byId("pick-status").textContent=message || guide;
  byId("cancel-road").hidden=!firstMarker;
  roadButton.setAttribute("aria-pressed",String(roadMode));
}

function clearRoadMode(message) {
  roadMode=false; firstMarker=null; hoverLine=null; lastClick=null;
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
  const y=item.y_max ?? bounds[3];
  const [left,base]=screen(item.x_min,y), [right]=screen(item.x_max,y);
  const focused=item.id===activeRoad || item.id===hoverRoad;
  for (const s of item.segments || []) drawRoadLine(s,focused ? "#253b82" : "#48649d",focused ? 3 : 2);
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

function drawRoadLine(line,color,weight) {
  const [ax,ay]=screen(line.x1,line.y1), [bx,by]=screen(line.x2,line.y2);
  ctx.save(); ctx.lineCap="round"; ctx.strokeStyle=color; ctx.lineWidth=weight;
  ctx.beginPath(); ctx.moveTo(ax,ay); ctx.lineTo(bx,by); ctx.stroke();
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
  if (roadMode) line=nearestLine(x,y);
  else {
    const badge=hitBadge(x,y);
    if (badge?.road) roadId=badge.id;
    else id=badge ? badge.id : hit(x,y);
    if (id==null && roadId==null) {
      const [wx,wy]=world(x,y), reach=4/camera.scale;
      for (const item of roads.values()) {
        const onRuler=wx>=item.x_min-reach && wx<=item.x_max+reach && Math.abs(wy-(item.y_max ?? bounds[3]))<=reach;
        const onSource=item.segments?.some(s=>distanceSquared(wx,wy,[s.x1,s.y1],[s.x2,s.y2])<=reach*reach);
        if (onRuler || onSource) { roadId=item.id; break; }
      }
    }
  }
  const [wx,wy]=world(x,y);
  byId("coordinates").value="X "+numberFormat.format(wx)+"   Y "+numberFormat.format(wy);
  canvas.style.cursor=(id!=null || roadId!=null || line) ? "pointer" : "grab";
  writeHoverName(id,roadId);
  if (line) byId("hover-name").value=isMarker(line) ? "수직 경계선" : "도로 선분 · X "+
        numberFormat.format(Math.min(line.x1,line.x2))+" ~ "+numberFormat.format(Math.max(line.x1,line.x2));
  if (hover!==id || hoverRoad!==roadId || hoverLine?.id!==line?.id) schedule();
  hover=id; hoverRoad=roadId; hoverLine=line;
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
  if (lastClick && time-lastClick.time<400 && Math.hypot(x-lastClick.x,y-lastClick.y)<=4) return;
  if (!roadMode) {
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
  lastClick={x,y,time};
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
      hover=null; hoverRoad=null; hoverLine=null; lastClick=null; fitted=false; canvas.style.cursor="grabbing"; schedule();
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
  if (!drag) { hover=null; hoverRoad=null; hoverLine=null; byId("hover-name").value=""; schedule(); }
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
  if (e.key==="Escape" && roadMode) { e.preventDefault(); clearRoadMode(); }
});
roadButton.onclick=()=>{
  const next=!roadMode;
  clearRoadMode(); roadMode=next; status();
  hover=null; hoverRoad=null; writeHoverName(null);
  canvas.style.cursor="grab";
  canvas.focus({preventScroll:true});
};
byId("cancel-road").onclick=()=>{ clearRoadMode(); canvas.focus({preventScroll:true}); };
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
  roadButton.hidden=!args.road_line_picker || !Array.isArray(args.roads);
  roadButton.disabled=blocked;
  if (roadButton.hidden && roadMode) clearRoadMode();
  if (!byTarget.has(hover) && !bySelected.has(hover)) hover=null;
  if (!roads.has(hoverRoad)) hoverRoad=null;
  writeHoverName(hover,hoverRoad);
  listChoices(); schedule(); setHeight();
});
new ResizeObserver(resize).observe(canvas);
new ResizeObserver(setHeight).observe(document.body);
resize();
send("streamlit:componentReady",{apiVersion:1});
