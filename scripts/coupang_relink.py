# 한 번만 돌리는 정리 작업: 가격이 안 잡히는 쿠팡 상품을 쿠팡 파트너스 API가 주는 상품 링크로 다시 연결합니다.
# - 검색 결과에 이름·용량·수량까지 똑같은 상품이 있으면: 링크는 그대로 두고 쿠팡 상품번호(cpid)만 적어 둬요.
# - 옵션 표기 없이 같은 상품(이름이 같은 대표 상품)만 있으면: 그 상품의 API 링크·이름·사진·가격으로 바꿔요.
#   예전 링크와 이름은 oldurl / oldname 에 남겨 두고, 예전 옵션 가격 기록은 지워서 다른 옵션 가격이 섞이지 않게 해요.
# - 못 찾은 상품은 그대로 둬요.
import json, os, re, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
import coupang_prices as cp

TODAY = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 9 * 3600))


def base(name):
    first = re.sub(r"\[[^\]]*\]", " ", name or "").split(",")[0]
    return cp.key(first).split("|")[0]


def main():
    if not (cp.AK and cp.SK):
        print("쿠팡 키가 없어서 건너뜀"); return 0
    P = "data/products.json"
    d = json.load(open(P, encoding="utf-8"))
    items = [it for it in d["items"] if str(it.get("url", "")).startswith("https://link.coupang.com/a/") and not it.get("cpid")]
    try:
        old = json.load(urllib.request.urlopen(cp.SITE + "/api/prices", timeout=30))
    except Exception:
        old = {}
    exact = relink = miss = calls = 0
    clear, new = [], []
    used = {str(x.get("cpid")) for x in d["items"] if x.get("cpid")}  # 같은 쿠팡 상품에 두 번 연결하지 않기
    for it in items:
        kw = re.sub(r"\[[^\]]*\]", "", it["name"]).split(",")[0].strip()[:50]
        try:
            res = cp.search(kw)
        except Exception as e:
            print(f"검색 중단 ({it['id']}): {e}"); break
        calls += 1
        k, b = cp.key(it["name"]), base(it["name"])
        hit = next((p for p in res if cp.key(p.get("productName")) == k), None)
        if hit:
            it["cpid"] = str(hit.get("productId")); exact += 1
        else:
            cand = next((p for p in res if str(p.get("productId")) not in used and base(p.get("productName")) == b and p.get("productUrl") and p.get("productImage")
                         and isinstance(p.get("productPrice"), (int, float)) and p["productPrice"] > 0), None)
            if cand:
                used.add(str(cand.get("productId")))
                it["oldurl"], it["oldname"], it["oldphoto"] = it["url"], it["name"], it.get("photo", "")
                cp.archive(it, old.get(it["id"]), TODAY)
                it["url"], it["name"], it["photo"] = cand["productUrl"], cand["productName"].strip(), cand["productImage"]
                it["cpid"] = str(cand.get("productId"))
                it["hist"] = [[TODAY, int(cand["productPrice"])]]
                it["real"] = 1; it.pop("noprice", None); it.pop("wow", None); it["relinked"] = TODAY
                for dt, _ in old.get(it["id"], []):
                    clear.append({"id": it["id"], "date": dt, "price": 0})
                new.append({"id": it["id"], "price": int(cand["productPrice"])})
                relink += 1
                print(f"다시 연결: {it['oldname']}  →  {it['name']}  ({int(cand['productPrice']):,}원)")
            else:
                miss += 1
        time.sleep(cp.GAP)
    open(P, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False, indent=1) + "\n")
    if cp.ADMIN and (clear or new):
        rows = clear + new
        for i in range(0, len(rows), 100):
            cp.post_prices(rows[i:i + 100])
        cp.log_rows(new, "쿠팡API·다시연결")
        cp.backup()
    print(f"검색 {calls}회 · 이름까지 같은 상품 {exact}개 · 대표 상품으로 다시 연결 {relink}개 · 못 찾음 {miss}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
