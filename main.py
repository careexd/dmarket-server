import os
import re
import base64
import struct
import random
import asyncio
import urllib.parse
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
import httpx
from curl_cffi.requests import AsyncSession
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.functions.messages import RequestWebViewRequest

TON_API = "https" + "://" + "tonapi" + ".io/v2/"
GG_NFT = "https" + "://" + "getgems" + ".io/nft/"
TONAPI_KEY = os.getenv("TONAPI_KEY", "").strip()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "@diankose").strip()
CHANNEL_URL = "https" + "://" + "t.me/diankose"
DEFAULT_APP = "https" + "://" + "snazzy-mandazi-ae2c9e.netlify" + ".app"
WEBAPP_URL = os.getenv("WEBAPP_URL", DEFAULT_APP).strip() or DEFAULT_APP
PROXY_URL = os.getenv("PROXY_URL", "").strip()

TG_API_ID = int(os.getenv("TG_API_ID", "0").strip() or 0)
TG_API_HASH = os.getenv("TG_API_HASH", "").strip()
TG_SESSION = os.getenv("TG_SESSION", "").strip()

COLLECTION_QUERIES = [
    "Plush Pepe", "Durov's Cap", "Whip Cupcakes", "Lol Pop", "Desk Calendar",
    "Scared Cat", "Precious Peach", "Astral Shard", "Spiced Wine", "Signet Ring",
    "Vintage Cigar", "Homemade Cake", "Hex Pot", "Instant Ramen", "Snake Box",
    "Xmas Stocking", "Perfume Bottle", "Magic Potion", "Kissed Frog", "Berry Box",
    "Eternal Rose", "Diamond Ring", "Crystal Ball", "Skull Flower", "Trapped Heart",
    "Star Notepad", "Santa Hat", "Jingle Bells", "Ginger Cookie", "Snow Globe",
    "Winter Wreath", "Candy Cane", "Cookie Heart", "Spy Agaric", "Witch Hat",
    "Flying Broom", "Voodoo Doll", "Evil Eye", "Hypno Lollipop", "Record Player",
    "Mini Oscar", "Ion Gem", "Swiss Watch", "Loot Bag", "Bonded Ring",
    "Tama Gadget", "Genie Lamp", "Sharp Tongue", "Electric Skull", "Top Hat",
    "Bday Candle", "Bow Tie", "Sakura Flower", "Jester Hat", "Party Sparkler"
]

GIFTS_CACHE = []
USER_ALERTS = []
SENT_NOTIFICATIONS = set()
KNOWN_COLLECTIONS = {}
tg_user_client = None
def raw_to_friendly_ton(raw_addr: str) -> str:
    if not raw_addr or ":" not in raw_addr:
        return raw_addr
    try:
        wc_str, hex_part = raw_addr.split(":", 1)
        wc = int(wc_str)
        addr_bytes = bytes.fromhex(hex_part)
        payload = struct.pack(">Bb", 0x11, wc) + addr_bytes
        crc = 0
        for b in payload:
            crc ^= (b << 8)
            for _ in range(8):
                crc = ((crc << 1) ^ 0x1021) if (crc & 0x8000) else (crc << 1)
                crc &= 0xFFFF
        full = payload + struct.pack(">H", crc)
        return base64.urlsafe_b64encode(full).decode("ascii")
    except Exception:
        return raw_addr

def extract_list_from_json(obj):
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for k in ("gifts", "items", "results", "data", "list", "rows", "nfts"):
            val = obj.get(k)
            if isinstance(val, list) and val:
                return val
            if isinstance(val, dict):
                nested = extract_list_from_json(val)
                if nested:
                    return nested
    return []

def is_telegram_gift(nft):
    meta = nft.get("metadata", {})
    attrs = meta.get("attributes", [])
    return any(a.get("trait_type") in ("Backdrop", "Model", "Symbol") for a in attrs)

