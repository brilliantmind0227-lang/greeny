# 쿠팡 파트너스 오픈 API로 Greeny 상품 가격을 받아 와서 /api/price 에 기록합니다.
# GitHub Actions(prices.yml)에서만 돌아갑니다. 키는 GitHub Secrets 에서 환경변수로 받습니다.
#   COUPANG_ACCESS_KEY, COUPANG_SECRET_KEY : 쿠팡 파트너스 API 키
#   GREENY_ADMIN_KEY                        : Greeny 관리자 비밀번호 (가격 기록용)
# 상품 이름과 용량·수량이 검색 결과와 같을 때만 가격을 기록합니다 (쉼표 순서·띄어쓰기·[태그]·「1개」 표기 차이는 무시).
# 비슷한 상품의 가격을 잘못 붙이지 않기 위해서예요. 못 찾은 상품은 그냥 건너뜁니다.
import hashlib, hmac, json, os, re, sys, time, urllib.parse, urllib.request

AK = os.environ.get("COUPANG_ACCESS_KEY", "").strip()
SK = os.environ.get("COUPANG_SECRET_KEY", "").strip()
ADMIN = os.environ.get("GREENY_ADMIN_KEY", "").strip()
SITE = os.environ.get("GREENY_SITE", "https://greeny.yenvan201478.workers.dev")
MAX_CALLS = int(os.environ.get("MAX_CALLS", "15"))  # 한 번 실행할 때 최대 검색 횟수 (쿠팡 검색 API는 시간당 한도가 있어요 — 매시간 조금씩)
PAUSE_UNTIL = "2026-12-19T08:00:00Z"  # 12/18 시간당 한도 초과로 막힘 → 풀린 뒤(12/19 오후 5시)부터 다시 시작
GAP = float(os.environ.get("CALL_GAP", "0.8"))
DEBUG = int(os.environ.get("DEBUG_N", "0") or 0)  # 못 찾은 상품 몇 개를 로그에 보여 줄지 (점검용)        # 검색 사이 쉬는 초 (쿠팡 기본 한도 분당 100회 → 약 75회로 여유 있게)
API = "https://api-gateway.coupang.com"
PATH = "/v2/providers/affiliate_open_api/apis/openapi/v1/products/search"


def norm(s):
    s = re.sub(r"\[[^\]]*\]", "", s or "")
    return re.sub(r"[\s,·()/×]", "", s).lower()


SPEC = re.compile(r"(\d+(?:\.\d+)?)\s*(ml|l|kg|g|개입|개|매|롤|팩|p|정|세트|입|m|cm|박스|병|봉|단계|회분|회)(?![a-z가-힣])")


def key(s):
    """상품 이름을 「이름 + 용량·수량」으로 바꿔요. 쉼표 순서가 달라도, 1개 표기가 없어도 같은 상품이면 같은 키가 돼요."""
    s = re.sub(r"\[[^\]]*\]", " ", s or "").lower().replace("ℓ", "l")
    s = re.sub(r"(\d)\s*[x×*]\s*(\d)", r"\1 \2", s)
    specs = []
    def take(m):
        n = float(m.group(1)); u = m.group(2)
        if u == "l": n, u = n * 1000, "ml"
        if u == "kg": n, u = n * 1000, "g"
        if u in ("개입", "입"): u = "개입"
        if not (u == "개" and n == 1):
            specs.append(f"{n:g}{u}")
        return " "
    base = SPEC.sub(take, s)
    base = re.sub(r"[\s,·()/+&\-_.'\"!~]", "", base)
    return base + "|" + ",".join(sorted(specs))


def sign(method, path, query):
    dt = time.strftime("%y%m%dT%H%M%SZ", time.gmtime())
    sig = hmac.new(SK.encode(), (dt + method + path + query).encode(), hashlib.sha256).hexdigest()
    return f"CEA algorithm=HmacSHA256, access-key={AK}, signed-date={dt}, signature={sig}"


def search(keyword):
    q = urllib.parse.urlencode({"keyword": keyword, "limit": 10})
    req = urllib.request.Request(API + PATH + "?" + q, headers={
        "Authorization": sign("GET", PATH, q), "Content-Type": "application/json;charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = json.load(r)
    if str(body.get("rCode")) != "0":
        raise RuntimeError(f"쿠팡 API 응답 코드 {body.get('rCode')}: {body.get('rMessage')}")
    return (body.get("data") or {}).get("productData") or []


def post_prices(rows):
    req = urllib.request.Request(SITE + "/api/price", data=json.dumps(rows).encode(), method="POST", headers={
        "content-type": "application/json", "x-admin-key": ADMIN, "user-agent": "greeny-price-bot"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def main():
    if time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) < PAUSE_UNTIL:
        print("쿠팡 검색 API 사용 제한이 풀릴 때까지 쉬어요:", PAUSE_UNTIL); return 0
    if not (AK and SK):
        print("COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY 가 없어서 건너뜀"); return 0
    if not ADMIN:
        print("GREENY_ADMIN_KEY 가 없어서 가격을 기록할 수 없음 - 건너뜀"); return 0
    d = json.load(open("data/products.json", encoding="utf-8"))
    items = sorted((it for it in d["items"] if re.match(r"https://link\.coupang\.com/(a|re)/", str(it.get("url", "")))),
                   key=lambda it: it["id"])
    if not items:
        return 0
    by_name = {}
    for it in items:
        by_name.setdefault(key(it["name"]), []).append(it["id"])
    # 실행할 때마다 다음 상품 묶음으로 넘어가요 (시간 기준이라 따로 저장할 상태가 없어요)
    start = (int(time.time() // 3600) * MAX_CALLS) % len(items)
    batch = (items[start:] + items[:start])[:MAX_CALLS]
    found, calls = {}, 0
    for it in batch:
        kw = re.sub(r"\[[^\]]*\]", "", it["name"]).split(",")[0].strip()[:50]  # 옵션(쉼표 뒤)은 빼고 검색
        try:
            res = search(kw)
        except Exception as e:  # 호출 제한·키 오류 등: 이번 실행은 여기서 멈춤 (더 부르지 않기)
            print(f"검색 중단 ({it['id']}): {e}"); break
        calls += 1
        hit = False
        for p in res:
            if key(p.get("productName")) == key(it["name"]): hit = True
            price = p.get("productPrice")
            for gid in by_name.get(key(p.get("productName")), []):
                if isinstance(price, (int, float)) and price > 0 and gid not in found:
                    found[gid] = int(price)
        if DEBUG and not hit and calls <= DEBUG:
            print("못 찾음:", it["name"], " ⇢ ", " | ".join((p.get("productName") or "") for p in res[:3]))
        time.sleep(GAP)
    print(f"검색 {calls}회, 이름이 정확히 맞은 상품 {len(found)}개")
    if found:
        out = post_prices([{"id": k, "price": v} for k, v in found.items()])
        print("기록:", len(out.get("saved", {})), "개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
