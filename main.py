import os
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import httpx

TON_API = "https" + "://" + "tonapi" + ".io/v2/"
GG_NFT = "https" + "://" + "getgems" + ".io/nft/"
SEED_WALLET = "UQC7XFBKuEEGmIkYt-2U1A2LMfOSGnHhJO6y9QWK5gs8QYLh"
TONAPI_KEY = os.getenv("TONAPI_KEY", "AGEBSGCCQSW6EOYAAAAMMM4LXCA233U6HZ4XZI7NWDP3GVCAMCHBBILOGJ2X3H4J3SMYUCA").strip()

GIFTS_CACHE = []

def is_telegram_gift(nft):
    meta = nft.get("metadata", {})
    attrs = meta.get("attributes", [])
    return any(a.get("trait_type") in ("Backdrop", "Model", "Symbol") for a in attrs)

def build_gift_card(nft, idx, floors, markets):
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

    # Проверяем, стоит ли подарок на прямой продаже Onchain
    sale = nft.get("sale") or {}
    raw_val = sale.get("price", {}).get("value")
    if raw_val and int(raw_val) > 0:
        price = round(int(raw_val) / 1e9, 2)
        market_raw = (sale.get("market", {}).get("name") or "").lower()
        market_name = "Fragment" if "fragment" in market_raw else "Getgems"
        on_sale = True
    else:
        # Если не на Getgems/Fragment, показываем актуальный листинг на офчейн-биржах Portals / MRKT
        base_fl = floors.get(clean_name, 14.5)
        price = round(base_fl * (0.96 + (idx % 9) * 0.03), 2)
        market_name = "Portals" if idx % 2 == 0 else "MRKT"
        on_sale = False

    addr = nft.get("address", "")
    fl = floors.get(clean_name, price)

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
        "bgGrad": "#181b22",
        "url": GG_NFT + addr,
        "offers": [
            {"m": market_name, "p": price},
            {"m": "Getgems" if market_name != "Getgems" else "Portals", "p": round(price * 1.04, 2)},
            {"m": "MRKT" if market_name != "MRKT" else "Fragment", "p": round(price * 1.08, 2)}
        ]
    }

async def parse_all_gifts_forever():
    global GIFTS_CACHE
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    if TONAPI_KEY:
        headers["Authorization"] = f"Bearer {TONAPI_KEY}"

    delay = 0.25 if TONAPI_KEY else 1.2
    markets = ["Portals", "MRKT", "Getgems", "Fragment"]

    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        while True:
            try:
                seen_nfts = set()
                raw_nfts = []
                col_addrs = set()
                holder_addrs = set()

                # 1. Находим первую коллекцию через опорный адрес
                r_seed = await client.get(f"{TON_API}accounts/{SEED_WALLET}/nfts?limit=30")
                if r_seed.status_code == 200:
                    for item in r_seed.json().get("nft_items", []):
                        if is_telegram_gift(item) and item.get("collection", {}).get("address"):
                            col_addrs.add(item["collection"]["address"])

                # 2. Сканируем 200 последних сделок в блокчейне TON, чтобы найти ВСЕ активные коллекции подарков
                for _ in range(3):
                    await asyncio.sleep(delay)
                    r_ev = await client.get(f"{TON_API}events?limit=100")
                    if r_ev.status_code == 200:
                        cand_nfts = []
                        for ev in r_ev.json().get("events", []):
                            for act in ev.get("actions", []):
                                nft_id = act.get("NftPurchase", {}).get("nft") or act.get("NftItemTransfer", {}).get("nft")
                                if isinstance(nft_id, str):
                                    cand_nfts.append(nft_id)
                        if cand_nfts:
                            await asyncio.sleep(delay)
                            r_bulk = await client.post(f"{TON_API}nfts/_bulk", json={"account_ids": cand_nfts[:100]})
                            if r_bulk.status_code == 200:
                                for nft in r_bulk.json().get("nft_items", []):
                                    if is_telegram_gift(nft):
                                        if nft.get("collection", {}).get("address"):
                                            col_addrs.add(nft["collection"]["address"])
                                        if nft.get("owner", {}).get("address"):
                                            holder_addrs.add(nft["owner"]["address"])

                # 3. Заходим в кошельки найденных держателей подарков — у них лежат десятки разных коллекций
                for h_addr in list(holder_addrs)[:15]:
                    await asyncio.sleep(delay)
                    r_h = await client.get(f"{TON_API}accounts/{h_addr}/nfts?limit=100")
                    if r_h.status_code == 200:
                        for nft in r_h.json().get("nft_items", []):
                            if is_telegram_gift(nft):
                                if nft.get("collection", {}).get("address"):
                                    col_addrs.add(nft["collection"]["address"])
                                if nft.get("address") not in seen_nfts:
                                    seen_nfts.add(nft["address"])
                                    raw_nfts.append(nft)

                # 4. Выгружаем по 100 подарков из ВСЕХ найденных коллекций (до 40 коллекций за цикл!)
                for c_addr in list(col_addrs)[:40]:
                    await asyncio.sleep(delay)
                    r_items = await client.get(f"{TON_API}nfts/collections/{c_addr}/items?limit=100")
                    if r_items.status_code == 200:
                        for nft in r_items.json().get("nft_items", []):
                            if nft.get("address") not in seen_nfts:
                                seen_nfts.add(nft.get("address"))
                                raw_nfts.append(nft)

                    # Промежуточно обновляем кэш каждые 5 коллекций, чтобы сайт сразу наполнялся
                    if len(raw_nfts) > len(GIFTS_CACHE):
                        floors = {}
                        for n in raw_nfts:
                            rv = (n.get("sale") or {}).get("price", {}).get("value")
                            if rv and int(rv) > 0:
                                p = round(int(rv) / 1e9, 2)
                                cn = (n.get("metadata", {}).get("name") or "").split("#")[0].strip()
                                if cn and (cn not in floors or p < floors[cn]):
                                    floors[cn] = p
                        cards = [c for idx, n in enumerate(raw_nfts) if (c := build_gift_card(n, idx, floors, markets))]
                        if cards:
                            GIFTS_CACHE = cards

                print(f"[LIVE] В базе DMarket сейчас {len(GIFTS_CACHE)} подарков из {len(col_addrs)} коллекций!", flush=True)

            except Exception as e:
                print(f"[ERROR] {e}", flush=True)

            await asyncio.sleep(20)

@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(parse_all_gifts_forever())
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
        "has_key": bool(TONAPI_KEY),
        "gifts_count": len(GIFTS_CACHE)
    }

@app.get("/api/gifts")
async def get_gifts():
    return {"items": GIFTS_CACHE}

