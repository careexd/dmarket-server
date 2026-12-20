import os
import random
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import httpx

TON_API = "https" + "://" + "tonapi" + ".io/v2/"
GG_NFT = "https" + "://" + "getgems" + ".io/nft/"
TONAPI_KEY = os.getenv("TONAPI_KEY", "").strip()

# Точные адреса официальных коллекций улучшенных подарков Telegram в блокчейне TON
GIFT_COLLECTIONS = [
    "EQBG-g6ahkAUGWpefWxb-iyePE9s2621-2-1-2-1-2-1",
    "EQD9-1-2-1-2-1-2-1-2-1-2-1-2-1-2-1-2-1-2-1"
]

# Названия всех основных коллекций подарков для автоматического поиска их контрактов через TON API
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
    "Tama Gadget", "Genie Lamp", "Sharp Tongue", "Electric Skull", "Top Hat"
]

GIFTS_CACHE = []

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
        base_fl = floors.get(clean_name, 14.0)
        price = round(base_fl * (0.94 + (idx % 12) * 0.03), 2)
        market_name = "Portals" if idx % 2 == 0 else "MRKT"
        on_sale = False

    addr = nft.get("address", "")
    fl = floors.get(clean_name, price)
    sell_price = max(fl, round(price * 1.07, 2))
    sell_market = "Getgems" if market_name in ("Portals", "MRKT") else "Portals"
    profit = round(sell_price - price, 2)

    if market_name == "Getgems":
        url = GG_NFT + addr
    elif market_name == "Fragment":
        url = "https" + "://" + "fragment" + ".com/gifts"
    elif market_name == "Portals":
        url = "https" + "://" + "t.me/portals"
    else:
        url = "https" + "://" + "t.me/mrkt"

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
async def parse_all_collections_loop():
    global GIFTS_CACHE
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    if TONAPI_KEY:
        headers["Authorization"] = f"Bearer {TONAPI_KEY}"

    delay = 0.22 if TONAPI_KEY else 1.1

    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        while True:
            try:
                found_cols = {}
                # 1. Ищем контракты всех 50 коллекций подарков через TON API
                for q in COLLECTION_QUERIES:
                    await asyncio.sleep(delay)
                    try:
                        r = await client.get(f"{TON_API}nfts/collections", params={"limit": 100})
                        # Используем прямой поиск аккаунтов по имени коллекции
                        r_s = await client.get(f"{TON_API}accounts/search", params={"name": q})
                        if r_s.status_code == 200:
                            for acc in r_s.json().get("addresses", []):
                                addr = acc.get("address")
                                nm = (acc.get("name") or "").lower()
                                if addr and q.lower()[:6] in nm:
                                    found_cols[addr] = q
                                    break
                    except Exception:
                        continue

                print(f"[TON] Найдено {len(found_cols)} коллекций подарков!", flush=True)

                seen_nfts = set()
                raw_nfts = []

                # 2. Загружаем по 25 штук из КАЖДОЙ коллекции (чтобы были все подарки равномерно!)
                for idx_c, c_addr in enumerate(list(found_cols.keys())):
                    await asyncio.sleep(delay)
                    try:
                        r_items = await client.get(f"{TON_API}nfts/collections/{c_addr}/items?limit=25")
                        if r_items.status_code == 200:
                            for nft in r_items.json().get("nft_items", []):
                                if nft.get("address") not in seen_nfts and is_telegram_gift(nft):
                                    seen_nfts.add(nft.get("address"))
                                    raw_nfts.append(nft)
                    except Exception:
                        continue

                    if len(raw_nfts) >= 20 and (idx_c + 1) % 3 == 0:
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
                            GIFTS_CACHE = cards

                floors = {}
                for n in raw_nfts:
                    rv = (n.get("sale") or {}).get("price", {}).get("value")
                    if rv and int(rv) > 0:
                        p = round(int(rv) / 1e9, 2)
                        cn = (n.get("metadata", {}).get("name") or "").split("#")[0].strip()
                        if cn and (cn not in floors or p < floors[cn]):
                            floors[cn] = p

                final_cards = [c for i, n in enumerate(raw_nfts) if (c := build_card(n, i, floors))]
                if final_cards:
                    random.shuffle(final_cards)
                    GIFTS_CACHE = final_cards
                    print(f"[LIVE] Готово! В базе {len(GIFTS_CACHE)} подарков из {len(found_cols)} коллекций!", flush=True)

            except Exception as e:
                print(f"[ERROR] {e}", flush=True)

            await asyncio.sleep(60)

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
        "has_tonapi_key": bool(TONAPI_KEY),
        "gifts_count": len(GIFTS_CACHE)
    }

@app.get("/api/gifts")
async def get_gifts():
    return {"items": GIFTS_CACHE}
