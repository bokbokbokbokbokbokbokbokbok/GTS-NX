"""Gov portal building register lookup; raw CAD and LH map files stay in the browser."""
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, HTTPRedirectHandler, build_opener
from urllib.parse import urlencode, unquote
import json
import math
import re

ENDPOINT = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
PNU = re.compile(r"([0-9]{5})([0-9]{5})([12])([0-9]{4})([0-9]{4})", re.ASCII)
BATCH = 12

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def parcel_parameters(pnu):
    m=PNU.fullmatch(pnu) if isinstance(pnu,str) else None
    if not m: raise ValueError("필지고유번호 형식 오류")
    a,b,c,d,e=m.groups()
    return dict(sigunguCd=a,bjdongCd=b,platGbCd="1" if c=="2" else "0",bun=d,ji=e)

def records(payload):
    response=payload.get("response") if isinstance(payload,dict) else None
    if not isinstance(response,dict):
        raise ValueError("공공데이터포털 키 또는 응답 형식을 확인하세요.")
    code=str((response.get("header") or {}).get("resultCode",""))
    if code in ("03","3"): return []
    if code not in ("0","00"): raise ValueError("건축HUB 요청이 승인되지 않았습니다.")
    body=response.get("body") or {}
    rows=(body.get("items") or {}).get("item",[]) if isinstance(body.get("items"),dict) else []
    if isinstance(rows,dict):rows=[rows]
    if not isinstance(rows,list) or int(body.get("totalCount") or 0)>len(rows):
        raise ValueError("필지의 전체 표제부를 확인하지 못했습니다.")
    def txt(x): return str(x).strip()[:250] if isinstance(x,(str,int,float)) else ""
    def num(x, floor=False):
        try:
            n=float(x)
            if not math.isfinite(n) or n<0 or (floor and not n.is_integer()) or (not floor and n==0): return None
            return int(n) if floor else n
        except (TypeError,ValueError): return None
    out=[]
    for row in rows:
        if not isinstance(row,dict): continue
        fields={target:txt(row.get(source)) for target,source in {
            "registryId":"mgmBldrgstPk","buildingId":"bldgId","name":"bldNm","dong":"dongNm",
            "roadAddress":"newPlatPlc","jibunAddress":"platPlc","approvalDate":"useAprDay"}.items()}
        fields.update(structure=txt(row.get("strctCdNm") or row.get("etcStrct")),
                      use=txt(row.get("mainPurpsCdNm") or row.get("etcPurps")),
                      floors=num(row.get("grndFlrCnt"),True),basement=num(row.get("ugrndFlrCnt"),True),
                      height=num(row.get("heit")),area=num(row.get("archArea")),ledger=True)
        seismic=txt(row.get("rserthqkDsgnApplyYn")).upper()
        if seismic in ("0","N","1","Y"): fields["seismic"]="내진 적용" if seismic in ("1","Y") else "내진 미적용"
        zone=", ".join(dict.fromkeys(t for k in ("jiyukCdNm","jiguCdNm","guyukCdNm") if (t:=txt(row.get(k)))))
        if zone: fields["zoning"]=zone
        out.append(fields)
    return out

def remote_read(pnu,key):
    params=parcel_parameters(pnu)|dict(serviceKey=unquote(key),_type="json",numOfRows=100,pageNo=1)
    try:
        with build_opener(NoRedirect()).open(Request(ENDPOINT+"?"+urlencode(params),
             headers={"Accept":"application/json"}),timeout=6) as r:
            content=r.read(2_000_001)
            if len(content)>2_000_000: raise ValueError("건축HUB 응답이 너무 큽니다.")
            return json.loads(content)
    except Exception:
        raise RuntimeError("건축HUB 연결 또는 인증 상태를 확인하세요.") from None

def fetch_batch(pnus,key,reader=remote_read):
    if not isinstance(pnus,list) or not 1<=len(pnus)<=BATCH:
        raise ValueError("조회 요청은 1~12필지로 나눕니다.")
    for p in pnus: parcel_parameters(p)
    def one(p):
        try: return p,{"records":records(reader(p,key))}
        except (RuntimeError,ValueError,TypeError,AttributeError): return p,{"error":True}
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(one,dict.fromkeys(pnus)))
