# 쿠팡 파트너스 오픈 API로 「카테고리별 베스트 TOP50」과 「골드박스」를 받아 data/coupang_lists.json 에 저장합니다.
# GitHub Actions(coupang_lists.yml)에서 하루 2번 돌아요. 한 번 돌 때 API 호출은 카테고리 수 + 1(골드박스)번뿐이에요.
#   COUPANG_ACCESS_KEY, COUPANG_SECRET_KEY : 쿠팡 파트너스 API 키
#   GREENY_ADMIN_KEY                        : 있으면 받은 가격을 /api/price 에도 기록 (가격 그래프용)
# 한 카테고리를 못 받아도 예전 목록은 지우지 않고 그대로 둡니다.
import hashlib, hmac, json, os, sys, time, urllib.error, urllib.parse, urllib.request

AK = os.environ.get("COUPANG_ACCESS_KEY", "").strip()
SK = os.environ.get("COUPANG_SECRET_KEY", "").strip()
ADMIN = os.environ.get("GREENY_ADMIN_KEY", "").strip()
SITE = os.environ.get("GREENY_SITE", "https://greeny.yenvan201478.workers.dev")
API = "https://api-gateway.coupang.com"
BASE = "/v2/providers/affiliate_open_api/apis/openapi/v1/products"
OUT = "data/coupang_lists.json"
TOPN = 50
GAP = 3.0  # 호출 사이 쉬는 초
PAUSE_UNTIL = "2026-12-19T08:00:00Z"  # 12/18 시간당 한도 초과로 막힘 → 풀린 뒤부터 다시


class Blocked(Exception):
    pass
# 쿠팡 파트너스 카테고리 번호 (Greeny와 잘 맞는 생활 분야만)
CATS = [
    ("1014", "생활용품"), ("1013", "주방용품"), ("1010", "뷰티"), ("1011", "출산/유아동"),
    ("1012", "식품"), ("1024", "헬스/건강식품"), ("1029", "반려동물용품"), ("1015", "홈인테리어"),
    ("1016", "가전디지털"),
]


def sign(method, path, query):
    dt = time.strftime("%y%m%dT%H%M%SZ", time.gmtime())
    sig = hmac.new(SK.encode(), (dt + method + path + query).encode(), hashlib.sha256).hexdigest()
    return f"CEA algorithm=HmacSHA256, access-key={AK}, signed-date={dt}, signature={sig}"


def get(path, params):
    q = urllib.parse.urlencode(params)
    req = urllib.request.Request(API + path + ("?" + q if q else ""), headers={
        "Authorization": sign("GET", path, q), "Content-Type": "application/json;charset=UTF-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise Blocked(f"HTTP {e.code}")
        raise
    if str(body.get("rCode")) in ("403", "429"):
        raise Blocked(f"응답 코드 {body.get('rCode')}: {body.get('rMessage')}")
    if str(body.get("rCode")) != "0":
        raise RuntimeError(f"응답 코드 {body.get('rCode')}: {body.get('rMessage')}")
    data = body.get("data")
    if isinstance(data, dict):
        data = data.get("productData") or data.get("products") or []
    return data or []


def slim(p, rank):
    price = p.get("productPrice")
    if not (p.get("productId") and p.get("productName") and p.get("productUrl") and p.get("productImage")):
        return None
    if not isinstance(price, (int, float)) or price <= 0:
        return None
    o = {"r": rank, "pid": str(p["productId"]), "n": p["productName"].strip(), "p": int(price),
         "img": p["productImage"], "u": p["productUrl"]}
    if p.get("isRocket"): o["rk"] = 1
    if p.get("isFreeShipping"): o["fs"] = 1
    for k in ("discountRate", "productDiscountRate"):
        v = p.get(k)
        if isinstance(v, (int, float)) and 0 < v < 100:
            o["dc"] = int(v)
    for k in ("originalPrice", "basePrice", "productOriginalPrice"):
        v = p.get(k)
        if isinstance(v, (int, float)) and v > price:
            o["op"] = int(v)
    if p.get("categoryName"): o["cn"] = p["categoryName"]
    return o


def post_prices(rows):
    req = urllib.request.Request(SITE + "/api/price", data=json.dumps(rows).encode(), method="POST", headers={
        "content-type": "application/json", "x-admin-key": ADMIN, "user-agent": "greeny-price-bot"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def main():
    if not (AK and SK):
        print("쿠팡 키가 없어서 건너뜀"); return 0
    if time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) < PAUSE_UNTIL:
        print("쿠팡 API 사용 제한이 풀릴 때까지 쉬어요:", PAUSE_UNTIL); return 0
    try:
        old = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        old = {}
    now = time.strftime("%Y-%m-%d %H:%M", time.gmtime(time.time() + 9 * 3600))
    out = {"updated": now, "cats": [n for _, n in CATS], "top": old.get("top", {}), "topd": old.get("topd", {}),
           "gold": old.get("gold", []), "goldd": old.get("goldd", "")}
    ok = 0; blocked = False
    for cid, name in CATS:
        try:
            try:
                res = get(f"{BASE}/bestcategories/{cid}", {"limit": TOPN, "imageSize": "512x512"})
            except Blocked:
                raise
            except Exception as e:
                print(f"{name}: limit {TOPN} 실패({e}) → 20개로 다시")
                time.sleep(GAP)
                res = get(f"{BASE}/bestcategories/{cid}", {"limit": 20, "imageSize": "512x512"})
            L = [x for x in (slim(p, i + 1) for i, p in enumerate(res)) if x]
            if L:
                out["top"][name] = L[:TOPN]; out["topd"][name] = now; ok += 1
            print(f"{name}: {len(L)}개")
        except Blocked as e:
            print(f"{name}: 사용 한도에 걸려 이번 실행은 멈춰요 - {e}"); blocked = True; break
        except Exception as e:
            print(f"{name}: 실패 - {e}")
        time.sleep(GAP)
    try:
        if blocked: raise Blocked("앞에서 한도에 걸림")
        res = get(f"{BASE}/goldbox", {"imageSize": "512x512"})
        G = [x for x in (slim(p, i + 1) for i, p in enumerate(res)) if x]
        if G:
            out["gold"] = G; out["goldd"] = now
        print(f"골드박스: {len(G)}개")
    except Exception as e:
        print(f"골드박스: 실패 - {e}")
    out["top"] = {k: v for k, v in out["top"].items() if k in out["cats"]}
    if not ok and out["goldd"] != now:
        print("새로 받은 게 없어서 파일은 그대로 둬요"); return 0
    open(OUT, "w", encoding="utf-8").write(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
    if ADMIN and ok:
        seen, rows = set(), []
        for L in list(out["top"].values()) + [out["gold"]]:
            for x in L:
                if x["pid"] not in seen:
                    seen.add(x["pid"]); rows.append({"id": "cp" + x["pid"], "price": x["p"]})
        try:
            for i in range(0, len(rows), 100):  # 서버가 한 번에 100개까지 받아요
                post_prices(rows[i:i + 100])
            print("가격 기록:", len(rows), "개")
        except Exception as e:
            print("가격 기록 실패:", e)
    print(f"카테고리 {ok}/{len(CATS)}개 갱신")
    return 0


if __name__ == "__main__":
    sys.exit(main())
