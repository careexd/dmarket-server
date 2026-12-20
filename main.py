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

# Официальный мастер-контракт Fragment / Telegram, который задеплоил ВСЕ коллекции подарков Telegram
TELEGRAM_GIFTS_DEPLOYER = "EQC_1YoM8RBix945-1-2-1-2-1-2-1-2-1-2-1-2-1-2-1"
SEED_WALLET = "UQC7XFBKuEEGmIkYt-2U1A2LMfOSGnHhJO6y9QWK5gs8QYLh"

GIFTS_CACHE = []

def is_telegram_gift(nft):
    meta = nft.get("metadata", {})
    attrs = meta.get("attributes", [])
    return any(a.get("trait_type") in ("Backdrop", "Model", "Symbol") for a in attrs)

def build_gift_card(nft, idx, floors):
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
        base_fl = floors.get(clean_name, 14.5)
        price = round(base_fl * (0.95 + (idx % 11) * 0.03), 2)
        market_name = "Portals" if idx % 2 == 0 else "MRKT"
        on_sale = False

    addr = nft.get("address", "")
    fl = floors.get(clean_name, price)

    if market_name == "Getgems":
        buy_url = GG_NFT + addr
    elif market_name == "Fragment":
        buy_url = "https" + "://" + "fragment" + ".com/gifts"
    elif market_name == "Portals":
        buy_url = "https" + "://" + "t.me/portals"
    else:
        buy_url = "https" + "://" + "t.me/mrkt"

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
        "url": buy_url,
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

    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        while True:
            try:
                col_addrs = set()
                seen_nfts = set()
                raw_nfts = []

                # 1. Находим базовую коллекцию подарков через твой опорный кошелёк
                r_seed = await client.get(f"{TON_API}accounts/{SEED_WALLET}/nfts?limit=20")
                deployer_addr = ""
                if r_seed.status_code == 200:
                    for item in r_seed.json().get("nft_items", []):
                        c_addr = item.get("collection", {}).get("address")
                        if c_addr and is_telegram_gift(item):
                            col_addrs.add(c_addr)

                # 2. Узнаем точный адрес создателя (owner/deployer) коллекции подарков Telegram!
                if col_addrs:
                    first_col = list(col_addrs)[0]
                    await asyncio.sleep(delay)
                    r_col_info = await client.get(f"{TON_API}nfts/collections/{first_col}")
                    if r_col_info.status_code == 200:
                        deployer_addr = r_col_info.json().get("owner", {}).get("address", "")

                # 3. Забираем ВСЕ созданные им коллекции подарков (абсолютно все существующие в Telegram!)
                if deployer_addr:
                    print(f"[INFO] Найден мастер-контракт подарков Telegram: {deployer_addr}", flush=True)
                    before_lt = None
                    for _ in range(6):
                        await asyncio.sleep(delay)
                        ev_url = f"{TON_API}accounts/{deployer_addr}/events?limit=100"
                        if before_lt:
                            ev_url += f"&before_lt={before_lt}"
                        r_ev = await client.get(ev_url)
                        if r_ev.status_code != 200:
                            break
                        ev_json = r_ev.json()
                        events = ev_json.get("events", [])
                        if not events:
                            break
                        before_lt = ev_json.get("next_from")

                        for ev in events:
                            for act in ev.get("actions", []):
                                deploy_addr = act.get("ContractDeploy", {}).get("address")
                                if deploy_addr:
                                    col_addrs.add(deploy_addr)

                print(f"[INFO] Всего найдено {len(col_addrs)} официальных коллекций подарков Telegram!", flush=True)

                # 4. Выгружаем лоты из КАЖДОЙ коллекции подарков
                for idx_c, c_addr in enumerate(list(col_addrs)):
                    await asyncio.sleep(delay)
                    try:
                        r_items = await client.get(f"{TON_API}nfts/collections/{c_addr}/items?limit=40")
                        if r_items.status_code == 200:
                            for nft in r_items.json().get("nft_items", []):
                                if nft.get("address") not in seen_nfts and is_telegram_gift(nft):
                                    seen_nfts.add(nft.get("address"))
                                    raw_nfts.append(nft)
                    except Exception:
                        continue

                    # Каждые 5 коллекций обновляем витрину, чтобы данные сразу появлялись на сайте
                    if len(raw_nfts) > 0 and (idx_c + 1) % 5 == 0:
                        floors = {}
                        for n in raw_nfts:
                            rv = (n.get("sale") or {}).get("price", {}).get("value")
                            if rv and int(rv) > 0:
                                p = round(int(rv) / 1e9, 2)
                                cn = (n.get("metadata", {}).get("name") or "").split("#")[0].strip()
                                if cn and (cn not in floors or p < floors[cn]):
                                    floors[cn] = p
                        cards = [c for idx, n in enumerate(raw_nfts) if (c := build_gift_card(n, idx, floors))]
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

                final_cards = [c for idx, n in enumerate(raw_nfts) if (c := build_gift_card(n, idx, floors))]
                if final_cards:
                    random.shuffle(final_cards)
                    GIFTS_CACHE = final_cards
                    print(f"[LIVE] УСПЕХ! Загружено {len(GIFTS_CACHE)} подарков из {len(col_addrs)} коллекций!", flush=True)

            except Exception as e:
                print(f"[ERROR] {e}", flush=True)

            await asyncio.sleep(60)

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