def build_tonapi_card(nft, idx, floors):
    if not is_telegram_gift(nft):
        return None
    sale = nft.get("sale") or {}
    raw_val = sale.get("price", {}).get("value")
    if not raw_val or int(raw_val) <= 0:
        return None

    meta = nft.get("metadata", {})
    attrs = meta.get("attributes", [])
    previews = nft.get("previews", [])
    img = meta.get("image") or (previews[1]["url"] if len(previews) > 1 else "")
    if not img:
        return None

    full_name = meta.get("name") or nft.get("collection", {}).get("name") or "Telegram Gift"
    clean_name = full_name.split("#")[0].strip() or "Gift"
    num_str = full_name.split("#")[1].strip() if "#" in full_name else str(nft.get("index", idx + 1))

    price = round(int(raw_val) / 1e9, 2)
    market_raw = (sale.get("market", {}).get("name") or "").lower()
    market_name = "Fragment" if "fragment" in market_raw else "Getgems"
    raw_addr = nft.get("address", "")
    friendly_addr = raw_to_friendly_ton(raw_addr)

    fl = floors.get(clean_name, price)
    sell_price = max(fl, round(price * 1.09, 2))
    sell_market = "MRKT" if market_name == "Getgems" else "Getgems"
    profit = round(sell_price - price, 2)

    if market_name == "Getgems":
        url = GG_NFT + friendly_addr
    else:
        slug = "".join(ch for ch in clean_name.lower() if ch.isalnum())
        url = "https" + "://" + "fragment" + f".com/gift/{slug}-{num_str}"

    return {
        "id": friendly_addr,
        "name": clean_name,
        "num": num_str,
        "numInt": int(num_str) if num_str.isdigit() else 1,
        "market": market_name,
        "price": price,
        "floor": min(fl, price),
        "onchain": True,
        "model": next((a["value"] for a in attrs if a.get("trait_type") == "Model"), "Original"),
        "backdrop": next((a["value"] for a in attrs if a.get("trait_type") == "Backdrop"), "Emerald"),
        "symbol": next((a["value"] for a in attrs if a.get("trait_type") == "Symbol"), "Star"),
        "image": img,
        "lottie": meta.get("lottie", ""),
        "bgGrad": "transparent",
        "url": url,
        "sellMarket": sell_market,
        "sellPrice": sell_price,
        "profit": profit,
        "offers": [{"m": market_name, "p": price, "url": url}]
    }

async def open_telegram_miniapp(bot_username: str, app_url: str) -> str:
    global tg_user_client
    if not TG_API_ID or not TG_API_HASH or not TG_SESSION:
        return ""
    try:
        if tg_user_client is None:
            tg_user_client = TelegramClient(StringSession(TG_SESSION), TG_API_ID, TG_API_HASH)
        if not tg_user_client.is_connected():
            await tg_user_client.connect()
        if not await tg_user_client.is_user_authorized():
            return ""
        bot_peer = await tg_user_client.get_input_entity(bot_username)
        wv = await tg_user_client(RequestWebViewRequest(
            peer=bot_peer,
            bot=bot_peer,
            platform="android",
            url=app_url
        ))
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(wv.url).fragment)
        return qs.get("tgWebAppData", [""])[0]
    except Exception:
        return ""
