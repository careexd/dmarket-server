import os
import random
import asyncio
from urllib.parse import unquote, urlparse
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from curl_cffi.requests import AsyncSession
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.functions.messages import RequestAppWebViewRequest
from telethon.tl.types import InputBotAppShortName

TG_API_ID = int(os.getenv("TG_API_ID", "0"))
TG_API_HASH = os.getenv("TG_API_HASH", "").strip()
TG_SESSION = os.getenv("TG_SESSION", "").strip()
TONAPI_KEY = os.getenv("TONAPI_KEY", "").strip()

TON_API = "https" + "://" + "tonapi" + ".io/v2/"
GG_NFT = "https" + "://" + "getgems" + ".io/nft/"

GIFTS_CACHE = []

async def get_webapp_session(tg_client: TelegramClient, bot_username: str, short_name: str):
    try:
        bot_entity = await tg_client.get_input_entity(bot_username)
        app = InputBotAppShortName(bot_id=bot_entity, short_name=short_name)
        res = await tg_client(RequestAppWebViewRequest(
            peer=bot_entity,
            app=app,
            platform="android",
            write_allowed=True
        ))
        parsed = urlparse(res.url)
        base_origin = f"{parsed.scheme}://{parsed.netloc}"
        init_data = ""
        if "#tgWebAppData=" in res.url:
            raw_data = res.url.split("#tgWebAppData=")[1].split("&")[0]
            init_data = unquote(raw_data)
        return base_origin, init_data
    except Exception as e:
        print(f"[TG AUTH {bot_username}] Ошибка: {e}", flush=True)
    return "", ""

async def fetch_portals_real(session: AsyncSession, base_origin: str, init_data: str):
    if not init_data or not base_origin:
        return []
    headers = {
        "Authorization": f"tma {init_data}",
        "Accept": "application/json, text/plain, */*",
        "Origin": base_origin,
        "Referer": base_origin + "/"
    }
    items = []
    for offset in range(0, 500, 100):
        try:
            url = f"{base_origin}/api/nfts/search?offset={offset}&limit=100&status=listed&sort=price_asc"
            r = await session.get(url, headers=headers)
            if r.status_code != 200:
                print(f"[PORTALS] HTTP {r.status_code}: {r.text[:100]}", flush=True)
                break
            data = r.json()
            results = data.get("results") or []
            if not results:
                break
            for it in results:
                price = round(float(it.get("price") or 0), 2)
                if price <= 0:
                    continue
                gid = str(it.get("id") or "")
                name = (it.get("name") or "Gift").split("#")[0].strip()
                num = str(it.get("external_collection_number") or it.get("number") or 1)
                img = it.get("photo_url") or ""
                if not img:
                    continue
                attrs = it.get("attributes") or []
                model = next((a.get("value") for a in attrs if str(a.get("trait_type")).lower() == "model"), "Original")
                backdrop = next((a.get("value") for a in attrs if str(a.get("trait_type")).lower() == "backdrop"), "Classic")
                symbol = next((a.get("value") for a in attrs if str(a.get("trait_type")).lower() == "symbol"), "Star")

                direct_link = ("https" + "://" + "t.me/portals/market?startapp=gift_") + gid if gid else ("https" + "://" + "t.me/portals")

                items.append({
                    "key": f"{name.lower()}_{num}",
                    "id": f"pt_{gid}",
                    "name": name,
                    "num": num,
                    "numInt": int(num) if num.isdigit() else 1,
                    "market": "Portals",
                    "price": price,
                    "onchain": bool(it.get("is_onchain", False)),
                    "model": str(model),
                    "backdrop": str(backdrop),
                    "symbol": str(symbol),
                    "image": img,
                    "lottie": it.get("animation_url") or "",
                    "url": direct_link
                })
            await asyncio.sleep(0.3)
        except Exception as e:
            print(f"[PORTALS ERR] {e}", flush=True)
            break
    return items
