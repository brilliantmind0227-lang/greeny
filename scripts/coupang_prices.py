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
MAX_CALLS = int(os.environ.get("MAX_CALLS", "12"))  # 한 번 실행할 때 최대 검색 횟수 (쿠팡 검색 API는 시간당 한도가 있어요 — 매시간 조금씩)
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
    q = urllib.parse.urlencode({"keyword": keyword, "limit": 10, "imageSize": "512x512"})  # 큰 상품 사진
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


def base(name):
    first = re.sub(r"\[[^\]]*\]", " ", name or "").split(",")[0]
    return key(first).split("|")[0]


def archive(it, api_hist, today):
    """다시 연결할 때 예전 가격 기록을 지우지 않고 oldhist 에 보관해요 (다른 옵션이라 그래프에는 안 섞어요)."""
    h = {}
    for dt, v in list(it.get("hist") or []) + list(api_hist or []):
        if v and v > 0: h[dt] = int(v)
    if h:
        it.setdefault("oldhist", []).append({"name": it.get("oldname") or it.get("name"), "url": it.get("oldurl") or it.get("url"),
                                             "until": today, "hist": sorted([k, v] for k, v in h.items())})


LOG = "data/price_log.csv"


def log_rows(rows, src):
    """가격 기록을 지우지 않는 로그 파일에 한 줄씩 덧붙여요: 날짜시각,상품id,가격,출처"""
    if not rows: return
    new = not os.path.exists(LOG)
    stamp = time.strftime("%Y-%m-%d %H:%M", time.gmtime(time.time() + 9 * 3600))
    with open(LOG, "a", encoding="utf-8") as f:
        if new: f.write("시각,상품id,가격,출처\n")
        for r in rows: f.write(f"{r.get('date') or stamp},{r['id']},{r['price']},{src}\n")


def backup():
    """서버(/api/prices)에 쌓인 가격 기록 전체를 저장소에도 백업해요."""
    try:
        api = json.load(urllib.request.urlopen(urllib.request.Request(SITE + "/api/prices", headers={"user-agent": "greeny-price-bot"}), timeout=30))
        if isinstance(api, dict) and api:
            open("data/price_backup.json", "w", encoding="utf-8").write(json.dumps(api, ensure_ascii=False, sort_keys=True) + "\n")
    except Exception as e:
        print("가격 기록 백업 실패:", e)


MISS_LIMIT = 2  # 이만큼 연속으로 못 찾으면 사이트에서 숨겨요 (hold=1, 지우지 않고 보관)