async def fetch_mrkt_real() -> list:
    cards = []
    app_origin = "https" + "://" + "cdn.tgmrkt" + ".io"
    api_base = "https" + "://" + "api.tgmrkt" + ".io"
    init_data = await open_telegram_miniapp("mrkt", app_origin + "/")
    if not init_data:
        return cards

    base_headers = {
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "Origin": app_origin,
        "Referer": app_origin + "/"
    }
    try:
        async with AsyncSession(impersonate="chrome131", timeout=20.0) as session:
            auth_r = await session.post(f"{api_base}/api/v1/auth", json={"data": init_data}, headers=base_headers)
            if auth_r.status_code != 200:
                print(f"[MRKT_AUTH_ERR] {auth_r.status_code}", flush=True)
                return cards

            auth_json = auth_r.json()
            token = auth_json.get("token") or auth_json.get("accessToken") or (auth_json.get("data") or {}).get("token")
            if not token:
                return cards

            auth_headers = {**base_headers, "Authorization": f"Bearer {token}"}

            for offset in range(0, 3000, 150):
                payload = {
                    "count": 150,
                    "offset": offset,
                    "ordering": "Price",
                    "lowToHigh": True,
                    "collectionNames": [],
                    "modelNames": [],
                    "backdropNames": [],
                    "symbolNames": []
                }
                r = await session.post(f"{api_base}/api/v1/gifts/saling", json=payload, headers=auth_headers)
                if r.status_code != 200:
                    break

                data = r.json()
                items = extract_list_from_json(data)
                if not items:
                    if offset == 0:
                        print(f"[MRKT_RAW] {str(data)[:200]}", flush=True)
                    break

                for it in items:
                    if not isinstance(it, dict):
                        continue
                    raw_p = it.get("salePrice") or it.get("price") or it.get("amount") or 0
                    try:
                        p_num = float(raw_p)
                    except Exception:
                        continue
                    price = round(p_num / 1e9 if p_num > 10000 else p_num, 2)
                    nft_id = str(it.get("id") or it.get("giftId") or it.get("uuid") or "")
                    img = it.get("imageUrl") or it.get("photoUrl") or it.get("image") or it.get("lottieUrl") or ""
                    if price <= 0 or not nft_id or not img:
                        continue
                    title = str(it.get("title") or it.get("name") or it.get("collectionName") or "Gift")
                    name = title.split("#")[0].strip()
                    num = str(it.get("number") or it.get("num") or (title.split("#")[1] if "#" in title else "1"))
                    fl = round(float(it.get("floorPrice") or price), 2)
                    sell_price = max(fl, round(price * 1.09, 2))
                    url = "https" + "://" + "t.me/mrkt/app?startapp=" + nft_id
                    cards.append({
                        "id": f"mrkt_{nft_id}",
                        "name": name,
                        "num": num,
                        "numInt": int(num) if num.isdigit() else 1,
                        "market": "MRKT",
                        "price": price,
                        "floor": min(fl, price),
                        "onchain": False,
                        "model": it.get("modelName") or it.get("model") or "Original",
                        "backdrop": it.get("backdropName") or it.get("backdrop") or "Emerald",
                        "symbol": it.get("symbolName") or it.get("symbol") or "Star",
                        "image": img,
                        "lottie": it.get("lottieUrl") or "",
                        "bgGrad": "transparent",
                        "url": url,
                        "sellMarket": "Getgems",
                        "sellPrice": sell_price,
                        "profit": round(sell_price - price, 2),
                        "offers": [{"m": "MRKT", "p": price, "url": url}]
                    })
                await asyncio.sleep(0.2)
        print(f"[MRKT] Выкачано реальных лотов: {len(cards)}", flush=True)
    except Exception as e:
        print(f"[MRKT_ERR] {e}", flush=True)
    return cards
