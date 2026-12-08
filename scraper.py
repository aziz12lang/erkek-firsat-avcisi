import json
import logging
import re
import sqlite3
import time
from urllib.parse import quote_plus, urljoin

import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)
DB = "prices.db"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/123 Safari/537.36"}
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
        raw = re.sub(r"[^0-9,.]", "", str(value)).replace(".", "").replace(",", ".")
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
            old = price(obj.get("price")) or price(offers.get("highPrice"))
            result.append({
                "title": str(title)[:160],
                "price": amount,
                "old": old if old and old > amount else None,
                "url": urljoin(base, str(link)),
                "store": store,
            })
    return result


def connect():
    db = sqlite3.connect(DB)
    db.execute("""CREATE TABLE IF NOT EXISTS history (
        product_key TEXT, title TEXT, store TEXT, url TEXT, price REAL, seen INTEGER
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS history_key ON history(product_key, seen)")
    db.commit()
    return db


def check(item, db):
    key = item["store"] + ":" + re.sub(r"[^a-z0-9]", "", item["title"].lower())[:100]
    now = int(time.time())
    row = db.execute(
        "SELECT MAX(price), COUNT(*) FROM history WHERE product_key=? AND seen>?",
        (key, now - 30 * 86400),
    ).fetchone()
    prior_high, count = row
    baseline = max(prior_high or 0, item["old"] or 0)
    discount = round((1 - item["price"] / baseline) * 100) if baseline > item["price"] else 0
    db.execute(
        "INSERT INTO history VALUES(?,?,?,?,?,?)",
        (key, item["title"], item["store"], item["url"], item["price"], now),
    )
    return discount if discount >= 50 else 0


def find_deals(categories):
    db = connect()
    session = requests.Session()
    session.headers.update(HEADERS)
    found = []
    try:
        for category in categories:
            for term in TERMS.get(category, []):
                for store, template in SEARCHES:
                    url = template.format(q=quote_plus(term))
                    try:
                        response = session.get(url, timeout=15)
                        if response.status_code != 200:
                            continue
                        for item in extract(response.text, store, response.url):
                            discount = check(item, db)
                            if discount:
                                item["discount"] = discount
                                item["price_text"] = f"{item['price']:.2f} TL"
                                found.append(item)
                        db.commit()
                    except requests.RequestException as exc:
                        log.warning("%s taranamadi: %s", store, exc)
                    time.sleep(0.5)
        unique = {x["url"]: x for x in found}
        return sorted(unique.values(), key=lambda x: x["discount"], reverse=True)
    finally:
        db.close()


def diagnose():
    """Check whether marketplace search pages are reachable and expose Product JSON-LD."""
    results = []
    session = requests.Session()
    session.headers.update(HEADERS)
    term = "erkek mont"
    for store, template in SEARCHES:
        url = template.format(q=quote_plus(term))
        try:
            response = session.get(url, timeout=20)
            products = extract(response.text, store, response.url) if response.status_code == 200 else []
            results.append({
                "store": store,
                "status": response.status_code,
                "bytes": len(response.content),
                "products": len(products),
                "url": response.url,
            })
        except requests.RequestException as exc:
            results.append({
                "store": store,
                "status": "BAGLANTI HATASI",
                "bytes": 0,
                "products": 0,
                "error": str(exc)[:180],
            })
    return results
