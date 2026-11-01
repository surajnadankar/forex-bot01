import os
import re
import base64
import logging
import threading
import time
import requests
from flask import Flask
import yfinance as yf

from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
)

# =========================================================
# 1. CONFIG & LOGGING
# =========================================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

CHAT_ID_FILE = "chat_id.txt"

def load_chat_id():
    if os.path.exists(CHAT_ID_FILE):
        try:
            with open(CHAT_ID_FILE, "r") as f:
                return f.read().strip()
        except Exception:
            pass
    return os.getenv("ALLOWED_CHAT_ID", "").strip()

def save_chat_id(cid):
    if cid:
        try:
            with open(CHAT_ID_FILE, "w") as f:
                f.write(str(cid))
        except Exception as e:
            logger.warning(f"Chat ID save error: {e}")

ACTIVE_CHAT_ID = load_chat_id()

LAST_KNOWN_PRICE = {}
LEVEL_ALERT_COOLDOWN = {}
COOLDOWN_SECONDS = 7200  # 2 घंटे का कूलडाउन

# =========================================================
# 2. SYMBOL MAP & USER LEVELS
# =========================================================
TICKER_MAP = {
    "XAUUSD": "GC=F",          # Gold Futures (Yahoo पर बिना ब्लॉक हुए स्थिर चलता है)
    "GOLD": "GC=F",
    "SILVER": "SI=F",
    "XAGUSD": "SI=F",
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "JPY=X",
    "EURJPY": "EURJPY=X",
    "GBPJPY": "GBPJPY=X",
    "AUDUSD": "AUDUSD=X",
    "USDCAD": "CAD=X",
    "USDCHF": "CHF=X",
    "US30": "^DJI",
    "NAS100": "^NDX",           # Nasdaq 100 CFD / Cash Index
    "DAX40": "^GDAXI",
    "UK100": "^FTSE",
    "BTCUSD": "BTC-USD",
    "BTC": "BTC-USD",
    "ETHUSD": "ETH-USD",
    "ETH": "ETH-USD",
    "SOLUSD": "SOL-USD",
    "SOL": "SOL-USD",
}

USER_KEY_LEVELS = {
    "XAUUSD": [2561.07, 2924.33, 3213.15, 3401.55, 3917.80, 3959.98, 3996.19, 4004.0, 4231.59, 4399.14],
    "EURUSD": [0.96756, 1.01829, 1.07362, 1.10763, 1.1187, 1.1459, 1.17075, 1.19227, 1.20728],
    "GBPUSD": [1.1832, 1.2100, 1.2709, 1.3010, 1.3140, 1.3308, 1.3402, 1.3566, 1.3870],
    "USDJPY": [139.88, 146.47, 149.57, 152.20, 153.00, 156.49, 158.99, 160.20],
    "EURJPY": [148.61, 155.19, 167.77, 174.95, 176.19, 180.96],
    "GBPJPY": [179.78, 196.20, 207.60, 213.31, 239.86],
    "AUDUSD": [0.6441, 0.6878, 0.7219, 0.8042],
    "USDCAD": [1.2951, 1.3481, 1.3770, 1.3829, 1.3981, 1.4020, 1.4154, 1.4296],
    "USDCHF": [0.8265, 0.8450, 0.8620, 0.8850],
    "US30": [33960.0, 36482.0, 40068.0, 44822.0, 49108.0],
    "NAS100": [28500.0, 28900.0, 29300.0, 29500.0, 29750.0],
    "DAX40": [16056.0, 21956.0, 26215.0],
    "UK100": [8398.0, 8847.0, 9587.0, 10191.0],
    "BTCUSD": [73669.0, 78251.0, 80240.0, 80750.0, 83628.0, 87345.0, 91193.0],
    "ETHUSD": [2220.0, 2407.85, 2760.0, 3014.0],
    "SOLUSD": [122.7, 182.9, 209.6, 253.0],
}

