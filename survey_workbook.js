{
  const XLS_NS='http://schemas.openxmlformats.org/spreadsheetml/2006/main';
  const REL_NS='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
  const xlsEncode=new TextEncoder(), xlsDecode=new TextDecoder();
  const safeText=s=>String(s??'').replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g,'');
  function part(files,name){
    if(!files[name])throw Error('양식의 필수 구성 요소가 없습니다.');
    const content=xlsDecode.decode(files[name]);
    if(/<!DOCTYPE/i.test(content))throw Error('지원하지 않는 엑셀 양식입니다.');
    const doc=new DOMParser().parseFromString(content,'application/xml');
    if(doc.getElementsByTagName('parsererror').length)throw Error('엑셀 양식을 읽을 수 없습니다.');
    return doc;
  }
  function populateSurveyTemplate(files,rows,scope){
    const book=part(files,'xl/workbook.xml');
    const rels=part(files,'xl/_rels/workbook.xml.rels');
    const tab=Array.from(book.getElementsByTagNameNS(XLS_NS,'sheet')).find(s=>s.getAttribute('name')==='반경 조사 결과');
    if(!tab)throw Error('‘반경 조사 결과’ 시트가 있는 기존 양식을 선택하세요.');
    const rel=Array.from(rels.getElementsByTagNameNS('*','Relationship')).find(r=>r.getAttribute('Id')===tab.getAttributeNS(REL_NS,'id'));
    const target=rel?.getAttribute('Target')??'';
    if(!/^(?:\/?xl\/)?worksheets\/sheet[0-9]+\.xml$/.test(target))throw Error('지원하지 않는 시트 경로입니다.');
    const name=target.startsWith('/')?target.slice(1):target.startsWith('xl/')?target:'xl/'+target;
    const sh=part(files,name), sheetData=sh.getElementsByTagNameNS(XLS_NS,'sheetData')[0];
    const byIndex=new Map(Array.from(sheetData.children).filter(e=>e.localName==='row').map(e=>[Number(e.getAttribute('r')),e]));
    const template=byIndex.get(4);
    if(!template)throw Error('양식의 첫 데이터 행(4행)이 없습니다.');
    const tags=new Map(Array.from(template.children).filter(e=>e.localName==='c').map(e=>[e.getAttribute('r').replace(/\d+$/,''),e.getAttribute('s')]));
    const columns=['B','C','D','E','F','G','H','I','J','K','M','N','P','Q'];
    const column=e=>e.getAttribute('r').replace(/\d+$/,'');
    function cell(row,n,c,value){
      let e=Array.from(row.children).find(e=>e.localName==='c'&&column(e)===c);
      if(!e){
        if(value==null||value==='')return;
        e=sh.createElementNS(XLS_NS,'c');e.setAttribute('r',c+n);
        if(tags.get(c)!=null)e.setAttribute('s',tags.get(c));
        const next=Array.from(row.children).find(k=>k.localName==='c'&&column(k)>c);
        row.insertBefore(e,next??null);
      }
      e.replaceChildren();e.removeAttribute('t');
      if(value==null||value==='')return;
      if(typeof value==='number'&&Number.isFinite(value)){
        const v=sh.createElementNS(XLS_NS,'v');v.textContent=String(value);e.append(v);
      }else{
        e.setAttribute('t','inlineStr');
        const q=sh.createElementNS(XLS_NS,'is'),v=sh.createElementNS(XLS_NS,'t');
        v.setAttributeNS('http://www.w3.org/XML/1998/namespace','xml:space','preserve');
        v.textContent=safeText(value);q.append(v);e.append(q);
      }
    }
    for(const [n,row] of byIndex)if(n>=4)for(const c of columns)cell(row,n,c,'');
    if(byIndex.has(1)){cell(byIndex.get(1),1,'B',rows.length);cell(byIndex.get(1),1,'P',scope);}
    rows.forEach((fields,i)=>{
      const n=i+4;let row=byIndex.get(n);
      if(!row){row=sh.createElementNS(XLS_NS,'row');row.setAttribute('r',String(n));sheetData.append(row);}
      for(const c of columns)cell(row,n,c,fields[c]);
    });
    const old=sh.getElementsByTagNameNS(XLS_NS,'dimension')[0];
    if(old)old.setAttribute('ref','A1:Q'+Math.max(314,rows.length+3,...byIndex.keys()));
    files[name]=xlsEncode.encode(new XMLSerializer().serializeToString(sh));
    return files;
  }
  const exportButton=document.createElement('button');exportButton.type='button';
  exportButton.textContent='기존 양식으로 Excel 다운로드';
  const picker=document.createElement('input');picker.type='file';picker.accept='.xlsx';picker.hidden=true;
  $('export').after(exportButton,picker);
  exportButton.onclick=()=>{
    if(!results.length){$('export-status').hidden=false;$('export-status').textContent='조사 범위의 건물이 표시된 뒤 내보낼 수 있습니다.';return;}
    picker.value='';picker.click();
  };
  picker.onchange=async()=>{
    const file=picker.files[0];if(!file)return;
    const status=$('export-status');status.hidden=false;
    try{
      if(file.size>20*1024*1024)throw Error('20 MB 이하의 XLSX 양식을 선택하세요.');
      if(!window.fflate)throw Error('엑셀 처리 모듈을 불러오지 못했습니다.');
      let max=0;
      const files=window.fflate.unzipSync(new Uint8Array(await file.arrayBuffer()),{filter:f=>{
        max+=f.originalSize;
        if(max>60*1024*1024)throw Error('양식 내부 데이터가 너무 큽니다.');
        return true;
      }});
      const rows=results.map((b,i)=>{
        const f=buildingSurveyFields(b.info), a=buildingAddress(b.info), jibun=buildingJibunAddress(b.info);
        const floor=b.info.floors??'';
        return {B:i+1,C:buildingDisplayName(b.info),D:/(로|길)\s*\d/.test(a??'')?a:'',
          E:jibun||(/(로|길)\s*\d/.test(a??'')?'':a),F:f.structure,
          G:f.height||f.area?(f.height||'미제공')+' ('+(f.area||'미제공')+')':'',
          H:floor!==''?(b.info.basement??'미제공')+'/'+floor:'',I:f.use,J:f.approvalDate,
          K:f.ageBand,M:f.seismic,N:f.ledger==='O'?'O':'',
          P:[f.zoning,b.info.verificationDifference,b.info.source].filter(Boolean).join(' · '),
          Q:Number(b.distance.toFixed(2))};
      });
      const bytes=window.fflate.zipSync(populateSurveyTemplate(files,rows,'중심선 양측 '+radius+' m | '+(sample?'가상 시연':projectMap?.source??'CAD')));
      const url=URL.createObjectURL(new Blob([bytes],{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}));
      const a=document.createElement('a');a.href=url;a.download='연도변조사_결과.xlsx';a.click();
      setTimeout(()=>URL.revokeObjectURL(url),3000);
      status.textContent='엑셀 다운로드 시작 · 건물하중 등 나머지 시트는 그대로 유지';
    }catch(error){status.textContent=error.message;}
  };
}
