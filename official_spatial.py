"""Server-side, bounded VWorld WFS building lookup. Never log keys or URLs."""
import json
import math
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
    try:
        with build_opener(NoRedirect()).open(Request(endpoint+"?"+urlencode(params),
             headers={"Accept":"application/json"}), timeout=timeout) as response:
            data = json.loads(response.read(12_000_001))
    except Exception:
        raise RuntimeError("공식 공간정보 서버에 연결하지 못했습니다. 공간정보 키와 등록 도메인을 확인하세요.") from None
    if not isinstance(data, dict) or not isinstance(data.get("features"), list):
        raise RuntimeError("공식 공간정보 조회가 거절되었습니다. 공간정보 키와 등록 도메인을 확인하세요.")
    return data["features"]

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
