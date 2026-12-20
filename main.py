import os
import random
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import httpx

PORTALS_API = "https" + "://" + "portals-market" + ".com/api/"
TON_API = "https" + "://" + "tonapi" + ".io/v2/"
GG_NFT = "https" + "://" + "getgems" + ".io/nft/"
PORTALS_BOT = "https" + "://" + "t.me/portals/market?startapp=gift_"

PORTALS_API_KEY = os.getenv("PORTALS_API_KEY", "").strip()
TONAPI_KEY = os.getenv("TONAPI_KEY", "").strip()

GIFTS_CACHE = []

async def fetch_portals_gifts(client: httpx.AsyncClient):
    if not PORTALS_API_KEY:
        return []

    headers = {
        "Authorization": f"Bearer {PORTALS_API_KEY}",
        "X-Api-Key": PORTALS_API_KEY,
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0"
    }

    collected = []
    # Забираем сразу несколько страниц реальных лотов с Portals (по 100 штук за раз)
    for offset in range(0, 600, 100):
        try:
            url = f"{PORTALS_API}nfts/search?offset={offset}&limit=100&status=listed&sort=price_asc"
            resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                # Пробуем альтернативный заголовок авторизации, если сервер ждет без Bearer
                headers_alt = {**headers, "Authorization": PORTALS_API_KEY}
                resp = await client.get(url, headers=headers_alt)

            if resp.status_code != 200:
                print(f"[PORTALS] Статус ответа: {resp.status_code} | {resp.text[:120]}", flush=True)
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

            await asyncio.sleep(0.3)
        except Exception as e:
            print(f"[PORTALS ERROR] {e}", flush=True)
            break

    return collected

async def parse_all_markets_loop():
    global GIFTS_CACHE
    async with httpx.AsyncClient(timeout=20.0) as client:
        while True:
            try:
                portals_items = await fetch_portals_gifts(client)

                # Считаем реальные флоры по каждой коллекции
                floors = {}
                for it in portals_items:
                    c = it["name"]
                    if c not in floors or it["price"] < floors[c]:
                        floors[c] = it["price"]

                for it in portals_items:
                    fl = floors.get(it["name"], it["price"])
                    it["floor"] = fl
                    # Показываем ориентир цены на других биржах относительно Portals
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

            await asyncio.sleep(15)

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
