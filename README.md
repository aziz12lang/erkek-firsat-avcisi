# Erkek Firsat Avcisi

Telegram botu, istek uzerine erkek giyim, ayakkabi, parfum, saat, kisisel bakim ve aksesuar aramasi yapar.

## Komutlar
- /start veya /yardim
- /firsatlar
- /erkekgiyim
- /parfum
- /saat

Bot kendiliginden mesaj gondermez. Elektronik ve kadin urunleri kapsam disidir. Hedef indirim en az %50'dir.

## Yerel kurulum
1. Python 3.11+ kur.
2. `pip install -r requirements.txt`
3. `.env.example` dosyasini `.env` olarak kopyala.
4. BotFather tokenini TELEGRAM_BOT_TOKEN ortam degiskenine ekle.
5. `python bot.py` calistir.

## Render
Bu depoyu Render Web Service olarak bagla. Build: `pip install -r requirements.txt`; Start: `python bot.py`. Environment ekraninda TELEGRAM_BOT_TOKEN secret degerini tanimla.

## Onemli sinirlamalar
Magazalarin arama sayfalari degisebilir, botlari engelleyebilir veya urun verisini tarayici tarafinda yukleyebilir. Bu nedenle tarama her zaman sonuc vermez. SQLite fiyat gecmisi tutar; ilk gorulen urun icin tek basina gercek indirim gecmisi olusturulamaz. Kod yalnizca yapilandirilmis urun verisinden ve kaydedilmis gozlemlerden yararlanir; tum gecmis fiyatlari kapsayan bagimsiz bir arsiv degildir. Satin almadan once magaza sayfasindaki guncel fiyat ve saticiyi kontrol et.

Ucretsiz barindirma uykuya gecebilir ve kalici disk sunmayabilir. Kesintisiz calisma ve kalici fiyat gecmisi icin uygun barindirma/veritabani gerekir. Tokeni asla GitHub'a yukleme.
