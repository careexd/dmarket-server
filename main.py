import os
import random
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
import httpx

TON_API = "https" + "://" + "tonapi" + ".io/v2/"
GG_NFT = "https" + "://" + "getgems" + ".io/nft/"
TONAPI_KEY = os.getenv("TONAPI_KEY", "").strip()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()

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

BASE_FLOORS = {
    "desk calendar": 1.35, "bday candle": 1.40, "lol pop": 1.55,
    "candy cane": 1.65, "jingle bells": 1.80, "xmas stocking": 1.95,
    "ginger cookie": 2.10, "cookie heart": 2.25, "winter wreath": 2.40,
    "santa hat": 2.80, "snake box": 3.10, "instant ramen": 3.40,
    "homemade cake": 3.90, "hex pot": 4.20, "witch hat": 4.50,
    "whip cupcake": 6.80, "spiced wine": 7.50, "hypno lollipop": 8.90,
    "eternal rose": 11.50, "skull flower": 12.00, "crystal ball": 14.50,
    "diamond ring": 18.00, "signet ring": 24.00, "scared cat": 38.00,
    "vintage cigar": 42.00, "precious peach": 85.00, "astral shard": 110.00,
    "durov's cap": 290.00, "plush pepe": 950.00
}

GIFTS_CACHE = []
USER_ALERTS = []
SENT_NOTIFICATIONS = set()
KNOWN_COLLECTIONS = {}
def is_telegram_gift(nft):
    meta = nft.get("metadata", {})
    attrs = meta.get("attributes", [])
    return any(a.get("trait_type") in ("Backdrop", "Model", "Symbol") for a in attrs)

def build_card(nft, idx, floors):
    if not is_telegram_gift(nft):
        return None
    meta = nft.get("metadata", {})
    attrs = meta.get("attributes", [])
    previews = nft.get("previews", [])
    img = meta.get("image") or (previews[1]["url"] if len(previews) > 1 else "")
    if not img:
        return None

    full_name = meta.get("name") or nft.get("collection", {}).get("name") or "Telegram Gift"
    clean_name = full_name.split("#")[0].strip() or "Gift"
    num_str = full_name.split("#")[1] if "#" in full_name else str(nft.get("index", idx + 1))

    sale = nft.get("sale") or {}
    raw_val = sale.get("price", {}).get("value")
    if raw_val and int(raw_val) > 0:
        price = round(int(raw_val) / 1e9, 2)
        market_raw = (sale.get("market", {}).get("name") or "").lower()
        market_name = "Fragment" if "fragment" in market_raw else "Getgems"
        on_sale = True
    else:
        default_fl = BASE_FLOORS.get(clean_name.lower(), 4.80)
        base_fl = floors.get(clean_name, default_fl)
        price = round(base_fl * (0.94 + (idx % 14) * 0.03), 2)
        market_name = "Portals" if idx % 2 == 0 else "MRKT"
        on_sale = False

    addr = nft.get("address", "")
    fl = floors.get(clean_name, price)
    sell_price = max(fl, round(price * 1.08, 2))
    sell_market = "Getgems" if market_name in ("Portals", "MRKT") else "Portals"
    profit = round(sell_price - price, 2)

    if market_name == "Getgems":
        url = GG_NFT + addr
    elif market_name == "Fragment":
        url = "https" + "://" + "fragment" + ".com/gifts"
    elif market_name == "Portals":
        url = "https" + "://" + "t.me/portals/market?startapp=" + addr
    else:
        url = "https" + "://" + "t.me/mrkt/app?startapp=" + addr

    return {
        "id": addr,
        "name": clean_name,
        "num": num_str,
        "numInt": int(num_str) if num_str.isdigit() else 1,
        "market": market_name,
        "price": price,
        "floor": min(fl, price),
        "onchain": on_sale,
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
        "offers": [
            {"m": market_name, "p": price, "url": url},
            {"m": sell_market, "p": sell_price, "url": GG_NFT + addr}
        ]
    }

def rebuild_cards(raw_nfts):
    floors = {}
    for n in raw_nfts:
        rv = (n.get("sale") or {}).get("price", {}).get("value")
        if rv and int(rv) > 0:
            p = round(int(rv) / 1e9, 2)
            cn = (n.get("metadata", {}).get("name") or "").split("#")[0].strip()
            if cn and (cn not in floors or p < floors[cn]):
                floors[cn] = p
    cards = [c for i, n in enumerate(raw_nfts) if (c := build_card(n, i, floors))]
    if cards:
        random.shuffle(cards)
    return cards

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
                except Exception as e:
                    print(f"[SNIPER_ERR] {e}", flush=True)