async def fetch_fragment_and_portals() -> list:
    cards = []
    # 1. Забираем реальные выставленные лоты с Fragment напрямую
    frag_url = "https" + "://" + "fragment" + ".com/gifts"
    try:
        async with httpx.AsyncClient(timeout=15.0, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}) as cl:
            r = await cl.get(frag_url, params={"sort": "price_asc", "filter": "sale"})
            if r.status_code == 200:
                blocks = re.findall(r'href="/gift/([a-z0-9]+)-(\d+)"(.*?)</a>', r.text, re.S)
                for slug, num, body in blocks[:500]:
                    p_m = re.search(r'icon-ton[^>]*>.*?([\d,]+(?:\.\d+)?)', body, re.S)
                    img_m = re.search(r'<img[^>]+src="([^"]+)"', body)
                    title_m = re.search(r'tm-grid-item-title[^>]*>([^<]+)<', body)
                    if not p_m or not img_m:
                        continue
                    price = round(float(p_m.group(1).replace(",", "")), 2)
                    if price <= 0:
                        continue
                    name = (title_m.group(1).strip() if title_m else slug.capitalize()).split("#")[0].strip()
                    url = "https" + "://" + "fragment" + f".com/gift/{slug}-{num}"
                    cards.append({
                        "id": f"frag_{slug}_{num}",
                        "name": name,
                        "num": num,
                        "numInt": int(num) if num.isdigit() else 1,
                        "market": "Fragment",
                        "price": price,
                        "floor": price,
                        "onchain": True,
                        "model": "Original",
                        "backdrop": "Fragment",
                        "symbol": "Star",
                        "image": img_m.group(1),
                        "lottie": "",
                        "bgGrad": "transparent",
                        "url": url,
                        "sellMarket": "MRKT",
                        "sellPrice": round(price * 1.09, 2),
                        "profit": round(price * 0.09, 2),
                        "offers": [{"m": "Fragment", "p": price, "url": url}]
                    })
                print(f"[FRAGMENT] Выкачано реальных лотов: {len(cards)}", flush=True)
    except Exception as e:
        print(f"[FRAG_ERR] {e}", flush=True)

    # 2. Забираем реальные лоты с Portals (пробуем сначала без прокси, затем с PROXY_URL если задан)
    base_origin = "https" + "://" + "portal-market" + ".com"
    init_data = await open_telegram_miniapp("portals", base_origin + "/")
    if not init_data:
        return cards

    headers = {
        "Authorization": f"tma {init_data}",
        "Accept": "application/json",
        "Origin": base_origin,
        "Referer": base_origin + "/"
    }
    proxy_candidates = [None]
    if PROXY_URL:
        proxy_candidates.insert(0, {"http": PROXY_URL, "https": PROXY_URL})

    for prx in proxy_candidates:
        portals_count = 0
        try:
            async with AsyncSession(impersonate="chrome131", timeout=20.0, proxies=prx) as session:
                for offset in range(0, 2500, 100):
                    r = await session.get(
                        f"{base_origin}/api/nfts/search",
                        params={"offset": offset, "limit": 100, "status": "listed"},
                        headers=headers
                    )
                    if r.status_code != 200:
                        break
                    items = extract_list_from_json(r.json())
                    if not items:
                        break
                    for it in items:
                        price = round(float(it.get("price") or 0), 2)
                        nft_id = str(it.get("id") or "")
                        img = it.get("photo_url") or it.get("image") or ""
                        if price <= 0 or not nft_id or not img:
                            continue
                        name = str(it.get("name") or it.get("collection_name") or "Gift").split("#")[0].strip()
                        num = str(it.get("external_collection_number") or it.get("number") or "1")
                        attrs = it.get("attributes") or []
                        model = it.get("model") or next((a.get("value") for a in attrs if a.get("trait_type") == "Model"), "Original")
                        backdrop = it.get("backdrop") or next((a.get("value") for a in attrs if a.get("trait_type") == "Backdrop"), "Emerald")
                        symbol = it.get("symbol") or next((a.get("value") for a in attrs if a.get("trait_type") == "Symbol"), "Star")
                        url = "https" + "://" + "t.me/portals/market?startapp=" + nft_id
                        cards.append({
                            "id": f"portals_{nft_id}",
                            "name": name,
                            "num": num,
                            "numInt": int(num) if num.isdigit() else 1,
                            "market": "Portals",
                            "price": price,
                            "floor": price,
                            "onchain": False,
                            "model": model,
                            "backdrop": backdrop,
                            "symbol": symbol,
                            "image": img,
                            "lottie": "",
                            "bgGrad": "transparent",
                            "url": url,
                            "sellMarket": "MRKT",
                            "sellPrice": round(price * 1.09, 2),
                            "profit": round(price * 0.09, 2),
                            "offers": [{"m": "Portals", "p": price, "url": url}]
                        })
                        portals_count += 1
                    await asyncio.sleep(0.2)
            if portals_count > 0:
                print(f"[PORTALS] Выкачано реальных лотов: {portals_count}", flush=True)
                break
        except Exception:
            continue
    return cards
