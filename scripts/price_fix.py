# data/price_fix.json 에 적은 가격 기록 수정(가격 0 = 그 날짜 기록 지우기)을 /api/price 로 보내고 파일을 비워요.
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import coupang_prices as cp
rows = json.load(open("data/price_fix.json"))
if rows and cp.ADMIN:
    for i in range(0, len(rows), 100):
        print(cp.post_prices(rows[i:i + 100]).get("ok"))
    print("보낸 수정:", len(rows))
