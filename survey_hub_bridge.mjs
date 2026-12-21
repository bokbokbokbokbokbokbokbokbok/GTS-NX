export default function({parentElement, data, setTriggerValue}) {
  const host=parentElement.querySelector('.survey-live-host');
  let frame=host.querySelector('iframe');
  if (!frame) {
    frame=document.createElement('iframe');
    frame.title='연도변조사 지도';
    frame.style.cssText='width:100%;height:1200px;border:0;display:block';
    frame.sandbox='allow-scripts allow-same-origin allow-downloads allow-popups';
    frame.dataset.version=data.version;
    frame.srcdoc=data.html;
    host.appendChild(frame);
  } else if (frame.dataset.version!==data.version) {
    frame.dataset.version=data.version;
    frame.srcdoc=data.html;
  }
  const origin=window.location.origin;
  const deliver=(response)=>frame.contentWindow?.postMessage(response,origin);
  const receive=(event)=>{
    if (event.source!==frame.contentWindow || event.origin!==origin) return;
    const m=event.data;
    if(m?.type==='survey-live-ready') {
      deliver({type:'survey-live-config',enabled:data.enabled,origin});
      if(data.reply) deliver(data.reply);
    }
    if(m?.type==='survey-live-request' && data.enabled && Array.isArray(m.pnus) && m.pnus.length>=1 && m.pnus.length<=12 &&
        m.pnus.every(x=>typeof x==='string' && /^[0-9]{19}$/.test(x)) && typeof m.id==='string' && /^[\w-]{1,80}$/.test(m.id)) {
      setTriggerValue('query',{pnus:m.pnus,id:m.id});
    }
  };
  host.surveyBridgeCleanup?.();
  window.addEventListener('message',receive);
  host.surveyBridgeCleanup=()=>window.removeEventListener('message',receive);
  deliver({type:'survey-live-config',enabled:data.enabled,origin});
  if(data.reply) deliver(data.reply);
  return host.surveyBridgeCleanup;
}