async def check_user_subscribed(client: httpx.AsyncClient, user_id: int) -> bool:
    if not BOT_TOKEN or not CHANNEL_ID:
        return True
    url = "https" + "://" + "api.telegram.org/bot" + BOT_TOKEN + "/getChatMember"
    try:
        r = await client.get(url, params={"chat_id": CHANNEL_ID, "user_id": user_id})
        data = r.json()
        if data.get("ok"):
            st = data["result"].get("status", "")
            return st in ("creator", "administrator", "member", "restricted")
    except Exception:
        pass
    return False

async def send_bot_welcome_or_sub(client: httpx.AsyncClient, chat_id: int, user_id: int):
    base_tg = "https" + "://" + "api.telegram.org/bot" + BOT_TOKEN
    is_sub = await check_user_subscribed(client, user_id)
    if not is_sub:
        text = (
            "🔒 **Для доступа к боту проверьте подписку на канал**\n\n"
            "Подпишитесь на наш канал, после чего нажмите кнопку **«Я подписался»** ниже."
        )
        kb = {
            "inline_keyboard": [
                [{"text": "📢 Канал", "url": CHANNEL_URL}],
                [{"text": "✅ Я подписался", "callback_data": "check_sub"}]
            ]
        }
        await client.post(f"{base_tg}/sendMessage", json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "Markdown",
            "reply_markup": kb
        })
    else:
        text = (
            "👋 **Добро пожаловать в DMarket!**\n\n"
            "Единый агрегатор Telegram-подарков и NFT в одном окне:\n"
            "🛍 **Маркет** — актуальные лоты с Portals, MRKT, Getgems и Fragment\n"
            "⚡ **Флип-сканер** — поиск выгодных лотов ниже флора для перепродажи\n"
            "🎁 **Портфель** — оценка и мониторинг твоих подарков по TON Connect\n"
            "🔔 **Снайпер** — мгновенные уведомления в ЛС при появлении нужной цены\n\n"
            "Нажмите кнопку ниже, чтобы открыть маркет:"
        )
        kb = {
            "inline_keyboard": [
                [{"text": "🟢 DMarket", "web_app": {"url": WEBAPP_URL}}]
            ]
        }
        await client.post(f"{base_tg}/sendMessage", json={
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "Markdown",
            "reply_markup": kb
        })

async def bot_polling_loop():
    if not BOT_TOKEN:
        return
    base_tg = "https" + "://" + "api.telegram.org/bot" + BOT_TOKEN
    offset = 0
    async with httpx.AsyncClient(timeout=25.0) as client:
        while True:
            try:
                r = await client.get(f"{base_tg}/getUpdates", params={"offset": offset, "timeout": 15})
                if r.status_code == 200:
                    for upd in r.json().get("result", []):
                        offset = upd["update_id"] + 1
                        if "message" in upd:
                            msg = upd["message"]
                            txt = (msg.get("text") or "").strip()
                            chat_id = msg["chat"]["id"]
                            uid = msg["from"]["id"]
                            if txt.startswith("/start"):
                                await send_bot_welcome_or_sub(client, chat_id, uid)
                        elif "callback_query" in upd:
                            cb = upd["callback_query"]
                            cb_id = cb["id"]
                            uid = cb["from"]["id"]
                            chat_id = cb["message"]["chat"]["id"]
                            if cb.get("data") == "check_sub":
                                is_sub = await check_user_subscribed(client, uid)
                                await client.post(f"{base_tg}/answerCallbackQuery", json={
                                    "callback_query_id": cb_id,
                                    "text": "✅ Подписка подтверждена!" if is_sub else "❌ Вы ещё не подписались на канал!",
                                    "show_alert": not is_sub
                                })
                                if is_sub:
                                    await send_bot_welcome_or_sub(client, chat_id, uid)
            except Exception:
                await asyncio.sleep(3)

