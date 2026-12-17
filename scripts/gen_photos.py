"""쿠팡 상품 사진 + 분야별 배경 → 제미나이(나노바나나)로 연출 사진 만들기.
GEMINI_API_KEY 가 있을 때만 돌고, 이미 만든 상품은 건너뜁니다 (다시 만들려면 상품에 "regen": true)."""
import base64, io, json, os, sys, time, urllib.request, urllib.error
from PIL import Image

KEY = os.environ.get("GEMINI_API_KEY", "").strip()
if not KEY:
    print("GEMINI_API_KEY 없음 → 건너뜀"); sys.exit(0)
MODELS = [m for m in os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image,gemini-3-pro-image,gemini-2.5-flash-image").split(",") if m]
BG = {"주방": "wood", "욕실": "stone", "생활": "linen", "먹거리": "linen", "외출": "concrete"}
PROMPT = ("Image 1 is an online-shop banner of a product. Use ONLY the product itself from it and ignore every logo, text, "
          "price, badge, button and the white background. Image 2 is an empty background scene. Create one photorealistic, "
          "premium lifestyle product photograph: place the exact same product naturally on the surface of image 2, centered, "
          "filling about 55% of the frame, with realistic contact shadows and soft natural window light, warm cinematic tone. "
          "Keep the product's shape, colors, packaging, labels and proportions exactly identical - do not redesign it, do not add "
          "or remove parts, do not invent text. No extra objects, no people, no text or watermark. Square 1:1.")

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://greeny.yenvan201478.workers.dev/"})
    return urllib.request.urlopen(req, timeout=60).read()

def b64img(raw, size=1024):
    im = Image.open(io.BytesIO(raw)).convert("RGB"); im.thumbnail((size, size))
    buf = io.BytesIO(); im.save(buf, "JPEG", quality=90); return base64.b64encode(buf.getvalue()).decode()

def gemini(model, parts):
    body = json.dumps({"contents": [{"parts": parts}], "generationConfig": {"responseModalities": ["IMAGE"]}}).encode()
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent", data=body,
                                 headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
    res = json.load(urllib.request.urlopen(req, timeout=180))
    for c in res.get("candidates", []):
        for p in c.get("content", {}).get("parts", []):
            d = p.get("inlineData") or p.get("inline_data")
            if d and d.get("data"):
                return base64.b64decode(d["data"])
    raise RuntimeError("이미지 없음: " + json.dumps(res)[:300])

path = "data/products.json"; data = json.load(open(path, encoding="utf-8")); changed = False
for it in data["items"]:
    src = it.get("srcPhoto") or it.get("photo", "")
    if "kurly.com" in it.get("url", ""):
        continue  # 컬리 사진은 그대로 써요
    if not src.startswith("http") or (it.get("srcPhoto") and not it.get("regen") and os.path.exists(it["photo"])):
        continue
    out = f"img/gen/{it['id']}.jpg"
    try:
        prod = b64img(fetch(src)); bg = b64img(open(f"img/bg/{BG.get(it.get('cat'), 'linen')}.jpg", "rb").read())
        parts = [{"text": PROMPT}, {"inlineData": {"mimeType": "image/jpeg", "data": prod}}, {"inlineData": {"mimeType": "image/jpeg", "data": bg}}]
        raw = None
        for m in MODELS:
            try:
                raw = gemini(m, parts); print("✓", it["id"], "←", m); break
            except urllib.error.HTTPError as e:
                b = e.read().decode("utf-8", "ignore"); print("  ", m, "실패:", e.code, b[:600].replace("\n", " "))
                if "limit: 0" in b: print("무료 사용량이 0이라 결제 설정이 필요해요 → 중단"); sys.exit(0)
                if e.code == 429 and "limit: 0" in str(getattr(e, "_b", "")): pass
                if e.code == 429: time.sleep(3)
            except Exception as e:
                print("  ", m, "실패:", str(e)[:200])
        if not raw:
            continue
        im = Image.open(io.BytesIO(raw)).convert("RGB"); im.thumbnail((900, 900)); im.save(out, "JPEG", quality=86)
        it["srcPhoto"] = src; it["photo"] = out; it.pop("regen", None); changed = True
        time.sleep(2)
    except Exception as e:
        print("✗", it["id"], e)
if changed:
    json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False)
print("changed" if changed else "no change")
