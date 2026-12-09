import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from scraper import find_deals, diagnose, feed_urls

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("firsat-avcisi")
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is running")

    def log_message(self, *_):
        pass


def health_server():
    HTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), HealthHandler).serve_forever()


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Erkek Firsat Avcisi\n\n"
        "/firsatlar - Tum kategoriler\n"
        "/erkekgiyim - Giyim, ayakkabi, aksesuar\n"
        "/parfum - Parfum ve kisisel bakim\n"
        "/saat - Saat\n"
        "/yardim - Yardim\n"
        "/kontrol - Magaza baglanti testi\n"
        "/kaynaklar - Etkin urun feedleri\n\n"
        "Bot yalnizca komut verdiginde tarama yapar. Hedef indirim: en az %50."
    )


async def kontrol(update: Update, context: ContextTypes.DEFAULT_TYPE):
    status = await update.message.reply_text("Magazalarin erisimi ve urun verileri kontrol ediliyor...")
    try:
        results = await __import__("asyncio").to_thread(diagnose)
        lines = ["MAGAZA BAGLANTI TESTI", ""]
        for item in results:
            lines.append(
                f"{item['store']}: HTTP {item['status']} | "
                f"{item['bytes']} bayt | {item['products']} urun"
            )
            if item.get("error"):
                lines.append(item["error"])
            for feed in item.get("feed_status", []):
                lines.append(f"  {feed.get('source')}: {feed.get('status')}")
            if item.get("filter_counts"):
                labels = {
                    "gecerli_urun": "Gecerli urun",
                    "buyuk_marka": "Buyuk marka filtresinden gecen",
                    "kategori_uyumlu": "Kategoriye uyan",
                    "eski_fiyati_bulunan": "Eski fiyati bulunan",
                    "yuzde_50_ve_ustu": "%50+ indirimli",
                }
                for key, label in labels.items():
                    lines.append(f"  {label}: {item['filter_counts'].get(key, 0)}")
        lines.append("")
        lines.append("Filtre analizi, urunlerin marka/kategori/eski fiyat/%50 indirim kosullarinda nerede elendigini gosterir.")
        await status.edit_text("\n".join(lines))
    except Exception:
        log.exception("Kontrol hatasi")
        await status.edit_text("Kontrol sirasinda hata olustu. Render Logs ekranina bak.")

async def kaynaklar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    urls = feed_urls()
    api_active = bool(os.getenv("MAVIAPI_KEY", "").strip())
    lines = [
        "URUN KAYNAKLARI",
        f"MaviAPI: {'API anahtari tanimli' if api_active else 'API anahtari eksik'}",
        f"XML feed: {len(urls)} adet tanimli",
    ]
    if not api_active:
        lines.extend([
            "",
            "Trendyol ve Hepsiburada urun aramasini etkinlestirmek icin MaviAPI hesabindan API anahtari olustur.",
            "Render > Environment bolumune MAVIAPI_KEY adiyla ekle ve servisi yeniden deploy et.",
            "Ucretsiz plan ayda 1.000 kredi; her arama 5 kredi tuketir.",
            "Anahtari buraya veya Telegram'a yazma.",
        ])
    else:
        lines.extend(["", "API anahtari hazir. /firsatlar komutuyla urun aramasi yapabilirsin."])
    if not urls:
        lines.append("Izinli XML feed kullanacaksan PRODUCT_FEED_URLS degiskenine adres ekleyebilirsin.")
    await update.message.reply_text("\n".join(lines))

async def scan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    command = update.message.text.split()[0].lower()
    categories = {
        "/firsatlar": ["giyim", "ayakkabi", "parfum", "saat", "bakim", "aksesuar"],
        "/erkekgiyim": ["giyim", "ayakkabi", "aksesuar"],
        "/parfum": ["parfum", "bakim"],
        "/saat": ["saat"],
    }
    status = await update.message.reply_text("Magazalar taraniyor...")
    try:
        deals = await __import__("asyncio").to_thread(
            find_deals, categories.get(command, categories["/firsatlar"])
        )
        if not deals:
            await status.edit_text(
                "Dogrulanabilir %50+ firsat bulunamadi. Onayli urun feed kaynagi eklenmemis olabilir; "
                "/kaynaklar komutuyla kaynak durumunu kontrol et. Ilk fiyat gozlemi tek basina indirim kaniti degildir."
            )
            return
        await status.delete()
        lines = ["%50 VE UZERI ERKEK FIRSATLARI", ""]
        for item in deals[:10]:
            lines.append(
                f"{item['title']}\n"
                f"Fiyat: {item['price_text']} | Indirim: %{item['discount']}\n"
                f"Magaza: {item['store']}\n{item['url']}\n"
            )
        message = "\n".join(lines)
        for i in range(0, len(message), 3800):
            await update.message.reply_text(message[i:i + 3800], disable_web_page_preview=True)
    except Exception:
        log.exception("Tarama hatasi")
        await status.edit_text("Tarama sirasinda hata olustu. Daha sonra tekrar dene.")


def main():
    if not TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN ortam degiskeni eksik.")
    threading.Thread(target=health_server, daemon=True).start()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("yardim", start))
    app.add_handler(CommandHandler("kontrol", kontrol))
    app.add_handler(CommandHandler("kaynaklar", kaynaklar))
    for name in ("firsatlar", "erkekgiyim", "parfum", "saat"):
        app.add_handler(CommandHandler(name, scan))
    log.info("Telegram bot baslatiliyor")
    app.run_polling()


if __name__ == "__main__":
    main()
