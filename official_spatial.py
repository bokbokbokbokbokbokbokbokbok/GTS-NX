"""Server-side, bounded VWorld WFS building lookup. Never log keys or URLs."""
import json
import math
import re
import socket
import ssl
from http.client import RemoteDisconnected
from urllib.error import HTTPError, URLError
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

BUILDING_ENDPOINT = "https://api.vworld.kr/ned/wfs/getBldgisSpceWFS"
WFS_ENDPOINT = "https://api.vworld.kr/req/wfs"
LAYERS = {"road":"lt_c_upisuq151","green":"lt_c_upisuq153"}

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def validate_box(box):
    if not isinstance(box, list) or len(box) != 4 or any(type(x) not in (int, float) or not math.isfinite(x) for x in box):
        raise ValueError("조회 범위의 좌표가 올바르지 않습니다.")
    w, s, e, n = box
    if not (124 <= w < e <= 132 and 32 <= s < n <= 40 and e-w <= .16 and n-s <= .16):
        raise ValueError("국내 좌표계와 조회 범위를 확인하세요. 넓은 구간은 나눠서 조회하세요.")
    return tuple(box)

_REASONS = {
    "INVALID_KEY": "브이월드에서 이 키를 등록되지 않은 인증키로 응답했습니다. 인증키 관리에서 상태·만료일과 복사한 키를 확인하세요.",
    "UNREGISTERED_KEY": "브이월드에서 이 키를 등록되지 않은 인증키로 응답했습니다. 인증키 관리에서 상태·만료일과 복사한 키를 확인하세요.",
    "EXPIRED_KEY": "브이월드 인증키가 만료되었습니다. 인증키 관리에서 유효기간을 확인하세요.",
    "INVALID_DOMAIN": "브이월드가 서비스 도메인을 거절했습니다. 인증키 관리에 등록된 도메인과 앱 입력값을 비교하세요.",
    "UNREGISTERED_DOMAIN": "브이월드가 서비스 도메인을 거절했습니다. 인증키 관리에 등록된 도메인과 앱 입력값을 비교하세요.",
    "ACCESS_DENIED": "브이월드가 이 API에 대한 접근을 거절했습니다. 인증키의 사용 권한을 확인하세요.",
    "LIMIT_EXCEEDED": "브이월드 호출 한도를 초과했습니다. 잠시 후 다시 시도하세요.",
    "INVALID_PARAMETER": "브이월드가 앱의 조회 형식을 거절했습니다. 인증키를 다시 발급받기 전에 앱의 요청 형식을 확인해야 합니다.",
    "NOT_FOUND": "브이월드에 요청한 데이터가 없거나 조회 경로를 확인해야 합니다.",
}

def parse_features(raw, status=200):
    if len(raw) > 12_000_000:
        raise RuntimeError("브이월드 응답이 너무 큽니다. 조사 범위를 줄여주세요.")
    code = None
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        data = None
        # Legacy WFS sends OGC XML errors even when GeoJSON was requested.
        match = re.search(rb"""<(?:[A-Za-z_][\w.-]*:)?(?:ServiceException|Exception)\b[^<>]{0,500}\s(?:code|exceptionCode)\s*=\s*["']([A-Za-z_]{1,60})["']""", raw[:4096])
        if match:
            code = match[1].decode("ascii").upper()
    if isinstance(data, dict):
        if 200 <= status < 300 and isinstance(data.get("features"), list):
            return data["features"]
        response = data.get("response", data)
        if isinstance(response, dict) and isinstance(response.get("error"), dict):
            code = response["error"].get("code")
    if isinstance(code, str) and code in _REASONS:
        raise RuntimeError(_REASONS[code])
    if status in (401, 403):
        raise RuntimeError(f"브이월드가 요청을 거절했습니다 (HTTP {status}). 키 상태와 등록된 도메인을 확인하세요.")
    if status == 429 or status >= 500:
        raise RuntimeError(f"브이월드 서버가 일시적으로 응답하지 않습니다 (HTTP {status}).")
    if status != 200:
        raise RuntimeError(f"브이월드에서 예상과 다른 HTTP 응답을 받았습니다 ({status}).")
    raise RuntimeError("브이월드가 지도 데이터 대신 다른 응답을 보냈습니다. 이 메시지만으로는 키 오류인지 알 수 없습니다.")