SPECIAL_LEVELS = {
    "XAUUSD": [4004.0, 4030.0, 4062.0],
    "BTCUSD": [80750.0],
    "NAS100": [29500.0],
}

# =========================================================
# 3. LIVE TICK & PREVIOUS DAY HIGH/LOW ENGINE
# =========================================================
def get_live_tick(symbol: str) -> float:
    sym = symbol.upper()

    # 1. क्रिप्टो के लिए सीधे Binance (तेज़ और सटीक)
    if sym in ["BTCUSD", "BTC", "ETHUSD", "ETH", "SOLUSD", "SOL"]:
        pair = sym.replace("USD", "") + "USDT"
        try:
            r = requests.get(f"https://api.binance.com/api/v3/ticker/price?symbol={pair}", timeout=4)
            if r.status_code == 200:
                val = float(r.json().get("price", 0.0))
                if val > 0:
                    return val
        except Exception:
            pass

    # 2. फ़ॉरेक्स / इंडेक्स / कमोडिटी के लिए Yahoo API
    ticker = TICKER_MAP.get(sym, sym)
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1m&range=1d"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        res = requests.get(url, headers=headers, timeout=5)
        if res.status_code == 200:
            data = res.json()
            meta = data["chart"]["result"][0]["meta"]
            p = meta.get("regularMarketPrice")
            if p:
                return float(p)
    except Exception:
        pass

    # 3. फ़ॉलबैक (क्रैश से बचाव)
    try:
        t = yf.Ticker(ticker)
        p = t.fast_info.last_price
        if p:
            return float(p)
    except Exception:
        pass

    return 0.0

def get_prev_day_high_low(symbol: str):
    sym = symbol.upper()
    ticker = TICKER_MAP.get(sym, sym)
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range=5d"
        headers = {"User-Agent": "Mozilla/5.0"}
        res = requests.get(url, headers=headers, timeout=6)
        if res.status_code == 200:
            data = res.json()
            quote = data["chart"]["result"][0]["indicators"]["quote"][0]
            highs = [h for h in quote["high"] if h is not None]
            lows = [l for l in quote["low"] if l is not None]
            if len(highs) >= 2:
                return {"pdh": float(highs[-2]), "pdl": float(lows[-2])}
    except Exception:
        pass

    try:
        t = yf.Ticker(ticker)
        hist = t.history(period="5d", interval="1d")
        if len(hist) >= 2:
            return {"pdh": float(hist["High"].iloc[-2]), "pdl": float(hist["Low"].iloc[-2])}
    except Exception:
        pass

    return None

# =========================================================
# 4. FLASK WEB SERVER (PORT 10000 - Render Health Check)
# =========================================================
flask_app = Flask(__name__)

@flask_app.route("/")
@flask_app.route("/health", methods=["GET", "HEAD"])
def health():
    return "OK", 200

def run_flask_thread():
    port = int(os.environ.get("PORT", 10000))
    logger.info(f"Flask Web Server Port {port} पर बाइंड हो रहा है...")
    flask_app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)

# =========================================================
# 5. GEMINI AI VISION
# =========================================================
def query_gemini(prompt_text: str, image_bytes: bytes = None) -> str:
    if not GEMINI_API_KEY:
        return "Gemini API Key मौजूद नहीं है।"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    parts = [{"text": prompt_text}]
    if image_bytes:
        parts.append({
            "inline_data": {
                "mime_type": "image/jpeg",
                "data": base64.b64encode(image_bytes).decode("utf-8"),
            }
        })

    payload = {"contents": [{"parts": parts}]}
    try:
        resp = requests.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=30)
        res_json = resp.json()
        if "candidates" in res_json and res_json["candidates"]:
            cand = res_json["candidates"][0]
            if "content" in cand and "parts" in cand["content"]:
                return cand["content"]["parts"][0]["text"].strip()
    except Exception as e:
        return f"AI विश्लेषण एरर: {e}"
    return "AI से उत्तर प्राप्त नहीं हुआ।"

