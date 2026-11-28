import os
import json
import time
import threading
import requests
import yfinance as yf
from flask import Flask

# ==========================================
# 1. टेलीग्राम और लाइव सेटिंग्स (Render Environment से लेगा)
# ==========================================
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

LEVELS_FILE = "levels.json"

# आपके सभी 16 पेयर्स के डिफ़ॉल्ट लेवल्स
DEFAULT_LEVELS = {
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

LAST_PRICES = {}

# ==========================================
# 2. लेवल्स लोड और सेव करने के फंक्शन्स
# ==========================================
def load_levels():
    if os.path.exists(LEVELS_FILE):
        try:
            with open(LEVELS_FILE, "r") as f:
                return json.load(f)
        except Exception:
            pass
    save_levels(DEFAULT_LEVELS)
    return DEFAULT_LEVELS.copy()

def save_levels(levels_dict):
    try:
        with open(LEVELS_FILE, "w") as f:
            json.dump(levels_dict, f, indent=4)
    except Exception as e:
        print(f"Error saving levels: {e}")

KEY_LEVELS = load_levels()

# ==========================================
# 3. टेलीग्राम मैसेज और मल्टी-लेवल कमांड हैंडलर
# ==========================================
def send_telegram_alert(message: str, chat_id: str = None):
    if not TELEGRAM_BOT_TOKEN:
        print("Error: TELEGRAM_BOT_TOKEN missing!")
        return
    target_chat = chat_id if chat_id else TELEGRAM_CHAT_ID
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": target_chat,
        "text": message,
        "parse_mode": "HTML"
    }
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        print(f"Telegram Send Error: {e}")

