import json
import logging
import os
import re
import sqlite3
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote_plus, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)
DB = os.getenv("PRICE_DB_PATH", "prices.db")
HEADERS = {"User-Agent": "FirsatAvcisi/1.0 (product-feed reader)"}
SEARCHES = [
    ("Trendyol", "https://www.trendyol.com/sr?q={q}"),
    ("Hepsiburada", "https://www.hepsiburada.com/ara?q={q}"),
    ("n11", "https://www.n11.com/arama?q={q}"),
]
TERMS = {
    "giyim": ["erkek mont", "erkek sweatshirt", "erkek pantolon", "erkek gomlek"],
    "ayakkabi": ["erkek spor ayakkabi", "erkek bot"],
    "parfum": ["erkek parfum"],
    "saat": ["erkek kol saati"],
    "bakim": ["erkek bakim seti", "erkek tiras makinesi"],
    "aksesuar": ["erkek cuzdan", "erkek kemer", "erkek canta"],
}


def price(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        n = float(value)
    else:
        raw = re.sub(r"[^0-9,.]", "", str(value))
        if "," in raw and "." in raw:
            # Turkish thousands + decimal, e.g. 1.299,90
            if raw.rfind(",") > raw.rfind("."):
                raw = raw.replace(".", "").replace(",", ".")
            else:
                raw = raw.replace(",", "")
        elif "," in raw:
            raw = raw.replace(".", "").replace(",", ".")
        elif "." in raw:
            tail = raw.rsplit(".", 1)[-1]
            if len(tail) != 2:
                raw = raw.replace(".", "")
        try:
            n = float(raw)
        except ValueError:
            return None
    return n if n > 0 else None


def nodes(value):
    if isinstance(value, dict):
        yield value
        for v in value.values():
            yield from nodes(v)
    elif isinstance(value, list):
        for v in value:
            yield from nodes(v)


def extract(html, store, base):
    soup = BeautifulSoup(html, "html.parser")
    result = []
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or script.get_text())
        except (ValueError, TypeError):
            continue
        for obj in nodes(data):
            kind = obj.get("@type", [])
            if isinstance(kind, str):
                kind = [kind]
            if "Product" not in kind:
                continue
            offers = obj.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            if isinstance(offers, dict) and offers.get("@type") == "AggregateOffer":
                offers = offers.get("offers") or offers
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
            if not isinstance(offers, dict):
                continue
            amount = price(offers.get("price") or offers.get("lowPrice"))
            title = obj.get("name")
            if not amount or not title:
                continue
            link = obj.get("url") or offers.get("url") or base
            old = price(offers.get("highPrice")) or price(obj.get("price"))
            result.append({
                "title": str(title)[:160], "price": amount,
                "old": old if old and old > amount else None,
                "url": urljoin(base, str(link)), "store": store,
            })
    return result


def _tag_text(element, names):
    wanted = {name.lower() for name in names}
    for child in element.iter():
        tag = child.tag.rsplit("}", 1)[-1].lower()
        if tag in wanted and child.text:
            return child.text.strip()
    return None


def parse_product_feed(xml_text, source_name, base_url):
    """Read a merchant-approved RSS/Atom or Google Merchant XML product feed."""
    root = ET.fromstring(xml_text)
    products = []
    for item in root.iter():
        tag = item.tag.rsplit("}", 1)[-1].lower()
        if tag not in ("item", "entry"):
            continue
        title = _tag_text(item, ("title",))
        link = _tag_text(item, ("link", "link"))
        if not link:
            for child in item:
                if child.tag.rsplit("}", 1)[-1].lower() == "link":
                    link = child.attrib.get("href")
                    if link:
                        break
        sale = price(_tag_text(item, ("sale_price", "saleprice", "current_price")))
        regular = price(_tag_text(item, ("regular_price", "compare_at_price", "original_price", "list_price", "price")))
        current = sale or regular
        old = regular if sale and regular and regular > sale else price(_tag_text(item, ("old_price",)))
        if not title or not current or not link:
            continue
        products.append({
            "title": title[:160], "price": current,
            "old": old if old and old > current else None,
            "url": urljoin(base_url, link), "store": source_name,
        })
    return products


def feed_urls():
    return [u.strip() for u in os.getenv("PRODUCT_FEED_URLS", "").split(",") if u.strip()]