# =========================================================
# 6. बैकग्राउंड लेवल ट्रैकर (PDH / PDL + Normal + Major)
# =========================================================
def background_price_watcher():
    global LAST_KNOWN_PRICE, LEVEL_ALERT_COOLDOWN, ACTIVE_CHAT_ID
    time.sleep(15)
    logger.info("=== बैकग्राउंड लेवल ट्रैकर चालू है ===")

    while True:
        try:
            target_chat = ACTIVE_CHAT_ID
            if not target_chat:
                time.sleep(10)
                continue

            all_symbols = set(list(USER_KEY_LEVELS.keys()) + list(SPECIAL_LEVELS.keys()))

            for sym in all_symbols:
                current_price = get_live_tick(sym)
                if current_price <= 0.0:
                    continue

                old_price = LAST_KNOWN_PRICE.get(sym)
                if old_price is None or old_price <= 0.0:
                    LAST_KNOWN_PRICE[sym] = current_price
                    continue

                now = time.time()

                # 1. PDH / PDL चेक
                try:
                    prev_day = get_prev_day_high_low(sym)
                    if prev_day:
                        pdh = prev_day["pdh"]
                        pdl = prev_day["pdl"]

                        alert_key_pdh = f"PDH_{sym}"
                        if now - LEVEL_ALERT_COOLDOWN.get(alert_key_pdh, 0) >= COOLDOWN_SECONDS:
                            if old_price < pdh and current_price >= pdh:
                                msg = (
                                    f"🔴 *[PREVIOUS DAY HIGH (PDH) CROSSED!]*\n\n"
                                    f"📊 *एसेट:* {sym}\n"
                                    f"🎯 *PDH लेवल:* `{pdh}`\n"
                                    f"💰 *लाइव भाव:* `{current_price}`\n"
                                    f"📈 *दिशा:* UPWARDS (बुलिश ब्रेकआउट)"
                                )
                                requests.post(
                                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                                    json={"chat_id": target_chat, "text": msg, "parse_mode": "Markdown"},
                                    timeout=5,
                                )
                                LEVEL_ALERT_COOLDOWN[alert_key_pdh] = now

                        alert_key_pdl = f"PDL_{sym}"
                        if now - LEVEL_ALERT_COOLDOWN.get(alert_key_pdl, 0) >= COOLDOWN_SECONDS:
                            if old_price > pdl and current_price <= pdl:
                                msg = (
                                    f"🟢 *[PREVIOUS DAY LOW (PDL) CROSSED!]*\n\n"
                                    f"📊 *एसेट:* {sym}\n"
                                    f"🎯 *PDL लेवल:* `{pdl}`\n"
                                    f"💰 *लाइव भाव:* `{current_price}`\n"
                                    f"📉 *दिशा:* DOWNWARDS (बेयरिश ब्रेकडाउन)"
                                )
                                requests.post(
                                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                                    json={"chat_id": target_chat, "text": msg, "parse_mode": "Markdown"},
                                    timeout=5,
                                )
                                LEVEL_ALERT_COOLDOWN[alert_key_pdl] = now
                except Exception:
                    pass

                # 2. मेजर लेवल्स
                for lvl in SPECIAL_LEVELS.get(sym, []):
                    alert_key = f"SPECIAL_{sym}_{lvl}"
                    if now - LEVEL_ALERT_COOLDOWN.get(alert_key, 0) < COOLDOWN_SECONDS:
                        continue

                    if old_price < lvl and current_price >= lvl:
                        msg = (
                            f"🚨 *[MAJOR LEVEL BULLISH BREAKOUT]*\n\n"
                            f"• एसेट: *{sym}*\n"
                            f"• लेवल: `{lvl}` (मेजर स्तर)\n"
                            f"• लाइव भाव: `{current_price}`\n"
                            f"• स्थिति: प्राइस ने मेजर लेवल को नीचे से ऊपर तोड़ा।"
                        )
                        requests.post(
                            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                            json={"chat_id": target_chat, "text": msg, "parse_mode": "Markdown"},
                            timeout=5,
                        )
                        LEVEL_ALERT_COOLDOWN[alert_key] = now

                    elif old_price > lvl and current_price <= lvl:
                        msg = (
                            f"🚨 *[MAJOR LEVEL BEARISH BREAKDOWN]*\n\n"
                            f"• एसेट: *{sym}*\n"
                            f"• लेवल: `{lvl}` (मेजर स्तर)\n"
                            f"• लाइव भाव: `{current_price}`\n"
                            f"• स्थिति: प्राइस ने मेजर लेवल को ऊपर से नीचे तोड़ा।"
                        )
                        requests.post(
                            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                            json={"chat_id": target_chat, "text": msg, "parse_mode": "Markdown"},
                            timeout=5,
                        )
                        LEVEL_ALERT_COOLDOWN[alert_key] = now

                # 3. नॉर्मल की-लेवल्स
                for lvl in USER_KEY_LEVELS.get(sym, []):
                    alert_key = f"NORMAL_{sym}_{lvl}"
                    if now - LEVEL_ALERT_COOLDOWN.get(alert_key, 0) < COOLDOWN_SECONDS:
                        continue

                    if old_price < lvl and current_price >= lvl:
                        msg = (
                            f"🟢 *[KEY LEVEL BULLISH CROSS]*\n\n"
                            f"• एसेट: *{sym}*\n"
                            f"• लेवल: `{lvl}`\n"
                            f"• लाइव भाव: `{current_price}`\n"
                            f"• स्थिति: नीचे से ऊपर क्रॉसिंग हुई।"
                        )
                        requests.post(
                            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                            json={"chat_id": target_chat, "text": msg, "parse_mode": "Markdown"},
                            timeout=5,
                        )
                        LEVEL_ALERT_COOLDOWN[alert_key] = now

                    elif old_price > lvl and current_price <= lvl:
                        msg = (
                            f"🔴 *[KEY LEVEL BEARISH CROSS]*\n\n"
                            f"• एसेट: *{sym}*\n"
                            f"• लेवल: `{lvl}`\n"
                            f"• लाइव भाव: `{current_price}`\n"
                            f"• स्थिति: ऊपर से नीचे क्रॉसिंग हुई।"
                        )
                        requests.post(
                            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
                            json={"chat_id": target_chat, "text": msg, "parse_mode": "Markdown"},
                            timeout=5,
                        )
                        LEVEL_ALERT_COOLDOWN[alert_key] = now

                LAST_KNOWN_PRICE[sym] = current_price
                time.sleep(1)

        except Exception as e:
            logger.error(f"वॉचर लूप एरर: {e}")

        time.sleep(15)

