import os
import time
import threading
import requests
import yfinance as yf
from flask import Flask

# ==========================================
# 1. टेलीग्राम और लाइव सेटिंग्स
# ==========================================
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "आपका_BOT_TOKEN_यहाँ_डालें")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "आपकी_CHAT_ID_यहाँ_डालें")

# ==========================================
# 2. आपके खुद के सटीक मुख्य लेवल्स (KEY LEVELS)
# ==========================================
KEY_LEVELS = {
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

# सभी 16 पेयर्स के लिए Yahoo Finance के सही टिकर सिंबल्स
YF_SYMBOLS = {
    "XAUUSD": "GC=F",
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "EURJPY": "EURJPY=X",
    "GBPJPY": "GBPJPY=X",
    "AUDUSD": "AUDUSD=X",
    "USDCAD": "USDCAD=X",
    "USDCHF": "USDCHF=X",
    "US30": "^DJI",
    "NAS100": "^IXIC",
    "DAX40": "^GDAXI",
    "UK100": "^FTSE",
    "BTCUSD": "BTC-USD",
    "ETHUSD": "ETH-USD",
    "SOLUSD": "SOL-USD",
}

# पिछली कीमत याद रखने के लिए (ताकि बार-बार एक ही अलर्ट न आए)
LAST_PRICES = {}

# ==========================================
# 3. टेलीग्राम मैसेज भेजने का फंक्शन
# ==========================================
def send_telegram_alert(message: str):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML"
    }
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        print(f"Telegram Alert Error: {e}")

# ==========================================
# 4. लाइव प्राइस चेक करने का फंक्शन
# ==========================================
def get_live_price(yf_symbol: str) -> float:
    try:
        ticker = yf.Ticker(yf_symbol)
        data = ticker.history(period="1d", interval="1m")
        if not data.empty:
            return round(float(data["Close"].iloc[-1]), 5)
    except Exception as e:
        print(f"Price fetch error ({yf_symbol}): {e}")
    return 0.0

# ==========================================
# 5. केवल आपके KEY LEVELS की चेकिंग
# ==========================================
def check_key_levels():
    for asset, levels in KEY_LEVELS.items():
        yf_sym = YF_SYMBOLS.get(asset)
        if not yf_sym:
            continue

        curr_price = get_live_price(yf_sym)
        if curr_price <= 0:
            continue

        # पहली बार चलने पर सिर्फ वर्तमान भाव सेव करें
        if asset not in LAST_PRICES:
            LAST_PRICES[asset] = curr_price
            continue

        prev_price = LAST_PRICES[asset]

        for lvl in levels:
            # 1. नीचे से ऊपर क्रॉसिंग (Bullish Cross)
            if prev_price < lvl <= curr_price:
                msg = (
                    f"🟢 <b>[KEY LEVEL BULLISH CROSS]</b>\n\n"
                    f"📊 <b>एसेट:</b> {asset}\n"
                    f"🎯 <b>लेवल:</b> {lvl}\n"
                    f"💰 <b>लाइव भाव:</b> {curr_price}\n"
                    f"📈 <b>स्थिति:</b> नीचे से ऊपर क्रॉसिंग हुई।"
                )
                send_telegram_alert(msg)

            # 2. ऊपर से नीचे क्रॉसिंग (Bearish Cross)
            elif prev_price > lvl >= curr_price:
                msg = (
                    f"🔴 <b>[KEY LEVEL BEARISH CROSS]</b>\n\n"
                    f"📊 <b>एसेट:</b> {asset}\n"
                    f"🎯 <b>लेवल:</b> {lvl}\n"
                    f"💰 <b>लाइव भाव:</b> {curr_price}\n"
                    f"📉 <b>स्थिति:</b> ऊपर से नीचे क्रॉसिंग हुई।"
                )
                send_telegram_alert(msg)

        # नया भाव अपडेट करें ताकि दोबारा वही अलर्ट न आए
        LAST_PRICES[asset] = curr_price

# ==========================================
# 6. 24/7 बैकग्राउंड लूप और Render वेब सर्वर
# ==========================================
def scanner_loop():
    print("Suraj Key-Level Alert Bot Started (16 Pairs, No PDH/PDL)...")
    while True:
        try:
            check_key_levels()
            time.sleep(25)  # 16 पेयर्स हैं, इसलिए हर 25 सेकंड में एक पूरा राउंड लेगा
        except Exception as e:
            print(f"Scanner loop error: {e}")
            time.sleep(10)

app = Flask(__name__)

@app.route("/")
def home():
    return {
        "status": "Active",
        "monitored_pairs": len(KEY_LEVELS),
        "mode": "Key Levels Only (No PDH/PDL)"
    }

if __name__ == "__main__":
    t = threading.Thread(target=scanner_loop, daemon=True)
    t.start()

    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