def main():
    if time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) < PAUSE_UNTIL:
        print("쿠팡 검색 API 사용 제한이 풀릴 때까지 쉬어요:", PAUSE_UNTIL); return 0
    if not (AK and SK):
        print("COUPANG_ACCESS_KEY / COUPANG_SECRET_KEY 가 없어서 건너뜀"); return 0
    if not ADMIN:
        print("GREENY_ADMIN_KEY 가 없어서 가격을 기록할 수 없음 - 건너뜀"); return 0
    P = "data/products.json"
    d = json.load(open(P, encoding="utf-8"))
    items = [it for it in d["items"] if not it.get("hold") and re.match(r"https://link\.coupang\.com/(a|re)/", str(it.get("url", "")))]
    if not items:
        return 0
    try:
        api = json.load(urllib.request.urlopen(urllib.request.Request(SITE + "/api/prices", headers={"user-agent": "greeny-price-bot"}), timeout=30))
    except Exception as e:
        print("가격 기록을 못 읽어서 이번엔 검색만 해요:", e); api = None
    today = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 9 * 3600))
    # 서버에 쌓인 자동 기록을 상품 목록의 가격 기록에도 합쳐 둬요 (날짜별, 같은 날은 서버 기록)
    # 잘못 연결됐다 되돌린 상품: 서버에 남은 틀린 가격을 지워요 (한 번만)
    clear = []
    for x in d["items"]:
        for dt in x.pop("apiclear", []) or []:
            clear.append({"id": x["id"], "date": dt, "price": 0})
            if api and x["id"] in api: api[x["id"]] = [r for r in api[x["id"]] if r[0] != dt]
    for x in (d["items"] if api else []):
        sh = [r for r in api.get(x["id"], []) if r[1] > 0]
        if not sh: continue
        m = {r[0]: r[1] for r in (x.get("hist") or [])} if x.get("real") else {}
        m.update({r[0]: int(r[1]) for r in sh})
        x["hist"] = sorted([k, v] for k, v in m.items())[-400:]; x["real"] = 1; x.pop("noprice", None)
    stamp = time.strftime("%Y-%m-%d %H:%M", time.gmtime(time.time() + 9 * 3600))
    # 처음 한 번: 12/18 전체 확인 때 가격을 못 찾은 상품은 「1번 못 찾음」으로 시작
    for it in (items if api is not None else []):
        if "cpmiss" not in it and not it.get("cpid") and not any(dt >= "2026-12-18" and v > 0 for dt, v in api.get(it["id"], [])):
            it["cpmiss"] = 1
    by_name = {}
    for it in items:
        by_name.setdefault(key(it["name"]), []).append(it)
    used = {str(x.get("cpid")) for x in d["items"] if x.get("cpid")}
    # 오래 확인 안 한 상품부터
    # 우선순위: ① 그린픽·친환경 상품, 최근 7일 관심·구매 클릭이 있었던 상품 중 오늘 아직 확인 안 한 것 (많이 찾은 순)
    #           ② 나머지는 오래 확인 안 한 것부터. 하루 검색 한도(약 288번) 안에서 ①은 매일 확인돼요.
    try:
        pop = json.load(urllib.request.urlopen(urllib.request.Request(SITE + "/api/pop?days=7", headers={"user-agent": "greeny-price-bot"}), timeout=20)).get("items") or {}
    except Exception:
        pop = {}
    def score(it):
        r = pop.get(it["id"]) or {}
        return r.get("fav", 0) * 5 + r.get("go", 0) * 3 + r.get("view", 0)
    def important(it):
        return bool(it.get("pick") or (it.get("eco") or "").strip() or score(it) > 0)
    def order(it):
        checked_today = (it.get("cpchk") or "")[:10] == today
        if important(it) and not checked_today:
            return (0, -score(it), it.get("cpchk", ""), it["id"])
        return (1, it.get("cpchk", ""), 0, it["id"])
    batch = sorted(items, key=order)[:MAX_CALLS]
    found, calls, relinked, hidden, photos = {}, 0, [], [], []
    stop = False
    for it in batch:
        if stop or calls >= MAX_CALLS: break
        nm = re.sub(r"\[[^\]]*\]", "", it["name"])
        kws = [nm.split(",")[0].strip()[:50]]  # ① 옵션(쉼표 뒤)은 빼고 검색
        full = re.sub(r"\s+", " ", nm.replace(",", " ")).strip()[:60]
        if "," in nm and full != kws[0]: kws.append(full)  # ② 못 찾으면 용량·개수까지 넣어 한 번 더 (특정 옵션 상품용)
        for kw in kws:
            if calls >= MAX_CALLS: break
            try:
                res = search(kw)
            except Exception as e:  # 호출 제한·키 오류 등: 이번 실행은 여기서 멈춤 (더 부르지 않기)
                print(f"검색 중단 ({it['id']}): {e}"); stop = True; res = []; break
            calls += 1
            it["cpchk"] = stamp
            time.sleep(GAP)
            for p in res:  # 이름·용량·수량까지 같은 상품은 모두 가격 기록 (이번 검색 대상이 아니어도)
                price = p.get("productPrice")
                if isinstance(price, (int, float)) and price > 0:
                    for x in by_name.get(key(p.get("productName")), []):
                        if x["id"] not in found:
                            found[x["id"]] = int(price); x.pop("cpmiss", None)
                            img = p.get("productImage") or ""
                            if img.startswith("http") and x.get("photo") != img:  # 배너(240px) 대신 쿠팡 상품 사진(512px)
                                x.setdefault("oldphoto", x.get("photo", "")); x["photo"] = img; photos.append(x["id"])
            if it["id"] in found: break
        if stop: break
        if it["id"] in found:
            continue
        # 다시 연결은 꺼 뒀어요 (2026-12-26): 옵션(용량·개수)이 다른 대표 상품에 붙어 가격이 틀려지는 문제가 있었어요
        cand = None and next((p for p in res if str(p.get("productId")) not in used and "," not in (p.get("productName") or "")
                     and base(p.get("productName")) == base(it["name"]) and p.get("productUrl") and p.get("productImage")
                     and isinstance(p.get("productPrice"), (int, float)) and p["productPrice"] > 0), None)
        if cand:
            used.add(str(cand.get("productId")))
            it["oldurl"], it["oldname"], it["oldphoto"] = it["url"], it["name"], it.get("photo", "")
            archive(it, (api or {}).get(it["id"]), today)
            it["url"], it["name"], it["photo"] = cand["productUrl"], cand["productName"].strip(), cand["productImage"]
            it["cpid"] = str(cand.get("productId")); it["hist"] = [[today, int(cand["productPrice"])]]
            it["real"] = 1; it["relinked"] = today
            for k in ("noprice", "wow", "cpmiss"): it.pop(k, None)
            for dt, _ in (api or {}).get(it["id"], []):
                clear.append({"id": it["id"], "date": dt, "price": 0})
            found[it["id"]] = int(cand["productPrice"])
            relinked.append(f"{it['oldname']} → {it['name']}")
            continue
        it["cpmiss"] = it.get("cpmiss", 0) + 1
        if False and it["cpmiss"] >= MISS_LIMIT:  # 검색에 안 나온다고 숨기지 않아요 (링크는 그대로 살아 있어요)
            it["hold"] = 1; it["holdwhy"] = f"쿠팡 검색 {it['cpmiss']}번 못 찾음 ({today})"
            hidden.append(it["name"])
        if DEBUG and calls <= DEBUG:
            print("못 찾음:", it["name"], " ⇢ ", " | ".join((p.get("productName") or "") for p in res[:3]))
    if clear:
        post_prices(clear)
    if found:
        rows = [{"id": k, "price": v} for k, v in found.items()]
        for i in range(0, len(rows), 100):
            post_prices(rows[i:i + 100])
        log_rows(rows, "쿠팡API")
        # 상품 목록(products.json)의 가격 기록에도 덧붙여요 → 서버에 못 닿는 미리보기 화면에서도 그래프가 보여요
        byid = {x["id"]: x for x in d["items"]}
        for k, v in found.items():
            x = byid.get(k)
            if not x: continue
            h = [r for r in (x.get("hist") or []) if r[0] != today] if x.get("real") else []
            h.append([today, int(v)]); h.sort()
            x["hist"] = h[-400:]; x["real"] = 1; x.pop("noprice", None)
        open(P, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False, indent=1) + "\n")
    backup()
    open(P, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False, indent=1) + "\n")
    for r in relinked: print("다시 연결:", r)
    for h in hidden: print("숨김:", h)
    print(f"검색 {calls}회 · 가격 기록 {len(found)}개 · 사진 교체 {len(photos)}개 · 다시 연결 {len(relinked)}개 · 숨김 {len(hidden)}개")
    open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a").write(f"changed_site={1 if (relinked or hidden or photos) else 0}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