# =========================================================
# 7. टेलीग्राम कमांड्स और मैसेज हैंडलर
# =========================================================
def sync_chat_id(update: Update):
    global ACTIVE_CHAT_ID
    if update.effective_chat:
        ACTIVE_CHAT_ID = str(update.effective_chat.id)
        save_chat_id(ACTIVE_CHAT_ID)

def normalize_sym(raw_sym: str) -> str:
    sym = re.sub(r"[^A-Z0-9]", "", raw_sym.upper())
    if sym in ["GOLD"]:
        return "XAUUSD"
    if sym in ["BTC"]:
        return "BTCUSD"
    if sym in ["ETH"]:
        return "ETHUSD"
    if sym in ["SOL"]:
        return "SOLUSD"
    return sym

async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sync_chat_id(update)
    msg = (
        f"🚀 *सूरज स्नाइपर लेवल ट्रैकर ऑनलाइन!*\n\n"
        f"• चैट ID: `{ACTIVE_CHAT_ID}`\n"
        f"• 24/7 एक्टिव मॉनिटरिंग चालू है।\n"
        f"• PDH व PDL ट्रैकिंग सक्रिय है।\n"
        f"• 2 घंटे का स्मार्ट कूलडाउन एक्टिव है।\n\n"
        f"📌 *कमांड्स:*\n"
        f"• `/levels` : सभी एक्टिव लेवल्स देखें\n"
        f"• `/viewlevels XAUUSD` : किसी पेयर के पूरे लेवल्स देखें\n"
        f"• `/addlevel XAUUSD 4004.5` : नॉर्मल लेवल जोड़ें\n"
        f"• `/addmajor XAUUSD 4050.0` : मेजर लेवल जोड़ें\n"
        f"• `/clearlevels XAUUSD` : लेवल्स खाली करें\n"
        f"• चार्ट की फोटो भेजें, जेमिनी पूरा एक्शन प्लान देगी।"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")

async def levels_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sync_chat_id(update)
    lines = ["📡 *एक्टिव मॉनिटर लेवल्स (PDH/PDL ऑटोमैटिक चालू है):*\n"]
    for sym, lvls in USER_KEY_LEVELS.items():
        majors = SPECIAL_LEVELS.get(sym, [])
        m_txt = f" | ⭐ मेजर: {majors}" if majors else ""
        lines.append(f"🔹 *{sym}* (कुल {len(lvls)} लेवल्स){m_txt}")
    lines.append("\n_डिटेल्स देखने के लिए `/viewlevels XAUUSD` लिखें।_")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

async def view_levels_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sync_chat_id(update)
    try:
        sym = normalize_sym(context.args[0])
        lvls = USER_KEY_LEVELS.get(sym, [])
        majors = SPECIAL_LEVELS.get(sym, [])
        prev = get_prev_day_high_low(sym)
        pdh_txt = f"{prev['pdh']}" if prev else "N/A"
        pdl_txt = f"{prev['pdl']}" if prev else "N/A"

        await update.message.reply_text(
            f"📊 *{sym} लेवल्स:*\n\n"
            f"• 🌅 Previous Day High (PDH): `{pdh_txt}`\n"
            f"• 🌄 Previous Day Low (PDL): `{pdl_txt}`\n"
            f"• 🔹 नॉर्मल की-लेवल्स: `{lvls}`\n"
            f"• ⭐ मेजर लेवल्स: `{majors}`",
            parse_mode="Markdown",
        )
    except Exception:
        await update.message.reply_text("उपयोग: `/viewlevels XAUUSD`", parse_mode="Markdown")

async def add_normal_level_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sync_chat_id(update)
    try:
        args = context.args
        sym = normalize_sym(args[0])
        raw_text = "".join(args[1:])
        new_lvls = [float(x.strip()) for x in raw_text.split(",") if x.strip()]
        
        current = USER_KEY_LEVELS.get(sym, [])
        combined = sorted(list(set(current + new_lvls)))
        USER_KEY_LEVELS[sym] = combined
        await update.message.reply_text(f"✅ *{sym}* में नॉर्मल लेवल्स जुड़ गए:\n`{new_lvls}`", parse_mode="Markdown")
    except Exception as e:
        await update.message.reply_text(f"एरर: {e}")

async def add_major_level_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sync_chat_id(update)
    try:
        args = context.args
        sym = normalize_sym(args[0])
        raw_text = "".join(args[1:])
        new_lvls = [float(x.strip()) for x in raw_text.split(",") if x.strip()]
        
        current = SPECIAL_LEVELS.get(sym, [])
        combined = sorted(list(set(current + new_lvls)))
        SPECIAL_LEVELS[sym] = combined
        await update.message.reply_text(f"🚨 *{sym}* में ⭐ **मेजर लेवल्स** जुड़ गए:\n`{combined}`", parse_mode="Markdown")
    except Exception as e:
        await update.message.reply_text(f"एरर: {e}")

async def clear_levels_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sync_chat_id(update)
    try:
        sym = normalize_sym(context.args[0])
        USER_KEY_LEVELS[sym] = []
        SPECIAL_LEVELS[sym] = []
        await update.message.reply_text(f"🗑️ *{sym}* के सभी लेवल्स हटा दिए गए हैं।", parse_mode="Markdown")
    except Exception as e:
        await update.message.reply_text(f"एरर: {e}")

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sync_chat_id(update)
    await update.message.reply_text("👁️ चार्ट स्कैन हो रहा है, जेमिनी एक्शन प्लान तैयार कर रही है...")
    try:
        photo_file = await update.message.photo[-1].get_file()
        image_bytes = await photo_file.download_as_bytearray()
        caption = update.message.caption or ""

        prompt = (
            "आप $2,500 The5ers हाई स्टेक्स खाते के संस्थागत रिस्क मैनेजर हैं।\n"
            f"इस ट्रेडिंग चार्ट का विश्लेषण करें: {caption}\n\n"
            "नियम:\n"
            "1. चार्ट के दाहिने प्राइस स्केल पर जो लाइव भाव दिख रहा है, उसी को आधार मानें।\n"
            "2. The5ers $2,500 अकाउंट: फिक्स रिस्क $25 (1%)।\n"
            "3. मैक्सिमम स्टॉप लॉस 40 पिप्स (गोल्ड में $1 = 10 पिप्स, यानी अधिकतम $4 का SL)।\n"
            "4. 2-ट्रिगर ऑर्डर: 1:1 RRR पर 50% लॉट बुक + SL कॉस्ट पर, और 1:3 RRR मुख्य रनर।\n"
            "5. केवल अवॉइड न कहें, बुलिश और बेयरिश दोनों तरफ का एक्शन प्लान दें।\n\n"
            "इस फॉर्मेट में उत्तर दें:\n"
            "🎯 मार्केट स्ट्रक्चर: [सपोर्ट/रेजिस्टेंस व ट्रेंड]\n"
            "📊 पहचाना गया भाव: [Live Price]\n\n"
            "🟢 बुलिश प्लान:\n"
            "• एंट्री: [भाव]\n• स्टॉप लॉस: [भाव]\n• टारगेट 1: [भाव]\n• टारगेट 2: [भाव]\n\n"
            "🔴 बेयरिश प्लान:\n"
            "• एंट्री: [भाव]\n• स्टॉप लॉस: [भाव]\n• टारगेट 1: [भाव]\n• टारगेट 2: [भाव]\n\n"
            "💡 मास्टर फैसला: [तुरंत क्या करना है]"
        )
        res = query_gemini(prompt, bytes(image_bytes))
        await update.message.reply_text(res)
    except Exception as e:
        await update.message.reply_text(f"इमेज स्कैन एरर: {e}")

# =========================================================
# 8. मुख्य प्रोसेस (Main Thread पर Telegram Engine)
# =========================================================
def main():
    if not TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN नहीं मिला!")
        return

    # 1. बैकग्राउंड में Flask वेब सर्वर चलाएं (UptimeRobot पिंग के लिए)
    t_flask = threading.Thread(target=run_flask_thread, daemon=True)
    t_flask.start()

    # 2. बैकग्राउंड में लाइव प्राइस वॉचर चलाएं
    t_watcher = threading.Thread(target=background_price_watcher, daemon=True)
    t_watcher.start()

    # 3. पुराने फँसे Webhook को साफ़ करें
    try:
        del_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/deleteWebhook?drop_pending_updates=true"
        r = requests.get(del_url, timeout=10)
        logger.info(f"Webhook Cleanup Status: {r.text}")
    except Exception as e:
        logger.warning(f"Webhook cleanup warning: {e}")

    # 4. मुख्य थ्रेड (Main Thread) पर Telegram Bot चलाएं
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("levels", levels_cmd))
    app.add_handler(CommandHandler("viewlevels", view_levels_cmd))
    app.add_handler(CommandHandler(["addlevel", "addlevels"], add_normal_level_cmd))
    app.add_handler(CommandHandler(["addmajor", "addmajorlevel"], add_major_level_cmd))
    app.add_handler(CommandHandler("clearlevels", clear_levels_cmd))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))

    logger.info("=== Telegram Bot मुख्य थ्रेड पर सफलता से चालू हो गया है ===")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