def fetch_approved_feeds():
    found, statuses = [], []
    session = requests.Session()
    session.headers.update(HEADERS)
    for url in feed_urls():
        try:
            response = session.get(url, timeout=20)
            statuses.append({"source": url, "status": response.status_code})
            if response.status_code != 200:
                continue
            name = response.headers.get("X-Feed-Name") or url.split("/")[2]
            try:
                found.extend(parse_product_feed(response.text, name, response.url))
            except ET.ParseError:
                log.warning("Feed XML okunamadi: %s", url)
        except requests.RequestException as exc:
            statuses.append({"source": url, "status": "connection_error"})
            log.warning("Feed erisim hatasi %s: %s", url, exc)
    return found, statuses



MAVIAPI_BASE = "https://api.maviapi.com/v1/sites"
MAVIAPI_QUERIES = {
    "giyim": "erkek mont sweatshirt pantolon",
    "ayakkabi": "erkek spor ayakkabi bot",
    "parfum": "erkek parfum",
    "saat": ["erkek kol saati", "erkek saat", "erkek dijital saat", "erkek analog saat"],
    "bakim": "erkek tiras bakim",
    "aksesuar": "erkek cuzdan kemer canta",
}


def fetch_maviapi(categories):
    """Fetch public product listings through the user's MaviAPI key."""
    key = os.getenv("MAVIAPI_KEY", "").strip()
    if not key:
        return [], [{"source": "MaviAPI", "status": "MAVIAPI_KEY_missing"}]
    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {key}", "Accept": "application/json"})
    found, statuses = [], []
    for category in categories:
        queries = MAVIAPI_QUERIES.get(category, [])
        if isinstance(queries, str):
            queries = [queries]
        if not queries:
            continue
        endpoints = (
            ("Trendyol", f"{MAVIAPI_BASE}/trendyol/search_products"),
            ("Hepsiburada", f"{MAVIAPI_BASE}/hepsiburada/search"),
        )
        for store, endpoint in endpoints:
          for query in queries:
           for page in (1, 2):
            try:
                response = session.get(
                    endpoint,
                    params={"q": query, "page": page, "sort": "relevance",
                            "include_sponsored": "false"}
                    if store == "Trendyol" else {"q": query, "sayfa": page},
                    timeout=25,
                )
                statuses.append({"source": store, "category": category, "query": query, "page": page, "status": response.status_code})
                if response.status_code != 200:
                    log.warning("MaviAPI %s %s: HTTP %s", store, category, response.status_code)
                    continue
                payload = response.json()
                products = payload.get("products", []) if isinstance(payload, dict) else []
                for product in products:
                    if not isinstance(product, dict):
                        continue
                    current = price(product.get("price"))
                    old = price(product.get("original_price"))
                    discount = price(product.get("discount_percent") or product.get("discount_rate"))
                    if not current:
                        continue
                    if (not old or old <= current) and discount and discount < 100:
                        old = round(current / (1 - discount / 100), 2)
                    title = product.get("name") or product.get("title")
                    link = product.get("url") or product.get("product_url")
                    if not title or not link:
                        continue
                    found.append({
                        "title": str(title)[:160],
                        "brand": str(product.get("brand") or ""),
                        "category": str(product.get("category") or ""),
                        "price": current,
                        "old": old if old and old > current else None,
                        "url": str(link),
                        "store": store,
                    })
            except (requests.RequestException, ValueError) as exc:
                statuses.append({"source": store, "category": category, "query": query, "status": "api_error"})
                log.warning("MaviAPI istegi basarisiz (%s/%s): %s", store, category, exc)
    return found, statuses