async def check_and_send_sniper_alerts(client: httpx.AsyncClient, items: list):
    if not BOT_TOKEN or not USER_ALERTS:
        return
    tg_send_url = "https" + "://" + "api.telegram.org/bot" + BOT_TOKEN + "/sendMessage"
    for alert in USER_ALERTS:
        if not alert.get("active"):
            continue
        chat_id = alert.get("chat_id")
        col_q = str(alert.get("col", "")).lower().strip()
        max_p = float(alert.get("price", 0))
        mkt_q = str(alert.get("market", "Все биржи"))

        if not chat_id or not col_q or max_p <= 0:
            continue

        for it in items:
            if col_q in it["name"].lower() and it["price"] <= max_p:
                if mkt_q != "Все биржи" and it["market"] != mkt_q:
                    continue
                notif_key = f"{chat_id}_{alert.get('id')}_{it['id']}"
                if notif_key in SENT_NOTIFICATIONS:
                    continue
                SENT_NOTIFICATIONS.add(notif_key)
                text = (
                    f"🎯 **Сработала цель Снайпера!**\n\n"
                    f"🎁 Подарок: **{it['name']} #{it['num']}**\n"
                    f"💰 Цена: **{it['price']} TON** (цель: ≤ {max_p} TON)\n"
                    f"🏪 Биржа: **{it['market']}**\n"
                    f"🎨 Модель: {it['model']} | Фон: {it['backdrop']}\n\n"
                    f"👉 [Открыть лот на {it['market']}]({it['url']})"
                )
                try:
                    await client.post(tg_send_url, json={
                        "chat_id": chat_id,
                        "text": text,
                        "parse_mode": "Markdown",
                        "disable_web_page_preview": True
                    })
                except Exception:
                    pass
async def safe_get(client: httpx.AsyncClient, url: str, params: dict = None, delay: float = 1.15):
    for attempt in range(3):
        await asyncio.sleep(delay)
        try:
            r = await client.get(url, params=params)
            if r.status_code == 200:
                return r
            if r.status_code == 429:
                await asyncio.sleep(2.5 * (attempt + 1))
                continue
            return r
        except Exception:
            await asyncio.sleep(1.5)
    return None

def collect_onchain_cards(raw_nfts):
    floors = {}
    for n in raw_nfts:
        rv = (n.get("sale") or {}).get("price", {}).get("value")
        if rv and int(rv) > 0:
            p = round(int(rv) / 1e9, 2)
            cn = (n.get("metadata", {}).get("name") or "").split("#")[0].strip()
            if cn and (cn not in floors or p < floors[cn]):
                floors[cn] = p
    return [c for i, n in enumerate(raw_nfts) if (c := build_tonapi_card(n, i, floors))]

async def parse_all_collections_loop():
    global GIFTS_CACHE
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    if TONAPI_KEY:
        headers["Authorization"] = f"Bearer {TONAPI_KEY}"

    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        while True:
            try:
                mrkt_cards = await fetch_mrkt_real()
                frag_portals_cards = await fetch_fragment_and_portals()
                live_direct = mrkt_cards + frag_portals_cards
                if live_direct:
                    random.shuffle(live_direct)
                    GIFTS_CACHE = live_direct
                    await check_and_send_sniper_alerts(client, GIFTS_CACHE)

                seen_nfts = set()
                raw_nfts = []
                for idx_q, q in enumerate(COLLECTION_QUERIES):
                    c_addr = KNOWN_COLLECTIONS.get(q)
                    if not c_addr:
                        r_s = await safe_get(client, f"{TON_API}accounts/search", params={"name": q}, delay=1.15)
                        if r_s and r_s.status_code == 200:
                            for acc in r_s.json().get("addresses", []):
                                addr = acc.get("address")
                                nm = (acc.get("name") or "").lower()
                                if addr and q.lower()[:6] in nm:
                                    c_addr = addr
                                    KNOWN_COLLECTIONS[q] = addr
                                    break
                    if not c_addr:
                        continue

                    for offset in (0, 500):
                        r_items = await safe_get(
                            client,
                            f"{TON_API}nfts/collections/{c_addr}/items",
                            params={"limit": 500, "offset": offset},
                            delay=1.15
                        )
                        if r_items and r_items.status_code == 200:
                            batch = r_items.json().get("nft_items", [])
                            if not batch:
                                break
                            for nft in batch:
                                if nft.get("address") not in seen_nfts and is_telegram_gift(nft):
                                    seen_nfts.add(nft.get("address"))
                                    raw_nfts.append(nft)
                            if len(batch) < 500:
                                break

                    if len(raw_nfts) >= 10 and (idx_q + 1) % 2 == 0:
                        onchain_cards = collect_onchain_cards(raw_nfts)
                        merged = live_direct + onchain_cards
                        if merged:
                            random.shuffle(merged)
                            GIFTS_CACHE = merged

                onchain_cards = collect_onchain_cards(raw_nfts)
                merged = live_direct + onchain_cards
                if merged:
                    random.shuffle(merged)
                    GIFTS_CACHE = merged
                    print(f"[LIVE] Всего реальных лотов: {len(GIFTS_CACHE)} (MRKT: {len(mrkt_cards)}, Frag/Portals: {len(frag_portals_cards)}, Getgems: {len(onchain_cards)})", flush=True)
                    await check_and_send_sniper_alerts(client, GIFTS_CACHE)

            except Exception as e:
                print(f"[LOOP_ERROR] {e}", flush=True)

            await asyncio.sleep(50)