def telegram_command_listener():
    offset = None
    if not TELEGRAM_BOT_TOKEN:
        print("Command listener stopped: No Bot Token found.")
        return

    try:
        requests.get(f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/deleteWebhook", timeout=10)
    except Exception:
        pass

    print("Telegram Command Listener Active (Multi-Level Support)...")
    while True:
        try:
            url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates"
            params = {"timeout": 20}
            if offset:
                params["offset"] = offset

            resp = requests.get(url, params=params, timeout=25).json()
            if not resp.get("ok"):
                print(f"Telegram API Warning: {resp}")
                time.sleep(5)
                continue

            for update in resp.get("result", []):
                offset = update["update_id"] + 1
                msg = update.get("message", {})
                text = msg.get("text", "").strip()
                chat_id = str(msg.get("chat", {}).get("id", ""))

                if not text:
                    continue

                # सुरक्षा चेक: केवल आपकी अपनी Chat ID से ही कमांड स्वीकार करें
                if TELEGRAM_CHAT_ID and chat_id != TELEGRAM_CHAT_ID:
                    send_telegram_alert(
                        f"⚠️ <b>Unauthorized Chat ID!</b>\nआपकी असली Chat ID: <code>{chat_id}</code>",
                        chat_id
                    )
                    continue

                if text.startswith("/start") or text.startswith("/help"):
                    help_text = (
                        "🤖 <b>Suraj Algo Key-Level Bot सक्रिय है!</b>\n\n"
                        "<b>उपलब्ध कमांड्स (एक या एक साथ कई लेवल्स):</b>\n"
                        "➕ <code>/add BTCUSD 58252, 56602, 66000</code> — नए लेवल्स जोड़ें\n"
                        "➖ <code>/del BTCUSD 58252, 56602</code> — लेवल्स हटाएं\n"
                        "📋 <code>/list</code> — सभी 16 पेयर्स के लेवल्स देखें\n"
                        "🔍 <code>/list XAUUSD</code> — किसी एक पेयर के लेवल्स देखें"
                    )
                    send_telegram_alert(help_text, chat_id)

                elif text.startswith("/add"):
                    parts = text.split(maxsplit=2)
                    if len(parts) == 3:
                        pair = parts[1].upper()
                        raw_nums = parts[2].replace(",", " ").split()
                        added = []
                        try:
                            if pair not in KEY_LEVELS:
                                KEY_LEVELS[pair] = []
                            for item in raw_nums:
                                val = float(item)
                                if val not in KEY_LEVELS[pair]:
                                    KEY_LEVELS[pair].append(val)
                                    added.append(val)
                            if added:
                                KEY_LEVELS[pair].sort()
                                save_levels(KEY_LEVELS)
                                send_telegram_alert(f"✅ <b>{pair}</b> में नए लेवल्स जोड़े गए: <b>{added}</b>", chat_id)
                            else:
                                send_telegram_alert(f"⚠️ ये लेवल्स <b>{pair}</b> में पहले से मौजूद हैं।", chat_id)
                        except ValueError:
                            send_telegram_alert("❌ गलत नंबर! उदाहरण: <code>/add BTCUSD 58252, 56602</code>", chat_id)
                    else:
                        send_telegram_alert("❌ सही फॉर्मेट: <code>/add BTCUSD 58252, 56602</code>", chat_id)

                elif text.startswith("/del"):
                    parts = text.split(maxsplit=2)
                    if len(parts) == 3:
                        pair = parts[1].upper()
                        raw_nums = parts[2].replace(",", " ").split()
                        removed = []
                        try:
                            for item in raw_nums:
                                val = float(item)
                                if pair in KEY_LEVELS and val in KEY_LEVELS[pair]:
                                    KEY_LEVELS[pair].remove(val)
                                    removed.append(val)
                            if removed:
                                save_levels(KEY_LEVELS)
                                send_telegram_alert(f"🗑️ <b>{pair}</b> से लेवल्स हटाए गए: <b>{removed}</b>", chat_id)
                            else:
                                send_telegram_alert(f"⚠️ इनमें से कोई भी लेवल <b>{pair}</b> में नहीं मिला।", chat_id)
                        except ValueError:
                            send_telegram_alert("❌ गलत नंबर! उदाहरण: <code>/del BTCUSD 58252, 56602</code>", chat_id)
                    else:
                        send_telegram_alert("❌ सही फॉर्मेट: <code>/del BTCUSD 58252, 56602</code>", chat_id)

                elif text.startswith("/list"):
                    parts = text.split()
                    if len(parts) == 2:
                        pair = parts[1].upper()
                        lvls = KEY_LEVELS.get(pair, [])
                        send_telegram_alert(f"📊 <b>{pair} लेवल्स:</b>\n{lvls}", chat_id)
                    else:
                        lines = ["📋 <b>मौजूदा सभी Key Levels:</b>\n"]
                        for p, l in KEY_LEVELS.items():
                            lines.append(f"• <b>{p}:</b> {l}")
                        send_telegram_alert("\n".join(lines), chat_id)

        except Exception as e:
            print(f"Command listener error: {e}")
            time.sleep(5)

# ==========================================
# 4. लाइव प्राइस और KEY LEVELS स्कैनर
# ==========================================
def get_live_price(yf_symbol: str) -> float:
    try:
        ticker = yf.Ticker(yf_symbol)
        data = ticker.history(period="1d", interval="1m")
        if not data.empty:
            return round(float(data["Close"].iloc[-1]), 5)
    except Exception:
        pass
    return 0.0

def check_key_levels():
    for asset, levels in list(KEY_LEVELS.items()):
        yf_sym = YF_SYMBOLS.get(asset)
        if not yf_sym or not levels:
            continue

        curr_price = get_live_price(yf_sym)
        if curr_price <= 0:
            continue

        if asset not in LAST_PRICES:
            LAST_PRICES[asset] = curr_price
            continue

        prev_price = LAST_PRICES[asset]

        for lvl in list(levels):
            if prev_price < lvl <= curr_price:
                msg = (
                    f"🟢 <b>[KEY LEVEL BULLISH CROSS]</b>\n\n"
                    f"📊 <b>एसेट:</b> {asset}\n"
                    f"🎯 <b>लेवल:</b> {lvl}\n"
                    f"💰 <b>लाइव भाव:</b> {curr_price}\n"
                    f"📈 <b>स्थिति:</b> नीचे से ऊपर क्रॉसिंग हुई।"
                )
                send_telegram_alert(msg)

            elif prev_price > lvl >= curr_price:
                msg = (
                    f"🔴 <b>[KEY LEVEL BEARISH CROSS]</b>\n\n"
                    f"📊 <b>एसेट:</b> {asset}\n"
                    f"🎯 <b>लेवल:</b> {lvl}\n"
                    f"💰 <b>लाइव भाव:</b> {curr_price}\n"
                    f"📉 <b>स्थिति:</b> ऊपर से नीचे क्रॉसिंग हुई।"
                )
                send_telegram_alert(msg)

        LAST_PRICES[asset] = curr_price

def scanner_loop():
    print("Suraj Key-Level Alert Bot Started (Clean Mode)...")
    while True:
        try:
            check_key_levels()
            time.sleep(25)
        except Exception as e:
            print(f"Scanner loop error: {e}")
            time.sleep(10)

# ==========================================
# 5. Render वेब सर्वर और स्टार्टअप
# ==========================================
app = Flask(__name__)

@app.route("/")
@app.route("/health")
def home():
    return {"status": "Active", "pairs": len(KEY_LEVELS)}

if __name__ == "__main__":
    t_cmd = threading.Thread(target=telegram_command_listener, daemon=True)
    t_cmd.start()

    t_scan = threading.Thread(target=scanner_loop, daemon=True)
    t_scan.start()

    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
