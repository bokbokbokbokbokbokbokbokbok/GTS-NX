/* Only the buffered geographic bounds leave the browser, not CAD contents. */
{
  const parentOrigin=window.origin;
  const livePanel=document.createElement('p');
  livePanel.className='hint';
  livePanel.setAttribute('role','status');
  const retry=document.createElement('button');
  retry.type='button'; retry.textContent='브이월드 건물 다시 조회'; retry.hidden=true;
  $('alignment-panel').after(livePanel,retry);
  let enabled=false, receipt=null, timer, lastKey='', requestId='', lookupKey='', liveResult=null;
  function projectionForLine() {
    const explicit=$('cad-crs').value;
    const [l,b,r,t]=mapBounds(centerline);
    const margin=Math.max(1,radius)+10;
    const expanded=[l-margin,b-margin,r+margin,t+margin];
    const [x0,y0,x1,y1]=expanded;
    const corners=Array.from({length:9},(_,i)=>i/8).flatMap(f=>[
      [x0+f*(x1-x0),y0],[x0+f*(x1-x0),y1],[x0,y0+f*(y1-y0)],[x1,y0+f*(y1-y0)]]);
    const choices=[];
    for(const epsg of explicit?[explicit]:['5186','5179']) {
      try {
        const mid=projectedAlignment(window.proj4,mapReference(),epsg);
        const transform=gridTransform(window.proj4,epsg,'4326');
        const geo=mapBounds(corners.map(pt=>transform.forward(pt)));
        if(!geo.every(Number.isFinite)||geo[0]<124||geo[1]<32||geo[2]>132||geo[3]>40)continue;
        choices.push({epsg,box:geo.map((n,i)=>(i<2?Math.floor(n*1e6):Math.ceil(n*1e6))/1e6),mid});
      } catch {}
    }
    if(choices.length!==1)throw Error('도면의 실제 좌표계와 단위를 확인하세요. 지도 좌표 정합에서 선택할 수 있습니다.');
    return choices[0];
  }
  function showLive(result) {
    const {collection,projection,snapshot}=result;
    const convert=gridTransform(window.proj4,'4326',projection.epsg);
    const next=readBuildings(collection).map((building,i)=>{
      const polygons=building.polygons.map(poly=>poly.map(ring=>ring.map(point=>convert.forward(point))));
      return {...building,id:'vworld:'+i,detailKey:'vworld:'+i,polygons,bounds:mapBounds(polygons.flat(2))};
    });
    alignment=projection.mid;
    projectMap={map:{seereal:{asOf:'실시간 조회'}},epsg:projection.epsg,source:'브이월드 GIS 건물통합 · 실시간',buildings:next,roads:[],greenery:[]};
    refresh();
    $('map-connection').textContent='브이월드 건물통합 · 실시간 조회 · EPSG:'+projection.epsg;
    livePanel.textContent='실시간 조회 완료 · 후보 '+next.length+'동 / 조사 반경 안 '+results.length+'동';
  }
  function plan(force=false) {
    clearTimeout(timer);
    if(!enabled||sample||centerline.length<2)return;
    timer=setTimeout(()=>{
      if(sample||centerline.length<2)return;
      let projection;
      try { projection=projectionForLine(); }
      catch(e) { livePanel.textContent=e.message; return; }
      const snap=JSON.stringify([projection.epsg,projection.box]);
      if (!force && snap===lastKey) {
        if(liveResult?.snapshot===snap && !projectMap?.source?.startsWith('브이월드'))showLive(liveResult);
        return;
      }
      lastKey=snap; requestId=crypto.randomUUID(); lookupKey=snap;
      receipt={id:requestId,projection,snapshot:snap};
      livePanel.textContent='브이월드 건물 조회 중…';
      window.parent.postMessage({type:'survey-live-request',id:requestId,box:projection.box},parentOrigin);
    },550);
  }
  window.addEventListener('message',({source,origin,data})=>{
    if(source!==window.parent||origin!==parentOrigin)return;
    if(data?.type==='survey-live-config') {
      const first=data.enabled&&!enabled;
      enabled=Boolean(data.enabled); retry.hidden=!enabled;
      if(!enabled)livePanel.textContent='실시간 건물 조회: 서버에 브이월드 키 설정 필요';
      if(first)plan();
    }
    if(data?.type==='survey-live-reply' && data.id===receipt?.id && !sample) {
      let current;
      try{const p=projectionForLine(); current=JSON.stringify([p.epsg,p.box]);}catch{return;}
      if(current!==lookupKey)return;
      if(data.error){livePanel.textContent=data.error;return;}
      try{liveResult={collection:data.collection,projection:receipt.projection,snapshot:current};showLive(liveResult);}
      catch{livePanel.textContent='건물 도형을 도면에 표시할 수 없습니다. 좌표계를 확인하세요.';}
    }
  });
  retry.onclick=()=>plan(true);
  const align=applyCadAlignment;
  applyCadAlignment=function(...args){const out=align(...args);plan();return out;};
  const updateLine=updateCenterline;
  updateCenterline=function(...args){const out=updateLine(...args);plan();return out;};
  const refreshStatus=refresh;
  refresh=function(...args){
    const out=refreshStatus(...args);
    if(enabled&&!sample&&centerline.length>1)plan();
    return out;
  };
  $('cad').addEventListener('change',()=>{receipt=null;lastKey='';liveResult=null;});
  $('sample').addEventListener('click',()=>{receipt=null;lastKey='';liveResult=null;livePanel.textContent='';});
  window.parent.postMessage({type:'survey-live-ready'},parentOrigin);
}