def request_features(box, key, domain, timeout, kind="building"):
    w, s, e, n = box
    params = dict(typename="dt_d010", bbox=f"{s},{w},{n},{e},EPSG:4326",
                  srsName="EPSG:4326", output="application/json", maxFeatures=1000,
                  resultType="results", key=key)
    endpoint=BUILDING_ENDPOINT
    if kind != "building":
        endpoint=WFS_ENDPOINT
        params.update(service="WFS",request="GetFeature",version="1.1.0",typename=LAYERS[kind])
    if domain:
        params["domain"] = domain
    status = 200
    try:
        with build_opener(NoRedirect()).open(Request(endpoint+"?"+urlencode(params),
             headers={"Accept":"application/json, application/xml;q=0.5"}), timeout=timeout) as response:
            status = response.status
            raw = response.read(12_000_001)
    except HTTPError as error:
        status = error.code
        try:
            with error:
                raw = error.read(4096)
        except (TimeoutError, OSError):
            raw = b""
    except (TimeoutError, URLError, OSError) as error:
        if isinstance(error, TimeoutError) or isinstance(getattr(error, "reason", None), TimeoutError):
            raise RuntimeError("브이월드 서버 응답 시간이 초과되었습니다. 잠시 뒤 다시 시도하세요.") from None
        reason = getattr(error, "reason", error)
        if isinstance(reason, ssl.SSLCertVerificationError):
            message = "Streamlit에서 브이월드의 HTTPS 인증서를 검증하지 못했습니다. 키 오류가 아닙니다."
        elif isinstance(reason, ssl.SSLError):
            message = "Streamlit과 브이월드 간 HTTPS 연결을 시작하지 못했습니다."
        elif isinstance(reason, socket.gaierror):
            message = "Streamlit에서 브이월드 주소를 찾지 못했습니다(DNS). 키 오류가 아닙니다."
        elif isinstance(reason, (ConnectionResetError, RemoteDisconnected)):
            message = "브이월드 연결이 응답 없이 끊어졌습니다. 키를 확인하지 못했습니다."
        elif isinstance(reason, ConnectionRefusedError):
            message = "브이월드 서버에 네트워크 연결이 거부되었습니다. 키 검사 전 단계입니다."
        else:
            message = "Streamlit 서버에서 브이월드에 접속하지 못했습니다. 인증키 오류로 확인된 것은 아닙니다."
        raise RuntimeError(message) from None
    return parse_features(raw,status)

def normalize_geometry(geom):
    if not isinstance(geom, dict) or geom.get("type") not in ("Polygon","MultiPolygon"):
        return None
    kind = geom["type"]
    coords = geom.get("coordinates")
    polygons = [coords] if kind == "Polygon" else coords
    try:
        if not polygons: return None
        normalized = []
        for polygon in polygons:
            if not polygon: return None
            rings = []
            for ring in polygon:
                points = []
                for v in ring:
                    x, y = v[:2]
                    if 32 <= x <= 40 and 124 <= y <= 132:
                        x, y = y, x
                    if not (124 <= x <= 132 and 32 <= y <= 40): return None
                    points.append([x,y])
                if len(points) < 4 or points[0] != points[-1]: return None
                rings.append(points)
            normalized.append(rings)
        return {"type":kind,"coordinates":normalized[0] if kind=="Polygon" else normalized}
    except (TypeError, ValueError, KeyError):
        return None

def fetch_layer(box, key, domain=None, reader=request_features, kind="building"):
    deadline = monotonic()+32
    pending, seen, attempts = [validate_box(box)], {}, 0
    while pending:
        attempts += 1
        remaining = deadline - monotonic()
        if attempts > 19 or remaining <= 0:
            raise RuntimeError("조회량이 많습니다. 조사 범위를 줄이고 다시 시도하세요.")
        w,s,e,n = b = pending.pop()
        raw = reader(b,key,domain,min(7,remaining),kind)
        if len(raw) >= 1000:
            if (e-w)*.8 > n-s:
                x=(w+e)/2; pending.extend(((w,s,x,n),(x,s,e,n)))
            else:
                y=(s+n)/2; pending.extend(((w,s,e,y),(w,y,e,n)))
            continue
        for f in raw:
            if not isinstance(f,dict): continue
            g = normalize_geometry(f.get("geometry"))
            if not g: continue
            values = f.get("properties")
            p = {str(k).lower():v for k,v in values.items()} if isinstance(values,dict) else {}
            def field(*names):
                for k in names:
                    v=p.get(k)
                    if isinstance(v,(str,int,float)) and str(v).strip(): return str(v)[:128]
                return ""
            attrs=dict(name=field("bld_nm","buld_nm","bldg_nm"), GRND_FLR=field("grnd_flr","grndflr"),
                       jibunAddress=" ".join(filter(None,(field("a4"),field("a5")))),
                       pnu=field("bldg_pnu","pnu","a2"), buildingId=field("a19"),
                       registryId=field("bldrgst_pk","mgm_bldrgst_pk"),
                       floors=field("grnd_flr","grndflr","grnd_flr_cnt"),
                       roadAddress=field("rn_addr","road_addr"),
                       facility=field("dgm_nm","dgm_nm_1","fclty_nm","fac_nm","a3","a4","a5"))
            ident=str(f.get("id") or json.dumps(g,separators=(",",":")))
            seen[ident]={"type":"Feature","geometry":g,"properties":attrs}
        if len(seen)>4000:
            raise RuntimeError("건물 도형이 너무 많습니다. 조사 범위를 줄여 다시 시도하세요.")
    return {"type":"FeatureCollection","features":list(seen.values())}

def fetch_map(box,key,domain=None,reader=request_features):
    from concurrent.futures import ThreadPoolExecutor
    validate_box(box)
    def one(kind):
        try:
            return kind,fetch_layer(box,key,domain,reader,kind)
        except (ValueError,RuntimeError) as exc:
            return kind,{"error":str(exc)}
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(one,("building","road","green")))
