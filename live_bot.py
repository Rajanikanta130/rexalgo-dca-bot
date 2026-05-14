import os
import time
import json
import uuid
import requests
import urllib.request
import urllib.parse
import traceback
from datetime import datetime
import pandas as pd
import numpy as np
from dotenv import load_dotenv

load_dotenv()

# ============================================================
# CONFIGURATION
# ============================================================
WEBHOOK_URL = os.getenv("REXALGO_WEBHOOK_URL")
if not WEBHOOK_URL:
    print("WARNING: REXALGO_WEBHOOK_URL not found in .env file.")

SYMBOLS = ["BTCUSDT", "ETHUSDT"]
POLL_INTERVAL_SEC = 60 * 5  # 5 minutes

TP_PCT = 1.5
SO_DROPS = [2.0, 4.0, 8.0]
SO_MULTIPLIERS = [2, 4, 8]
BASE_ORDER_SIZE = 15.0
LEVERAGE = 10

STATE_FILE = "bot_state.json"

# ============================================================
# STATE MANAGEMENT
# ============================================================
def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading state: {e}")
    
    # Default initial state
    return {
        sym: {
            "in_trade": False,
            "avg_price": 0.0,
            "total_qty": 0.0,
            "so_index": 0,
            "margin_used": 0.0
        } for sym in SYMBOLS
    }

def save_state(state):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump(state, f, indent=4)
    except Exception as e:
        print(f"Error saving state: {e}")

# ============================================================
# DATA FETCHING & INDICATORS
# ============================================================
def fetch_klines(symbol, interval, limit=200):
    url = f"https://api.bybit.com/v5/market/kline?category=linear&symbol={symbol}&interval={interval}&limit={limit}"
    resp = requests.get(url, timeout=10)
    data = resp.json()
    if data.get("retCode") != 0 or not data.get("result", {}).get("list"):
        return None
        
    klines = data["result"]["list"]
    klines.reverse()  # Bybit returns newest first, reverse to chronological
    
    df = pd.DataFrame(klines).iloc[:, :6]
    df.columns = ["time", "open", "high", "low", "close", "volume"]
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = df[c].astype(float)
    df["time"] = pd.to_datetime(df["time"].astype(int), unit="ms")
    return df

def get_current_indicators(symbol):
    # Fetch 4H data for EMA 200 (need at least 200 candles)
    df_4h = fetch_klines(symbol, "240", limit=250)
    if df_4h is None: return None, None
    df_4h["ema200"] = df_4h["close"].ewm(span=200, adjust=False).mean()
    current_ema200 = df_4h["ema200"].iloc[-1]
    
    # Fetch 5M data for RSI (need at least 14 candles)
    df_5m = fetch_klines(symbol, "5", limit=50)
    if df_5m is None: return None, None
    
    delta = df_5m["close"].diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss
    df_5m["rsi"] = 100 - (100 / (1 + rs))
    
    current_rsi = df_5m["rsi"].iloc[-1]
    current_price = df_5m["close"].iloc[-1]
    
    return {
        "price": current_price,
        "ema200": current_ema200,
        "rsi": current_rsi
    }

# ============================================================
# WEBHOOK TRIGGER
# ============================================================
def send_rexalgo_signal(action, symbol, side="long"):
    if not WEBHOOK_URL:
        print(f"  [SIMULATED SIGNAL] {action.upper()} {symbol}")
        return True
        
    payload = {
        "idempotency_key": str(uuid.uuid4()),
        "action": action,
        "symbol": symbol,
        "side": side,
        "order_type": "MARKET"
    }
    
    req = urllib.request.Request(WEBHOOK_URL, method="POST")
    req.add_header('Content-Type', 'application/json')
    data = json.dumps(payload).encode('utf-8')
    
    try:
        response = urllib.request.urlopen(req, data=data, timeout=10)
        print(f"  [WEBHOOK SUCCESS] {action.upper()} {symbol} sent to RexAlgo!")
        return True
    except Exception as e:
        print(f"  [WEBHOOK FAILED] {action.upper()} {symbol} - Error: {e}")
        return False