@asynccontextmanager
async def lifespan(app: FastAPI):
    t1 = asyncio.create_task(parse_all_collections_loop())
    t2 = asyncio.create_task(bot_polling_loop())
    yield
    t1.cancel()
    t2.cancel()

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
        "gifts_count": len(GIFTS_CACHE),
        "active_alerts": len(USER_ALERTS)
    }

@app.get("/api/gifts")
async def get_gifts():
    return {"items": GIFTS_CACHE}

@app.get("/api/check_sub")
async def check_subscription(user_id: int):
    async with httpx.AsyncClient(timeout=10.0) as client:
        is_sub = await check_user_subscribed(client, user_id)
        return {"subscribed": is_sub}

@app.post("/api/alerts/sync")
async def sync_alerts(request: Request):
    body = await request.json()
    chat_id = body.get("chat_id")
    user_list = body.get("alerts", [])
    if chat_id:
        global USER_ALERTS
        USER_ALERTS = [a for a in USER_ALERTS if a.get("chat_id") != chat_id]
        for a in user_list:
            USER_ALERTS.append({**a, "chat_id": chat_id})
    return {"ok": True}
@app.get("/api/debug_markets")
async def debug_markets():
    out = {}
    # 1. Проверяем MRKT
    try:
        app_o = "https" + "://" + "cdn.tgmrkt" + ".io"
        api_b = "https" + "://" + "api.tgmrkt" + ".io"
        init_d = await open_telegram_miniapp("mrkt", app_o + "/")
        out["mrkt_init"] = bool(init_d)
        if init_d:
            async with AsyncSession(impersonate="chrome131", timeout=15.0) as s:
                ar = await s.post(f"{api_b}/api/v1/auth", json={"data": init_d}, headers={"Origin": app_o, "Referer": app_o + "/"})
                out["mrkt_auth"] = f"{ar.status_code}: {ar.text[:150]}"
                if ar.status_code == 200:
                    tk = ar.json().get("token") or ar.json().get("accessToken") or ""
                    lr = await s.post(f"{api_b}/api/v1/gifts/saling", json={"count": 10, "offset": 0}, headers={"Authorization": f"Bearer {tk}", "Origin": app_o})
                    out["mrkt_list"] = f"{lr.status_code}: {lr.text[:200]}"
    except Exception as e:
        out["mrkt_err"] = str(e)

    # 2. Проверяем Portals
    try:
        p_o = "https" + "://" + "portal-market" + ".com"
        p_init = await open_telegram_miniapp("portals", p_o + "/")
        out["portals_init"] = bool(p_init)
        if p_init:
            prx = {"http": PROXY_URL, "https": PROXY_URL} if PROXY_URL else None
            async with AsyncSession(impersonate="chrome131", timeout=15.0, proxies=prx) as s:
                pr = await s.get(f"{p_o}/api/nfts/search", params={"offset": 0, "limit": 10}, headers={"Authorization": f"tma {p_init}", "Origin": p_o})
                out["portals_list"] = f"{pr.status_code}: {pr.text[:200]}"
    except Exception as e:
        out["portals_err"] = str(e)

    return out
