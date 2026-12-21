{
  const sourceOrigin=window.origin;
  const status=$('hub-status'), button=$('hub-sync');
  let connected=false, job=null, pending=null;
  const byId=()=>projectMap?.buildings??[];
  const valid=/^[0-9]{10}[12][0-9]{8}$/;
  button.textContent='조사 범위 전체 건축HUB 동기화';
  const guidance=document.createElement('p');
  guidance.className='hint'; guidance.setAttribute('role','status');
  guidance.textContent='LH 씨:리얼 지도 자료를 도면과 겹칩니다. 지도에 없는 구간은 해당 구간의 자료가 필요합니다.';
  $('local-map').before(guidance);

  function nextBatch(){
    if(!job)return;
    if(sample||job.map!==projectMap||job.radius!==radius||job.line!==centerline){
      pending=null;job=null;button.disabled=false;
      status.textContent='도면 또는 조사 범위가 변경됐습니다. 현재 범위에서 다시 조회하세요.';
      return;
    }
    if(job.position>=job.parcels.length){
      status.textContent='건축HUB '+job.applied+'동 반영 · 일치 미확인 '+job.unmatched+'동 · 필지번호 없음 '+job.missing+'동 · 조회 실패 '+job.failed+'동';
      pending=null;job=null;button.disabled=false;return;
    }
    const group=job.parcels.slice(job.position,job.position+12);
    pending={id:crypto.randomUUID(),group};
    status.textContent='건축HUB '+job.position+'/'+job.parcels.length+'필지 확인 · '+job.applied+'동 반영 중';
    window.parent.postMessage({type:'survey-live-request',id:pending.id,pnus:group},sourceOrigin);
  }
  button.onclick=()=>{
    if(!connected){
      status.textContent='Streamlit Secrets에 건축HUB 일반 인증키 설정이 필요합니다.'; return;
    }
    if(sample||!projectMap?.map?.seereal||job)return;
    const groups=new Map();
    let missing=0;
    const mapBuildings=new Map(byId().map(b=>[b.id,b]));
    for(const row of results){
      const b=mapBuildings.get(row.id);
      if(!b)continue;
      const pnu=buildingHubIdentity(b.info).pnu;
      if(!valid.test(pnu??'')){missing++;continue;}
      if(!groups.has(pnu))groups.set(pnu,[]);
      groups.get(pnu).push(b);
    }
    if(!groups.size){status.textContent='현재 조사 범위에 필지고유번호가 있는 건물이 없습니다.';return;}
    job={groups,parcels:[...groups.keys()],position:0,applied:0,failed:0,unmatched:0,missing,map:projectMap,radius,line:centerline};
    button.disabled=true;
    nextBatch();
  };
  window.addEventListener('message',({source,origin,data})=>{
    if(source!==window.parent||origin!==sourceOrigin)return;
    if(data?.type==='survey-live-config'){
      connected=Boolean(data.enabled);
      if(!connected&&!job) status.textContent='건축HUB 대장 조회: 서버 인증키 미설정';
      return;
    }
    if(data?.type!=='survey-live-reply'||!job||pending?.id!==data.id)return;
    if(sample||job.map!==projectMap||job.radius!==radius||job.line!==centerline){nextBatch();return;}
    if(data.error){status.textContent=data.error;job=null;pending=null;button.disabled=false;return;}
    for(const pnu of pending.group){
      const original=job.groups.get(pnu), response=data.parcels?.[pnu];
      if(!Array.isArray(response?.records)){job.failed+=original.length;continue;}
      const candidates=original.map(b=>({info:{...b.info,
        ...(b.seerealInfo ? {name:b.seerealInfo.name,dong:b.seerealInfo.dong}: {})}}));
      matchBuildingTitles(candidates,response.records).forEach((record,i)=>{
        if(!record){job.unmatched++;return;}
        const b=original[i], originInfo=b.seerealInfo??b.info;
        const difference=buildingTitleDifferences(originInfo,record);
        const safe=Object.fromEntries(Object.entries(record).filter(([,value])=>value!=null&&value!==''));
        Object.assign(b.info,safe,{pnu,source:'국토교통부 건축HUB 표제부',verificationDifference:difference});
        if(safe.floors!=null)b.info.floorSource='국토교통부 건축HUB 표제부';
        job.applied++;
      });
    }
    job.position+=pending.group.length;
    pending=null;refresh();
    if(!job.applied&&job.position===job.parcels.length&&job.failed){
      status.textContent='건축HUB 조회 실패 · 공공데이터포털 활용 승인과 서버 인증키를 확인하세요.';
      job=null;button.disabled=false;return;
    }
    setTimeout(nextBatch,800);
  });
  window.parent.postMessage({type:'survey-live-ready'},sourceOrigin);
}
