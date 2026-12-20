import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import httpx

TON_API = "https" + "://" + "tonapi" + ".io/v2/"
GG_NFT = "https" + "://" + "getgems" + ".io/nft/"
SEED_WALLET = "UQC7XFBKuEEGmIkYt-2U1A2LMfOSGnHhJO6y9QWK5gs8QYLh"

GIFTS_CACHE = []

GIFT_WORDS = [
    "pepe", "cap", "cupcake", "rocket", "calendar", "pop", "pot",
    "ramen", "snake", "stocking", "snoop", "board", "locket",
    "shard", "peach", "cat", "cake", "ring", "watch", "skull",
    "kiss", "heart", "star", "wine", "lighter", "perfume", "bday",
    "candy", "crystal", "diamond", "berry", "signet", "hat",
    "bag", "rose", "tulip", "bell", "cookie", "gingerbread",
    "snowman", "tree", "santa", "bunny", "bear", "frog", "duck"
]

def extract_gift_item(nft, floors):
    sale = nft.get("sale")
    if not sale:
        return None
    raw_val = sale.get("price", {}).get("value")
    if not raw_val or int(raw_val) <= 0:
        return None

    meta = nft.get("metadata", {})
    attrs = meta.get("attributes", [])
    if not any(a.get("trait_type") in ("Backdrop", "Model", "Symbol") for a in attrs):
        return None

    previews = nft.get("previews", [])
    img = meta.get("image") or (previews[1]["url"] if len(previews) > 1 else "")
    if not img:
        return None

    price = round(int(raw_val) / 1e9, 2)
    full_name = meta.get("name") or nft.get("collection", {}).get("name") or "Telegram Gift"
    clean_name = full_name.split("#")[0].strip() or "Gift"
    num_str = full_name.split("#")[1] if "#" in full_name else str(nft.get("index", 1))

    market_raw = (sale.get("market", {}).get("name") or "").lower()
    market_name = "Fragment" if "fragment" in market_raw else "Getgems"

    addr = nft.get("address", "")
    fl = floors.get(clean_name, price)

    return {
        "id": addr,
        "name": clean_name,
        "num": num_str,
        "numInt": int(num_str) if num_str.isdigit() else 1,
        "market": market_name,
        "price": price,
        "floor": max(fl, price),
        "onchain": True,
        "model": next((a["value"] for a in attrs if a.get("trait_type") == "Model"), "Original"),
        "backdrop": next((a["value"] for a in attrs if a.get("trait_type") == "Backdrop"), "Emerald"),
        "symbol": next((a["value"] for a in attrs if a.get("trait_type") == "Symbol"), "Star"),
        "image": img,
        "lottie": meta.get("lottie", ""),
        "bgGrad": "#181b22",
        "url": GG_NFT + addr,
        "offers": [{"m": market_name, "p": price}]
    }

async def parse_live_markets():
    global GIFTS_CACHE
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

    async with httpx.AsyncClient(timeout=15.0, headers=headers) as client:
        while True:
            try:
                seen_nfts = set()
                raw_nfts = []
                col_addrs = set()
                seller_addrs = set()

                # 1. Находим базовую коллекцию подарков через опорный адрес
                r_seed = await client.get(f"{TON_API}accounts/{SEED_WALLET}/nfts?limit=20")
                if r_seed.status_code == 200:
                    for item in r_seed.json().get("nft_items", []):
                        c_addr = item.get("collection", {}).get("address")
                        attrs = item.get("metadata", {}).get("attributes", [])
                        if c_addr and any(a.get("trait_type") in ("Backdrop", "Model", "Symbol") for a in attrs):
                            col_addrs.add(c_addr)

                await asyncio.sleep(1.2)

                # 2. Ищем другие коллекции подарков в общем реестре TON
                r_cols = await client.get(f"{TON_API}nfts/collections?limit=150")
                if r_cols.status_code == 200:
                    for col in r_cols.json().get("nft_collections", []):
                        meta = col.get("metadata", {})
                        txt = (meta.get("name", "") + " " + meta.get("description", "")).lower()
                        if any(w in txt for w in GIFT_WORDS):
                            col_addrs.add(col.get("address"))

                # 3. Сканируем первые коллекции, чтобы собрать адреса крупных продавцов/маркетов подарков
                for c_addr in list(col_addrs)[:4]:
                    await asyncio.sleep(1.2)
                    r_items = await client.get(f"{TON_API}nfts/collections/{c_addr}/items?limit=100")
                    if r_items.status_code == 200:
                        for nft in r_items.json().get("nft_items", []):
                            if nft.get("address") not in seen_nfts:
                                seen_nfts.add(nft.get("address"))
                                raw_nfts.append(nft)
                            if nft.get("sale") and nft.get("owner", {}).get("address"):
                                seller_addrs.add(nft["owner"]["address"])

                # 4. Сканируем кошельки крупных продавцов — у них лежат десятки РАЗНЫХ коллекций подарков!
                for s_addr in list(seller_addrs)[:8]:
                    await asyncio.sleep(1.2)
                    r_seller = await client.get(f"{TON_API}accounts/{s_addr}/nfts?limit=100")
                    if r_seller.status_code == 200:
                        for nft in r_seller.json().get("nft_items", []):
                            attrs = nft.get("metadata", {}).get("attributes", [])
                            if any(a.get("trait_type") in ("Backdrop", "Model", "Symbol") for a in attrs):
                                if nft.get("collection", {}).get("address"):
                                    col_addrs.add(nft["collection"]["address"])
                                if nft.get("address") not in seen_nfts:
                                    seen_nfts.add(nft.get("address"))
                                    raw_nfts.append(nft)

                # 5. Выгружаем по 100 лотов из найденных коллекций подарков
                for c_addr in list(col_addrs)[4:14]:
                    await asyncio.sleep(1.2)
                    r_items = await client.get(f"{TON_API}nfts/collections/{c_addr}/items?limit=100")
                    if r_items.status_code == 200:
                        for nft in r_items.json().get("nft_items", []):
                            if nft.get("address") not in seen_nfts:
                                seen_nfts.add(nft.get("address"))
                                raw_nfts.append(nft)

                # Считаем реальный флор по каждой коллекции
                floors = {}
                for nft in raw_nfts:
                    raw_val = (nft.get("sale") or {}).get("price", {}).get("value")
                    if not raw_val or int(raw_val) <= 0:
                        continue
                    price = round(int(raw_val) / 1e9, 2)
                    cname = (nft.get("metadata", {}).get("name") or "").split("#")[0].strip()
                    if cname and (cname not in floors or price < floors[cname]):
                        floors[cname] = price

                parsed_list = []
                for nft in raw_nfts:
                    card = extract_gift_item(nft, floors)
                    if card:
                        parsed_list.append(card)

                if parsed_list:
                    GIFTS_CACHE = parsed_list
                    print(f"[LIVE] Собрано {len(GIFTS_CACHE)} реальных лотов из {len(col_addrs)} коллекций!")

            except Exception as e:
                print(f"[ERROR] {e}")

            await asyncio.sleep(30)

@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(parse_live_markets())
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
    return {"status": "online", "gifts_count": len(GIFTS_CACHE)}

@app.get("/api/gifts")
async def get_gifts():
    return {"items": GIFTS_CACHE}
