import os
import requests
from datetime import datetime, timezone, timedelta

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
SYMBOL = "BNBUSDT"

def get_klines(symbol, interval, limit=100):
    """ดึงแท่งเทียนจาก Binance Futures พร้อมระบบสำรองกรณีเซิร์ฟเวอร์ US โดนบล็อก"""
    endpoints = [
        ("https://fapi.binance.com/fapi/v1/klines", "Futures"),
        ("https://data-api.binance.vision/api/v3/klines", "Spot Mirror"),
    ]
    params = {"symbol": symbol, "interval": interval, "limit": limit}
    for url, source in endpoints:
        try:
            res = requests.get(url, params=params, timeout=10)
            if res.status_code == 200:
                closes = [float(k[4]) for k in res.json()]
                return closes, source
        except Exception:
            continue
    raise RuntimeError("ไม่สามารถดึงข้อมูลราคาจาก Binance ได้")

def calc_ema(values, span):
    k = 2 / (span + 1)
    ema = values[0]
    for v in values[1:]:
        ema = v * k + ema * (1 - k)
    return ema

def calc_rsi(values, period=14):
    deltas = [values[i] - values[i - 1] for i in range(1, len(values))]
    avg_gain = max(deltas[0], 0.0)
    avg_loss = max(-deltas[0], 0.0)
    alpha = 1.0 / period
    for d in deltas[1:]:
        gain = max(d, 0.0)
        loss = max(-d, 0.0)
        avg_gain = alpha * gain + (1 - alpha) * avg_gain
        avg_loss = alpha * loss + (1 - alpha) * avg_loss
    rs = avg_gain / max(avg_loss, 1e-9)
    return 100.0 - (100.0 / (1.0 + rs))

def calc_bb(values, period=20, num_std=2):
    window = values[-period:]
    mid = sum(window) / period
    variance = sum((x - mid) ** 2 for x in window) / period
    std = variance ** 0.5
    return mid + num_std * std, mid, mid - num_std * std

def analyze_market():
    closes_1h, source = get_klines(SYMBOL, "1h", limit=100)
    closes_15m, _ = get_klines(SYMBOL, "15m", limit=100)

    price = closes_15m[-1]
    ema20_1h = calc_ema(closes_1h, 20)
    ema50_1h = calc_ema(closes_1h, 50)
    ema7_15m = calc_ema(closes_15m, 7)
    ema25_15m = calc_ema(closes_15m, 25)
    rsi_15m = calc_rsi(closes_15m, 14)
    bb_upper, bb_mid, bb_lower = calc_bb(closes_15m, 20, 2)

    trend_1h = "LONG" if ema20_1h > ema50_1h else "SHORT"
    trend_15m = "LONG" if ema7_15m > ema25_15m else "SHORT"
    signal = trend_1h

    risk = 15
    reasons = []

    if trend_15m != trend_1h:
        risk += 25
        reasons.append("กราฟ 15m สวนทางกับเทรนด์ 1H")

    bb_range = max(bb_upper - bb_lower, 1e-9)
    bb_pos = (price - bb_lower) / bb_range

    if signal == "LONG":
        if bb_pos > 0.80:
            risk += 30
            reasons.append("ราคาชนขอบบน BB (เสี่ยงไล่ราคา)")
        elif bb_pos > 0.55:
            risk += 15
            reasons.append("ราคาอยู่ค่อนไปทางด้านบนของกรอบ")
        if rsi_15m > 68:
            risk += 25
            reasons.append(f"RSI สูง ({rsi_15m:.1f}) เสี่ยงย่อตัว")
        elif rsi_15m > 58:
            risk += 10
    else:
        if bb_pos < 0.20:
            risk += 30
            reasons.append("ราคาชนขอบล่าง BB (เสี่ยงโดนดีดกลับ)")
        elif bb_pos < 0.45:
            risk += 15
            reasons.append("ราคาอยู่ค่อนไปทางด้านล่างของกรอบ")
        if rsi_15m < 32:
            risk += 25
            reasons.append(f"RSI ต่ำ ({rsi_15m:.1f}) เสี่ยงเด้งกลับ")
        elif rsi_15m < 42:
            risk += 10

    risk = max(0, min(100, int(risk)))
    if not reasons:
        reasons.append("จังหวะและเทรนด์สอดคล้องกันดี")

    return {
        "price": price,
        "signal": signal,
        "trend_1h": trend_1h,
        "trend_15m": trend_15m,
        "rsi": rsi_15m,
        "risk": risk,
        "reasons": reasons,
        "source": source,
    }

def send_telegram(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": message, "parse_mode": "HTML"}
    res = requests.post(url, json=payload, timeout=10)
    res.raise_for_status()

if __name__ == "__main__":
    data = analyze_market()
    th_time = datetime.now(timezone(timedelta(hours=7))).strftime("%H:%M:%S")
    risk = data["risk"]

    if risk <= 35:
        risk_label = "🟢 ต่ำ (น่าสนใจ)"
    elif risk <= 65:
        risk_label = "🟡 ปานกลาง (รอดูจังหวะ)"
    else:
        risk_label = "🔴 สูง (ไม่ควรไล่ราคา)"

    trend_icon = "📈" if data["signal"] == "LONG" else "📉"
    reason_text = "\n".join([f"• {r}" for r in data["reasons"]])

    msg = (
        f"<b>🤖 สัญญาณ {SYMBOL} ({th_time} น.)</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"💵 <b>ราคาปัจจุบัน:</b> ${data['price']:,.2f}\n"
        f"{trend_icon} <b>เทรนด์แนะนำ:</b> <b>{data['signal']}</b>\n"
        f"⚠️ <b>ความเสี่ยงถ้าเข้าตอนนี้:</b> <b>{risk}%</b> ({risk_label})\n"
        f"━━━━━━━━━━━━━━━\n"
        f"📊 1H: {data['trend_1h']} | 15m: {data['trend_15m']} | RSI(15m): {data['rsi']:.1f}\n"
        f"📝 <b>หมายเหตุ:</b>\n{reason_text}"
    )
    send_telegram(msg)
    print(f"ส่งแจ้งเตือนสำเร็จ ({data['source']}) | {data['signal']} | Risk: {risk}%")