# Bilinen, yaygin markalar. Marka adi urun basliginda veya API marka alaninda bulunmali.
TRUSTED_BRANDS = (
    "Nike", "Adidas", "Puma", "New Balance", "Asics", "Under Armour",
    "Skechers", "Reebok", "Converse", "Vans", "Fila", "Salomon",
    "The North Face", "Columbia", "Timberland", "Lacoste", "Levi's",
    "Tommy Hilfiger", "Calvin Klein", "Ralph Lauren", "Hugo Boss",
    "Guess", "Diesel", "Gant", "Jack & Jones", "Mavi", "Mango",
    "Zara", "Massimo Dutti", "Selected", "Dockers", "Lee", "Wrangler",
    "Dior", "Chanel", "Yves Saint Laurent", "YSL", "Armani",
    "Giorgio Armani", "Emporio Armani", "Versace", "Rabanne",
    "Paco Rabanne", "Hugo Boss", "Montblanc", "Burberry", "Givenchy",
    "Carolina Herrera", "Dolce & Gabbana", "Jean Paul Gaultier",
    "Prada", "Valentino", "Hermes", "Hermès", "Joop", "Azzaro",
    "Calvin Klein", "Davidoff", "Issey Miyake", "Bvlgari", "Bulgari",
    "Casio", "G-Shock", "Seiko", "Citizen", "Tissot", "Fossil",
    "Swatch", "Orient", "Timex", "Bulova", "Certina", "Hamilton",
    "Longines", "Omega", "TAG Heuer", "Michael Kors", "Daniel Wellington",
    "Garmin", "Apple", "Samsung", "Xiaomi", "Huawei", "Philips",
    "Braun", "Remington", "Panasonic", "Oral-B", "Gillette",
)

def _brand_normalize(value):
    import unicodedata
    value = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]", "", value.lower())

TRUSTED_BRAND_KEYS = {_brand_normalize(name): name for name in TRUSTED_BRANDS}

def has_trusted_brand(item):
    text = _brand_normalize(
        str(item.get("title", "")) + " " + str(item.get("brand", ""))
    )
    return any(key and key in text for key in TRUSTED_BRAND_KEYS)


def product_identity_keys(item):
    """Stable product keys based on store, title and canonical URL."""
    store = re.sub(r"[^a-z0-9]", "", str(item.get("store", "")).lower())
    title = re.sub(r"[^a-z0-9]", "", str(item.get("title", "")).lower())[:100]
    keys = []
    if title:
        keys.append("title:" + store + ":" + title)
        # Keep compatibility with title keys saved by the previous bot version.
        keys.append(str(item.get("store", "")) + ":" + title)
    raw_url = str(item.get("url", "")).strip()
    if raw_url:
        try:
            parts = urlsplit(raw_url)
            host = (parts.hostname or "").lower()
            path = re.sub(r"/+", "/", parts.path).rstrip("/")
            canonical = urlunsplit((parts.scheme.lower(), host, path, "", ""))
            if host and path:
                keys.append("url:" + store + ":" + canonical.lower())
        except ValueError:
            pass
    return keys


