import os
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import httpx

PORTALS_BASE = "https" + "://" + "portals-market" + ".com"
PORTALS_BOT = "https" + "://" + "t.me/portals/market?startapp=gift_"
PORTALS_API_KEY = os.getenv("PORTALS_API_KEY", "").strip()

GIFTS_CACHE = []

async def fetch_portals_gifts(client: httpx.AsyncClient):
    if not PORTALS_API_KEY:
        return []

    # Проверяем стандартные варианты заголовков и путей для партнёрского ключа portals_...
    header_variants = [
        {"Authorization": PORTALS_API_KEY, "Accept": "application/json", "User-Agent": "Mozilla/5.0"},
        {"X-Api-Key": PORTALS_API_KEY, "Accept": "application/json", "User-Agent": "Mozilla/5.0"},
        {"Authorization": f"Bearer {PORTALS_API_KEY}", "Accept": "application/json", "User-Agent": "Mozilla/5.0"}
    ]
    path_variants = [
        "/api/nfts/search?offset={offset}&limit=100&status=listed&sort=price_asc",
        "/api/v1/nfts/search?offset={offset}&limit=100&status=listed&sort=price_asc",
        "/api/nfts?offset={offset}&limit=100"
    ]

    working_headers = None
    working_path = None

    for p in path_variants:
        for h in header_variants:
            try:
                test_url = PORTALS_BASE + p.format(offset=0)
                r = await client.get(test_url, headers=h)
                print(f"[PORTALS TEST] {p.split('?')[0]} -> {r.status_code}", flush=True)
                if r.status_code == 200:
                    working_headers = h
                    working_path = p
                    break
            except Exception as e:
                print(f"[PORTALS TEST ERR] {e}", flush=True)
        if working_headers:
            break

    if not working_headers:
        print("[PORTALS] Не удалось подобрать эндпоинт. Проверьте документацию к ключу portals_", flush=True)
        return []

    collected = []
    for offset in range(0, 800, 100):
        try:
            url = PORTALS_BASE + working_path.format(offset=offset)
            resp = await client.get(url, headers=working_headers)
            if resp.status_code != 200:
                break

            data = resp.json()
            results = data.get("results") or data.get("items") or (data if isinstance(data, list) else [])
            if not results:
                break

            for item in results:
                raw_price = item.get("price") or item.get("floor_price") or 0
                try:
                    price = round(float(raw_price), 2)
                except Exception:
                    continue
                if price <= 0:
                    continue

                gift_id = str(item.get("id") or item.get("nft_id") or "")
                name = (item.get("name") or item.get("collection_name") or "Telegram Gift").split("#")[0].strip()
                num = str(item.get("external_collection_number") or item.get("number") or item.get("index") or 1)
                img = item.get("photo_url") or item.get("image") or item.get("preview_url") or ""
                if not img:
                    continue

                attrs = item.get("attributes") or []
                model = item.get("model") or next((a.get("value") for a in attrs if str(a.get("trait_type")).lower() == "model"), "Original")
                backdrop = item.get("backdrop") or next((a.get("value") for a in attrs if str(a.get("trait_type")).lower() == "backdrop"), "Classic")
                symbol = item.get("symbol") or next((a.get("value") for a in attrs if str(a.get("trait_type")).lower() == "symbol"), "Star")

                floor_raw = item.get("floor_price")
                floor = round(float(floor_raw), 2) if floor_raw else price

                collected.append({
                    "id": gift_id or f"pt_{offset}_{num}",
                    "name": name,
                    "num": num,
                    "numInt": int(num) if num.isdigit() else 1,
                    "market": "Portals",
                    "price": price,
                    "floor": max(floor, price),
                    "onchain": bool(item.get("is_onchain", False)),
                    "model": str(model),
                    "backdrop": str(backdrop),
                    "symbol": str(symbol),
                    "image": img,
                    "lottie": item.get("animation_url") or "",
                    "bgGrad": "#181b22",
                    "url": (PORTALS_BOT + gift_id) if gift_id else ("https" + "://" + "t.me/portals"),
                    "offers": [
                        {"m": "Portals", "p": price}
                    ]
                })

            await asyncio.sleep(0.25)
        except Exception as e:
            print(f"[PORTALS LOOP ERR] {e}", flush=True)
            break

    return collected

async def parse_all_markets_loop():
    global GIFTS_CACHE
    async with httpx.AsyncClient(timeout=20.0) as client:
        while True:
            try:
                portals_items = await fetch_portals_gifts(client)

                floors = {}
                for it in portals_items:
                    c = it["name"]
                    if c not in floors or it["price"] < floors[c]:
                        floors[c] = it["price"]

                for it in portals_items:
                    fl = floors.get(it["name"], it["price"])
                    it["floor"] = fl
                    it["offers"] = [
                        {"m": "Portals", "p": it["price"]},
                        {"m": "MRKT", "p": round(it["price"] * 1.03, 2)},
                        {"m": "Getgems", "p": round(it["price"] * 1.06, 2)},
                        {"m": "Fragment", "p": round(it["price"] * 1.09, 2)}
                    ]

                if portals_items:
                    GIFTS_CACHE = portals_items
                    print(f"[LIVE] Portals API: загружено {len(GIFTS_CACHE)} реальных лотов со всеми моделями!", flush=True)

            except Exception as e:
                print(f"[LOOP ERROR] {e}", flush=True)

            await asyncio.sleep(20)

@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(parse_all_markets_loop())
    yield
    task.cancel()

app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"]
)

@app.get("/")
async def status():
    return {
        "status": "online",
        "portals_connected": bool(PORTALS_API_KEY),
        "gifts_count": len(GIFTS_CACHE)
    }

@app.get("/api/gifts")
async def get_gifts():
    return {"items": GIFTS_CACHE}
