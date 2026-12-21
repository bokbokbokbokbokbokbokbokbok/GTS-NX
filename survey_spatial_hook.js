{
  const origin=window.origin;
  const badge=$('map-connection');
  let available=false, timer=0, pending=null, loaded=null, last='', notice='';
  for(const element of [document.querySelector('label[for="local-map"]'),$('local-map'),$('local-map-status'),$('forget-map')]){
    if(element)element.style.display='none';
  }
  function prepare(){
    const explicit=$('cad-crs').value;
    const [l,b,r,t]=mapBounds(centerline);
    const pad=Math.max(250,radius+20);
    const [a,c,d,e]=[l-pad,b-pad,r+pad,t+pad];
    const points=Array.from({length:9},(_,i)=>i/8).flatMap(f=>[[a+(d-a)*f,c],[a+(d-a)*f,e],[a,c+(e-c)*f],[d,c+(e-c)*f]]);
    const choices=[];
    for(const epsg of explicit?[explicit]:['5186','5179']){
      try{
        const alignment=projectedAlignment(window.proj4,mapReference(),epsg);
        const t=gridTransform(window.proj4,epsg,'4326');
        const box=mapBounds(points.map(pt=>t.forward(pt))).map((v,i)=>(i<2?Math.floor(v*1e6):Math.ceil(v*1e6))/1e6);
        if(box.every(Number.isFinite)&&box[0]>=124&&box[1]>=32&&box[2]<=132&&box[3]<=40)
          choices.push({epsg,box,alignment});
      }catch{}
    }
    if(choices.length!==1)throw Error('도면 좌표계·단위를 확인하세요. EPSG:5186 또는 EPSG:5179를 선택할 수 있습니다.');
    const p=choices[0];p.key=JSON.stringify([p.epsg,p.box]);return p;
  }
  const refreshBase=refresh;
  refresh=function(...args){
    const output=refreshBase(...args);
    if(!sample&&notice)badge.textContent=notice;
    enqueue();
    return output;
  };
  function apply(p, layers){
    const data=layers?.building;
    if(!Array.isArray(data?.features)){
      notice=data?.error||'공식 건물 도형을 받지 못했습니다.';badge.textContent=notice;return;
    }
    const conversion=gridTransform(window.proj4,'4326',p.epsg);
    function polys(feature){return feature.polygons.map(poly=>poly.map(ring=>ring.map(point=>conversion.forward(point))));}
    const footprints=readBuildings(data).map((item,i)=>{
      const shape=polys(item);
      return {...item,id:'public-gis:'+i,polygons:shape,bounds:mapBounds(shape.flat(2)),seerealInfo:item.info};
    });
    const roads=layers.road?.features?readBuildings(layers.road).map(item=>{
      const p=polys(item);return {polygons:p,bounds:mapBounds(p.flat(2))};
    }):[];
    const greenery=layers.green?.features?readBuildings(layers.green).filter(item=>/공원|녹지|완충|경관|연결녹지/.test(item.info.facility??'')).map(item=>{
      const p=polys(item);return {kind:'park',polygons:p,bounds:mapBounds(p.flat(2))};
    }):[];
    alignment=p.alignment;
    projectMap={source:'국토교통부 공식 공간정보',map:{seereal:{asOf:'실시간 조회'}},epsg:p.epsg,buildings:footprints,roads,greenery};
    const errors=[['road','계획도로'],['green','계획 공원·녹지']].filter(([key])=>layers[key]?.error).map(([,name])=>name);
    notice='국토교통부 공식 공간정보 · EPSG:'+p.epsg+' · 건물 '+footprints.length+'개 / 계획도로 '+roads.length+'개 / 계획 공원·녹지 '+greenery.length+'개'+(errors.length?' · '+errors.join(', ')+' 조회 실패':'');
    refresh();
  }
  function enqueue(force=false){
    clearTimeout(timer);
    if(sample||centerline.length<2)return;
    if(!available){badge.textContent='공식 공간정보 API 키 연결 후 주변 지도를 자동으로 그립니다.';return;}
    timer=setTimeout(()=>{
      if(sample||centerline.length<2)return;
      let p;
      try{p=prepare();}catch(e){badge.textContent=e.message;return;}
      if(!force&&last===p.key){
        if(!projectMap && loaded?.key===p.key)apply(p,loaded.layers);
        return;
      }
      const old=loaded?.projection?.box, b=p.box;
      if(!force&&old&&loaded.projection.epsg===p.epsg&&old[0]<=b[0]&&old[1]<=b[1]&&old[2]>=b[2]&&old[3]>=b[3]){
        last=p.key;loaded.key=p.key;
        if(!projectMap)apply(p,loaded.layers);
        return;
      }
      pending={id:crypto.randomUUID(),key:p.key};
      last=p.key; notice='공식 공간정보 지도 조회 중…';badge.textContent=notice;
      window.parent.postMessage({type:'survey-map-request',id:pending.id,box:p.box},origin);
    },550);
  }
  $('cad').addEventListener('change',()=>{pending=null;last='';notice='';loaded=null;});
  $('sample').addEventListener('click',()=>{pending=null;last='';notice='';loaded=null;});
  const alignBase=applyCadAlignment;
  applyCadAlignment=function(...args){const x=alignBase(...args);enqueue();return x;};
  window.addEventListener('message',({source,origin:incoming,data})=>{
    if(source!==window.parent||incoming!==origin)return;
    if(data?.type==='survey-live-config'){
      const first=!available&&data.mapEnabled;available=Boolean(data.mapEnabled);
      if(first||!available)enqueue();
      return;
    }
    if(data?.type!=='survey-map-reply'||data.id!==pending?.id||sample)return;
    let p;
    try{p=prepare();}catch{return;}
    if(p.key!==pending.key)return;
    pending=null;
    if(data.error){notice=data.error;badge.textContent=notice;return;}
    try{
      if(Array.isArray(data.layers?.building?.features))loaded={key:p.key,layers:data.layers,projection:p};
      apply(p,data.layers);
    }catch{notice='공식 공간정보 도형을 표시하지 못했습니다. 좌표계와 응답 형식을 확인하세요.';badge.textContent=notice;}
  });
  window.parent.postMessage({type:'survey-live-ready'},origin);
}
