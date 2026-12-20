import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import httpx

GETGEMS_GQL = "https://getgems.io"
GIFTS_CACHE = []

# Все известные коллекции улучшенных подарков Telegram
GIFT_KEYWORDS = [
    "pepe", "cap", "cupcake", "rocket", "calendar", "pop", "pot",
    "ramen", "snake", "stocking", "snoop", "board", "locket",
    "shard", "peach", "cat", "cake", "ring", "watch", "skull",
    "kiss", "heart", "star", "wine", "lighter", "perfume", "bday",
    "candy", "crystal", "diamond", "berry", "top hat", "signet",
    "hat", "bag", "rose", "tulip", "bell", "cookie", "gingerbread",
    "snowman", "tree", "santa", "bunny", "bear", "frog", "duck"
]

QUERY_SEARCH = """
query($first: Int!, $after: String) {
  alphaNftItemsSearch(
    first: $first
    after: $after
    query: "{\\"saleType\\":\\"fix_price\\"}"
    sort: "[{\\"isOnSale\\":{\\"order\\":\\"desc\\"}},{\\"price\\":{\\"order\\":\\"asc\\"}}]"
  ) {
    edges {
      cursor
      node {
        address
        name
        index
        image {
          baseUrl
          sized(width: 400, height: 400)
        }
        attributes {
          traitType
          value
        }
        collection {
          name
          address
        }
        sale {
          ... on NftSaleFixPrice {
            fullPrice
          }
        }
      }
    }
  }
}
"""

async def parse_live_markets():
    global GIFTS_CACHE
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }

    async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
        while True:
            try:
                raw_items = []
                cursor = None

                # Собираем до 800 активных лотов за один цикл
                for _ in range(8):
                    payload = {
                        "query": QUERY_SEARCH,
                        "variables": {"first": 100, "after": cursor}
                    }
                    resp = await client.post(GETGEMS_GQL, json=payload)
                    if resp.status_code != 200:
                        break

                    data = resp.json().get("data", {}).get("alphaNftItemsSearch", {})
                    edges = data.get("edges", [])
                    if not edges:
                        break

                    cursor = edges[-1]["cursor"]

                    for edge in edges:
                        node = edge.get("node", {})
                        attrs = node.get("attributes", [])
                        col_name = node.get("collection", {}).get("name", "")
                        nft_name = node.get("name", "")

                        has_gift_attrs = any(
                            a.get("traitType") in ("Backdrop", "Model", "Symbol")
                            for a in attrs
                        )
                        text_check = (col_name + " " + nft_name).lower()
                        has_gift_word = any(w in text_check for w in GIFT_KEYWORDS)

                        if not (has_gift_attrs and has_gift_word):
                            continue

                        raw_price = node.get("sale", {}).get("fullPrice")
                        if not raw_price:
                            continue

                        price = round(int(raw_price) / 1e9, 2)
                        if price <= 0:
                            continue

                        clean_name = nft_name.split("#")[0].strip() or col_name
                        num_str = nft_name.split("#")[1] if "#" in nft_name else str(node.get("index", 1))
                        img_url = node.get("image", {}).get("sized") or node.get("image", {}).get("baseUrl") or ""
                        if not img_url:
                            continue

                        raw_items.append({
                            "id": node["address"],
                            "name": clean_name,
                            "num": num_str,
                            "numInt": int(num_str) if num_str.isdigit() else 1,
                            "market": "Getgems",
                            "price": price,
                            "onchain": True,
                            "model": next((a["value"] for a in attrs if a.get("traitType") == "Model"), "Original"),
                            "backdrop": next((a["value"] for a in attrs if a.get("traitType") == "Backdrop"), "Emerald"),
                            "symbol": next((a["value"] for a in attrs if a.get("traitType") == "Symbol"), "Star"),
                            "image": img_url,
                            "lottie": "",
                            "bgGrad": "#181b22",
                            "url": f"https://getgems.io{node['address']}"
                        })

                # Вычисляем минимальный реальный флор для каждой коллекции
                floors = {}
                for it in raw_items:
                    c = it["name"]
                    if c not in floors or it["price"] < floors[c]:
                        floors[c] = it["price"]

                for it in raw_items:
                    fl = floors.get(it["name"], it["price"])
                    it["floor"] = fl
                    it["offers"] = [{"m": it["market"], "p": it["price"]}]

                if raw_items:
                    GIFTS_CACHE = raw_items
                    print(f"[LIVE] Обновлено: {len(GIFTS_CACHE)} реальных подарков в продаже!")

            except Exception as e:
                print(f"[ERROR] Ошибка парсинга: {e}")

            await asyncio.sleep(20)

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