# ============================================================
# MAIN BOT LOGIC
# ============================================================
def process_symbol(symbol, state):
    print(f"\nEvaluating {symbol}...")
    try:
        inds = get_current_indicators(symbol)
        if not inds:
            print("  Failed to fetch indicators.")
            return

        price = inds["price"]
        ema200 = inds["ema200"]
        rsi = inds["rsi"]
        
        print(f"  Price: {price:.2f} | 4H EMA200: {ema200:.2f} | 5M RSI: {rsi:.2f}")
        
        sym_state = state[symbol]
        
        if not sym_state["in_trade"]:
            # ENTRY CONDITION
            if rsi < 30 and price > ema200:
                print(f"  *** ENTRY SIGNAL TRIGGERED! ***")
                if send_rexalgo_signal("open", symbol):
                    sym_state["in_trade"] = True
                    sym_state["avg_price"] = price
                    sym_state["margin_used"] = BASE_ORDER_SIZE
                    sym_state["total_qty"] = (BASE_ORDER_SIZE * LEVERAGE) / price
                    sym_state["so_index"] = 0
                    save_state(state)
            else:
                print("  No entry condition met.")
                
        else:
            # IN TRADE - CHECK EXITS & SAFETY ORDERS
            avg_price = sym_state["avg_price"]
            total_qty = sym_state["total_qty"]
            so_index = sym_state["so_index"]
            margin_used = sym_state["margin_used"]
            
            print(f"  In Trade | Avg: {avg_price:.2f} | PnL: {((price - avg_price) / avg_price * 100):.2f}% | SO: {so_index}/3")
            
            # 1. BAILOUT CONDITION
            if price < ema200:
                print(f"  *** BAILOUT TRIGGERED! Price dropped below 4H EMA. ***")
                if send_rexalgo_signal("close", symbol):
                    sym_state["in_trade"] = False
                    save_state(state)
                return

            # 2. TAKE PROFIT CONDITION
            tp_price = avg_price * (1 + TP_PCT/100)
            if price >= tp_price:
                print(f"  *** TAKE PROFIT HIT! ***")
                if send_rexalgo_signal("close", symbol):
                    sym_state["in_trade"] = False
                    save_state(state)
                return
                
            # 3. SAFETY ORDER CONDITION
            if so_index < len(SO_DROPS):
                so_price = avg_price * (1 - SO_DROPS[so_index]/100)
                if price <= so_price:
                    print(f"  *** SAFETY ORDER #{so_index+1} TRIGGERED! ***")
                    if send_rexalgo_signal("open", symbol):
                        so_margin = BASE_ORDER_SIZE * SO_MULTIPLIERS[so_index]
                        so_qty = (so_margin * LEVERAGE) / so_price
                        
                        total_value = (total_qty * avg_price) + (so_qty * price)
                        sym_state["total_qty"] += so_qty
                        sym_state["avg_price"] = total_value / sym_state["total_qty"]
                        sym_state["margin_used"] += so_margin
                        sym_state["so_index"] += 1
                        save_state(state)
    except Exception as e:
        print(f"  Error processing {symbol}:")
        traceback.print_exc()

def main():
    print("=" * 60)
    print("Starting Live DCA Webhook Bot for RexAlgo")
    print(f"Pairs: {', '.join(SYMBOLS)}")
    print(f"Checking every {POLL_INTERVAL_SEC} seconds.")
    print("=" * 60)
    
    state = load_state()
    save_state(state) # Ensure file is created
    
    while True:
        now = datetime.now()
        print(f"\n--- Cycle at {now.strftime('%Y-%m-%d %H:%M:%S')} ---")
        
        for symbol in SYMBOLS:
            process_symbol(symbol, state)
            
        print(f"\nSleeping for {POLL_INTERVAL_SEC} seconds...")
        time.sleep(POLL_INTERVAL_SEC)

if __name__ == "__main__":
    main()