def connect():
    db = sqlite3.connect(DB)
    db.execute("""CREATE TABLE IF NOT EXISTS history (
        product_key TEXT, title TEXT, store TEXT, url TEXT, price REAL, seen INTEGER
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS history_key ON history(product_key, seen)")
    db.execute("""CREATE TABLE IF NOT EXISTS sent_products (
        product_key TEXT PRIMARY KEY, sent_at INTEGER
    )""")
    db.commit()
    return db


def check(item, db):
    key = item["store"] + ":" + re.sub(r"[^a-z0-9]", "", item["title"].lower())[:100]
    now = int(time.time())
    prior_high, _ = db.execute(
        "SELECT MAX(price), COUNT(*) FROM history WHERE product_key=? AND seen>?",
        (key, now - 30 * 86400),
    ).fetchone()
    baseline = max(prior_high or 0, item.get("old") or 0)
    discount = round((1 - item["price"] / baseline) * 100) if baseline > item["price"] else 0
    db.execute(
        "INSERT INTO history VALUES(?,?,?,?,?,?)",
        (key, item["title"], item["store"], item["url"], item["price"], now),
    )
    return discount if discount >= 50 else 0


def diagnose():
    results = []
    session = requests.Session()
    session.headers.update(HEADERS)
    for store, template in SEARCHES:
        url = template.format(q=quote_plus("erkek mont"))
        try:
            response = session.get(url, timeout=15)
            products = extract(response.text, store, response.url) if response.status_code == 200 else []
            results.append({"store": store, "status": response.status_code,
                            "bytes": len(response.content), "products": len(products)})
        except requests.RequestException as exc:
            results.append({"store": store, "status": "connection_error",
                            "bytes": 0, "products": 0, "error": str(exc)[:160]})
    feeds, feed_status = fetch_approved_feeds()
    results.append({"store": "Onayli urun feedleri", "status": len(feed_status),
                    "bytes": 0, "products": len(feeds), "feed_status": feed_status})
    api_products, api_status = fetch_maviapi(list(MAVIAPI_QUERIES))
    results.append({"store": "MaviAPI urun aramasi", "status": "OK" if api_products else "BOS",
                    "bytes": 0, "products": len(api_products), "feed_status": api_status})

    # API'den gelen urunlerin hangi filtreden elendigini goster.
    valid = [p for p in api_products if p.get("title") and p.get("price") and p.get("url")]
    branded = [p for p in valid if has_trusted_brand(p)]
    category_words = tuple(w for values in {
        "giyim": ("mont", "sweatshirt", "pantolon", "gomlek", "gömlek", "ceket"),
        "ayakkabi": ("ayakkabi", "ayakkabı", "bot", "sneaker"),
        "parfum": ("parfum", "parfüm", "kolonya"),
        "saat": ("saat", "watch", "kol saati", "kolsaati", "wristwatch"),
        "bakim": ("bakim", "bakım", "tir", "tıraş"),
        "aksesuar": ("cuzdan", "cüzdan", "kemer", "canta", "çanta", "gozluk", "gözlük"),
    }.values() for w in values)
    categorized = [
        p for p in branded
        if any(w in (str(p.get("title", "")) + " " + str(p.get("category", ""))).lower()
               for w in category_words)
    ]
    with_old_price = [p for p in categorized if p.get("old") and p["old"] > p["price"]]
    with_50_discount = [
        p for p in with_old_price
        if round((1 - p["price"] / p["old"]) * 100) >= 50
    ]
    results.append({
        "store": "Filtre analizi",
        "status": "OK",
        "bytes": 0,
        "products": len(api_products),
        "filter_counts": {
            "gecerli_urun": len(valid),
            "buyuk_marka": len(branded),
            "kategori_uyumlu": len(categorized),
            "eski_fiyati_bulunan": len(with_old_price),
            "yuzde_50_ve_ustu": len(with_50_discount),
        },
    })
    return results


def find_deals(categories):
    # Use approved XML feeds and a documented hosted product-data API; never bypass 403/CAPTCHA.
    found, _ = fetch_approved_feeds()
    api_products, _ = fetch_maviapi(categories)
    found.extend(api_products)
    keywords = {
        "giyim": ("mont", "sweatshirt", "pantolon", "gomlek", "gömlek", "ceket"),
        "ayakkabi": ("ayakkabi", "ayakkabı", "bot", "sneaker"),
        "parfum": ("parfum", "parfüm", "kolonya"),
        "saat": ("saat", "watch", "kol saati", "kolsaati", "wristwatch"),
        "bakim": ("bakim", "bakım", "tir", "tıraş"),
        "aksesuar": ("cuzdan", "cüzdan", "kemer", "canta", "çanta", "gozluk", "gözlük"),
    }
    allowed = tuple(word for category in categories for word in keywords.get(category, ()))
    found = [
        item for item in found
        if has_trusted_brand(item)
        and any(
            word in (str(item.get("title", "")) + " " + str(item.get("category", ""))).lower()
            for word in allowed
        )
    ]
    db = connect()
    try:
        deals = []
        seen_this_scan = set()
        for item in found:
            identity_keys = product_identity_keys(item)
            if not identity_keys:
                continue
            already_sent = any(
                db.execute(
                    "SELECT 1 FROM sent_products WHERE product_key=?", (key,)
                ).fetchone()
                for key in identity_keys
            )
            if any(key in seen_this_scan for key in identity_keys):
                already_sent = True
            seen_this_scan.update(identity_keys)

            discount = check(item, db)
            if discount >= 50 and not already_sent:
                item["discount"] = discount
                item["price_text"] = f"{item['price']:.2f} TL"
                deals.append(item)
                for key in identity_keys:
                    db.execute(
                        "INSERT OR IGNORE INTO sent_products(product_key, sent_at) VALUES(?, ?)",
                        (key, int(time.time())),
                    )
        db.commit()
        return sorted(deals, key=lambda x: x["discount"], reverse=True)
    finally:
        db.close()
