from datetime import datetime
import sqlite3
import time
from zoneinfo import ZoneInfo
from nselib import capital_market
import pandas as pd
import os
import requests
import base64,json
from dotenv import load_dotenv
from pathlib import Path
import math

DB_PATH = "nifty50.db"
BASE = Path(__file__).resolve().parent

dotenv_path = BASE / ".env"
if dotenv_path.exists():
    
    load_dotenv(dotenv_path)

def init_db(db_path: str = DB_PATH) -> None:
  """Create the SQLite table if it does not exist."""
  with sqlite3.connect(db_path) as conn:
    conn.execute("""
            CREATE TABLE IF NOT EXISTS stock_prices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                price REAL NOT NULL,
                fetched_at TEXT NOT NULL,
                volume LONG NOT NULL
            )
        """)
    conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_symbol_time 
            ON stock_prices (symbol, fetched_at DESC)
        """)


def fetch_and_store_prices(db_path: str = DB_PATH) -> None:
  """Fetch Nifty 50 constituents and their latest prices via nselib."""
  # 1. Dynamically get the official Nifty 50 symbol list from NSE
  nifty50_df = capital_market.nifty50_equity_list()
  symbols = nifty50_df["Symbol"].dropna().unique().tolist()

  ist_now = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat()
  records = []

  for symbol in symbols:
    try:
      # Fetch last 1 week of price data so it works on weekends/holidays
      df = capital_market.price_volume_data(symbol=symbol, period="1W")

      if df is not None and not df.empty:
        #print(df.head())
        # Clean comma-formatted strings (e.g., '2,950.50') and get the latest row
        raw_price = str(df["ClosePrice"].iloc[-1]).replace(",", "").strip()
        latest_price = round(float(raw_price), 2)
        volume = int(str(df["TotalTradedQuantity"].iloc[-1]).replace(",", "").strip())
        records.append((symbol.upper(), latest_price, ist_now, volume))

      # Small delay to avoid NSE rate-limiting during sequential requests
      time.sleep(0.3)

    except Exception as e:
      print(f"Skipping {symbol} due to fetch error: {e}")

  if records:
    with sqlite3.connect(db_path) as conn:
      conn.executemany(
          "INSERT INTO stock_prices (symbol, price, fetched_at, volume) VALUES (?, ?,"
          " ?, ?)",
          records,
      )
    print(
        f"Successfully saved {len(records)} Nifty 50 prices via nselib at"
        f" {ist_now}"
    )

    SUPA_URL = os.getenv("SUPABASE_URL")
    SUPA_KEY = os.getenv("SUPABASE_SERVICE_KEY")
    
    print(f"Supabase configured: url={bool(SUPA_URL)}, key={bool(SUPA_KEY)}, rows={len(records)}")

    if not (SUPA_URL and SUPA_KEY):
          raise RuntimeError("Missing SUPABASE_URL or SUPABASE_SERVICE_KEY")
    
    print(len(SUPA_KEY), repr(SUPA_KEY[:6]), repr(SUPA_KEY[-3:]))  # catches stray spaces/newlines
    if SUPA_KEY.startswith("eyJ"):
        p = SUPA_KEY.split(".")[1]; p += "=" * (-len(p) % 4)
        print(json.loads(base64.urlsafe_b64decode(p)).get("role"))  # should be "service_role"


   
    
    COLS = ["symbol","price","fetched_at","volume"]
    payload = []
    for r in records:
        row = dict(zip(COLS, r))
        row["fetched_at"] = str(row["fetched_at"])[:10]          # "2026-12-15"
        for k, v in row.items():
            if isinstance(v, float) and math.isnan(v):
                row[k] = None
        payload.append(row)
        # ISO dates, NaN -> null
    #payload = json.loads(records..to_json(orient="records", date_format="iso"))
   
    headers = {
        "apikey": SUPA_KEY,
        "Authorization": f"Bearer {SUPA_KEY}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    for i in range(0, len(payload), 500):
        r = requests.post(
            f"{SUPA_URL.rstrip('/')}/rest/v1/stock_prices?on_conflict=fetched_at,symbol",
            headers=headers, json=payload[i:i+500], timeout=60)
        if not r.ok:
            print("Supabase error:", r.status_code, r.text)
        r.raise_for_status()
        print(f"Upserted batch {i//500 + 1}: {r.status_code}")

  else:
    print(
        "No records fetched. Check network connection or NSE endpoint status."
    )


if __name__ == "__main__":
  init_db()
  fetch_and_store_prices()
