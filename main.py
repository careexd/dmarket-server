import os
import random
import asyncio
from urllib.parse import unquote, urlparse
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import httpx
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.functions.messages import RequestAppWebViewRequest
from telethon.tl.types import InputBotAppShortName

TG_API_ID = int(os.getenv("TG_API_ID", "0"))
TG_API_HASH = os.getenv("TG_API_HASH", "").strip()
TG_SESSION = os.getenv("TG_SESSION", "").strip()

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
        print(f"[TG APP {bot_username}] Origin: {base_origin} | Auth: {bool(init_data)}", flush=True)
        return base_origin, init_data
    except Exception as e:
        print(f"[TG AUTH {bot_username}] Ошибка: {e}", flush=True)
    return "", ""

async def fetch_portals_real(client: httpx.AsyncClient, base_origin: str, init_data: str):
    if not init_data or not base_origin:
        return []
    headers = {
        "Authorization": f"tma {init_data}",
        "Accept": "application/json",
        "Origin": base_origin,
        "Referer": base_origin + "/",
        "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0.0.0 Mobile Safari/537.36"
    }
    items = []
    api_hosts = [
        base_origin + "/api/",
        base_origin.replace("://", "://api.") + "/api/"
    ]
    working_api = ""
    for host in api_hosts:
        try:
            r = await client.get(f"{host}nfts/search?offset=0&limit=50&status=listed&sort=price_asc", headers=headers)
            if r.status_code == 200:
                working_api = host
                break
        except Exception:
            continue

    if not working_api:
        return []

    for offset in range(0, 600, 100):
        try:
            url = f"{working_api}nfts/search?offset={offset}&limit=100&status=listed&sort=price_asc"
            r = await client.get(url, headers=headers)
            if r.status_code != 200:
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
            await asyncio.sleep(0.25)
        except Exception as e:
            print(f"[PORTALS ERR] {e}", flush=True)
            break
    return items
async def fetch_mrkt_real(client: httpx.AsyncClient, base_origin: str, init_data: str):
    if not init_data or not base_origin:
        return []
    api_base = base_origin.replace("://cdn.", "://api.").replace("://app.", "://api.")
    if "api." not in api_base:
        api_base = api_base.replace("://", "://api.")
    api_base += "/api/v1/"

    headers = {
        "Authorization": f"tma {init_data}",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": base_origin,
        "User-Agent": "Mozilla/5.0"
    }
    items = []
    try:
        auth_r = await client.post(f"{api_base}auth", json={"data": init_data}, headers=headers)
        if auth_r.status_code == 200:
            token = auth_r.json().get("token")
            if token:
                headers["Authorization"] = f"Bearer {token}"

        for page in range(1, 5):
            r = await client.get(f"{api_base}gifts?page={page}&limit=100&sort=price_asc", headers=headers)
            if r.status_code != 200:
                break
            data = r.json()
            results = data.get("items") or data.get("results") or (data if isinstance(data, list) else [])
            if not results:
                break
            for it in results:
                raw_p = it.get("price") or 0
                price = round(float(raw_p) / 1e9, 2) if float(raw_p) > 10000 else round(float(raw_p), 2)
                if price <= 0:
                    continue
                gid = str(it.get("id") or "")
                name = (it.get("title") or it.get("name") or "Gift").split("#")[0].strip()
                num = str(it.get("number") or it.get("num") or 1)
                img = it.get("imageUrl") or it.get("photo_url") or ""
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
                    "model": str(it.get("model") or "Original"),
                    "backdrop": str(it.get("backdrop") or "Classic"),
                    "symbol": str(it.get("symbol") or "Star"),
                    "image": img,
                    "lottie": "",
                    "url": direct_link
                })
            await asyncio.sleep(0.25)
    except Exception as e:
        print(f"[MRKT ERR] {e}", flush=True)
    return items

async def parse_all_markets_forever():
    global GIFTS_CACHE
    tg_client = None
    if TG_API_ID and TG_API_HASH and TG_SESSION:
        tg_client = TelegramClient(StringSession(TG_SESSION), TG_API_ID, TG_API_HASH)
        await tg_client.connect()
        print("[TG] Левый аккаунт успешно подключен для сбора бирж!", flush=True)

    async with httpx.AsyncClient(timeout=20.0) as client:
        while True:
            try:
                all_raw = []
                if tg_client and await tg_client.is_user_authorized():
                    pt_origin, pt_init = await get_webapp_session(tg_client, "portals", "market")
                    mr_origin, mr_init = await get_webapp_session(tg_client, "mrkt", "app")

                    pt_items = await fetch_portals_real(client, pt_origin, pt_init)
                    mr_items = await fetch_mrkt_real(client, mr_origin, mr_init)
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
                    best_sell_market = offers[-1]["m"] if offers[-1]["p"] > it["price"] else "Getgems / Floor"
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