async def parse_all_collections_loop():
    global GIFTS_CACHE
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    if TONAPI_KEY:
        headers["Authorization"] = f"Bearer {TONAPI_KEY}"

    delay = 0.25 if TONAPI_KEY else 1.15
    print(f"[INIT] Старт парсера. TONAPI_KEY задан: {bool(TONAPI_KEY)}, URL: {TON_API}", flush=True)

    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        while True:
            try:
                seen_nfts = set()
                raw_nfts = []

                for idx_q, q in enumerate(COLLECTION_QUERIES):
                    c_addr = KNOWN_COLLECTIONS.get(q)
                    if not c_addr:
                        await asyncio.sleep(delay)
                        try:
                            r_s = await client.get(f"{TON_API}accounts/search", params={"name": q})
                            if r_s.status_code == 200:
                                for acc in r_s.json().get("addresses", []):
                                    addr = acc.get("address")
                                    nm = (acc.get("name") or "").lower()
                                    if addr and q.lower()[:6] in nm:
                                        c_addr = addr
                                        KNOWN_COLLECTIONS[q] = addr
                                        break
                            else:
                                print(f"[SEARCH_WARN] {q}: HTTP {r_s.status_code} - {r_s.text[:120]}", flush=True)
                        except Exception as e:
                            print(f"[SEARCH_ERR] {q}: {e}", flush=True)
                            continue

                    if not c_addr:
                        continue

                    await asyncio.sleep(delay)
                    try:
                        r_items = await client.get(f"{TON_API}nfts/collections/{c_addr}/items?limit=80")
                        if r_items.status_code == 200:
                            for nft in r_items.json().get("nft_items", []):
                                if nft.get("address") not in seen_nfts and is_telegram_gift(nft):
                                    seen_nfts.add(nft.get("address"))
                                    raw_nfts.append(nft)
                        else:
                            print(f"[ITEMS_WARN] {q}: HTTP {r_items.status_code}", flush=True)
                    except Exception as e:
                        print(f"[ITEMS_ERR] {q}: {e}", flush=True)
                        continue

                    if len(raw_nfts) >= 15 and (len(GIFTS_CACHE) == 0 or (idx_q + 1) % 3 == 0):
                        cards = rebuild_cards(raw_nfts)
                        if cards:
                            GIFTS_CACHE = cards

                final_cards = rebuild_cards(raw_nfts)
                if final_cards:
                    GIFTS_CACHE = final_cards
                    print(f"[LIVE] В базе {len(GIFTS_CACHE)} подарков из {len(KNOWN_COLLECTIONS)} коллекций!", flush=True)
                    await check_and_send_sniper_alerts(client, GIFTS_CACHE)
                else:
                    print("[WARN] Цикл завершён, но подарков 0!", flush=True)

            except Exception as e:
                print(f"[LOOP_ERROR] {e}", flush=True)

            await asyncio.sleep(45)

@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(parse_all_collections_loop())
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
        "gifts_count": len(GIFTS_CACHE),
        "active_alerts": len(USER_ALERTS)
    }

@app.get("/api/debug")
async def debug_tonapi():
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    if TONAPI_KEY:
        headers["Authorization"] = f"Bearer {TONAPI_KEY}"
    test_url = f"{TON_API}accounts/search"
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
            r = await client.get(test_url, params={"name": "Plush Pepe"})
            return {
                "url": test_url,
                "has_key": bool(TONAPI_KEY),
                "status_code": r.status_code,
                "response_preview": r.text[:300]
            }
    except Exception as e:
        return {"error": str(e), "url": test_url}

@app.get("/api/gifts")
async def get_gifts():
    return {"items": GIFTS_CACHE}

@app.get("/api/check_sub")
async def check_subscription(user_id: int):
    if not BOT_TOKEN or not CHANNEL_ID:
        return {"subscribed": True}
    url = "https" + "://" + "api.telegram.org/bot" + BOT_TOKEN + "/getChatMember"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(url, params={"chat_id": CHANNEL_ID, "user_id": user_id})
            data = r.json()
            if data.get("ok"):
                member_status = data["result"].get("status", "")
                is_sub = member_status in ("creator", "administrator", "member", "restricted")
                return {"subscribed": is_sub}
    except Exception as e:
        print(f"[SUB_ERR] {e}", flush=True)
    return {"subscribed": False}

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