async def fetch_mrkt_real(session: AsyncSession, base_origin: str, init_data: str):
    if not init_data or not base_origin:
        return []
    api_base = base_origin.replace("://cdn.", "://api.").replace("://app.", "://api.")
    if "api." not in api_base:
        api_base = api_base.replace("://", "://api.")

    headers = {
        "Authorization": f"tma {init_data}",
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "Origin": base_origin,
        "Referer": base_origin + "/"
    }
    items = []
    try:
        auth_r = await session.post(f"{api_base}/api/v1/auth", json={"data": init_data}, headers=headers)
        if auth_r.status_code == 200:
            token = auth_r.json().get("token")
            if token:
                headers["Authorization"] = f"Bearer {token}"

        cursor = ""
        for _ in range(5):
            body = {
                "collectionNames": [],
                "modelNames": [],
                "backdropNames": [],
                "symbolNames": [],
                "ordering": "Price",
                "lowToHigh": True,
                "maxPrice": None,
                "minPrice": None,
                "mintable": None,
                "number": None,
                "count": 100,
                "cursor": cursor
            }
            r = await session.post(f"{api_base}/api/v1/gifts/saling", json=body, headers=headers)
            if r.status_code != 200:
                print(f"[MRKT] HTTP {r.status_code}: {r.text[:100]}", flush=True)
                break
            data = r.json()
            results = data.get("gifts") or data.get("items") or (data if isinstance(data, list) else [])
            cursor = data.get("cursor") or ""
            if not results:
                break
            for it in results:
                raw_p = it.get("salePrice") or it.get("price") or 0
                price = round(float(raw_p) / 1e9, 2) if float(raw_p) > 10000 else round(float(raw_p), 2)
                if price <= 0:
                    continue
                gid = str(it.get("id") or "")
                name = (it.get("collectionName") or it.get("title") or it.get("name") or "Gift").split("#")[0].strip()
                num = str(it.get("number") or it.get("num") or 1)
                img = it.get("imageUrl") or it.get("photoUrl") or ""
                if not img:
                    continue

                direct_link = ("https" + "://" + "t.me/mrkt/app?startapp=gift_") + gid if gid else ("https" + "://" + "t.me/mrkt")

                items.append({
                    "key": f"{name.lower()}_{num}",
                    "id": f"mr_{gid}",
                    "name": name,
                    "num": num,
                    "numInt": int(num) if num.isdigit() else 1,
                    "market": "MRKT",
                    "price": price,
                    "onchain": False,
                    "model": str(it.get("modelName") or it.get("model") or "Original"),
                    "backdrop": str(it.get("backdropName") or it.get("backdrop") or "Classic"),
                    "symbol": str(it.get("symbolName") or it.get("symbol") or "Star"),
                    "image": img,
                    "lottie": "",
                    "url": direct_link
                })
            if not cursor:
                break
            await asyncio.sleep(0.3)
    except Exception as e:
        print(f"[MRKT ERR] {e}", flush=True)
    return items

async def parse_all_markets_forever():
    global GIFTS_CACHE
    tg_client = None
    if TG_API_ID and TG_API_HASH and TG_SESSION:
        tg_client = TelegramClient(StringSession(TG_SESSION), TG_API_ID, TG_API_HASH)
        await tg_client.connect()
        print("[TG] Аккаунт подключен!", flush=True)

    async with AsyncSession(impersonate="chrome120", timeout=20.0) as session:
        while True:
            try:
                all_raw = []
                if tg_client and await tg_client.is_user_authorized():
                    pt_origin, pt_init = await get_webapp_session(tg_client, "portals", "market")
                    mr_origin, mr_init = await get_webapp_session(tg_client, "mrkt", "app")

                    pt_items = await fetch_portals_real(session, pt_origin, pt_init)
                    mr_items = await fetch_mrkt_real(session, mr_origin, mr_init)
                    all_raw.extend(pt_items)
                    all_raw.extend(mr_items)
                    print(f"[LIVE] Собрано: Portals={len(pt_items)}, MRKT={len(mr_items)}", flush=True)

                col_floors = {}
                by_exact_gift = {}

                for it in all_raw:
                    cname = it["name"]
                    if cname not in col_floors or it["price"] < col_floors[cname]:
                        col_floors[cname] = it["price"]
                    by_exact_gift.setdefault(it["key"], []).append({
                        "m": it["market"],
                        "p": it["price"],
                        "url": it["url"]
                    })

                final_list = []
                for it in all_raw:
                    fl = col_floors.get(it["name"], it["price"])
                    offers = sorted(by_exact_gift.get(it["key"], []), key=lambda x: x["p"])
                    if not offers:
                        offers = [{"m": it["market"], "p": it["price"], "url": it["url"]}]

                    best_sell_price = max(fl, offers[-1]["p"])
                    best_sell_market = offers[-1]["m"] if offers[-1]["p"] > it["price"] else "Floor / Другая биржа"
                    profit = round(best_sell_price - it["price"], 2)

                    it["floor"] = fl
                    it["offers"] = offers
                    it["sellMarket"] = best_sell_market
                    it["sellPrice"] = best_sell_price
                    it["profit"] = profit
                    it["bgGrad"] = "transparent"
                    final_list.append(it)

                if final_list:
                    random.shuffle(final_list)
                    GIFTS_CACHE = final_list

            except Exception as e:
                print(f"[MAIN LOOP ERR] {e}", flush=True)

            await asyncio.sleep(20)

@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(parse_all_markets_forever())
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
        "tg_session_active": bool(TG_SESSION),
        "gifts_count": len(GIFTS_CACHE)
    }

@app.get("/api/gifts")
async def get_gifts():
    return {"items": GIFTS_CACHE}
