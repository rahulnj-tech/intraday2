# intraday_screener_final.py
import streamlit as st
import sys
import time
import math

# Try to import required libs and give actionable instruction if missing
missing_libs = []
try:
    import pandas as pd
except Exception:
    missing_libs.append("pandas")
try:
    import numpy as np
except Exception:
    missing_libs.append("numpy")
try:
    import requests
except Exception:
    missing_libs.append("requests")
# yfinance is the one that commonly causes ModuleNotFoundError on deploy
try:
    import yfinance as yf
except Exception:
    missing_libs.append("yfinance")

if missing_libs:
    st.title("⚠️ Missing Python packages")
    st.error(
        "The following Python packages are not installed in this environment:\n\n"
        f"**{', '.join(missing_libs)}**\n\n"
        "If you are running this on Streamlit Cloud, add a `requirements.txt` file in the app folder "
        "with the exact packages below, then redeploy. If running locally, run:\n\n"
        "```\n"
        "pip install -r requirements.txt\n"
        "streamlit run intraday_screener_final.py\n"
        "```\n\n"
        "Required `requirements.txt` contents are shown inside the app and below."
    )
    st.markdown("**Recommended `requirements.txt` (copy & paste exactly):**")
    st.code(
        "\n".join(
            [
                "streamlit",
                "pandas",
                "numpy",
                "requests",
                "yfinance",
                "lxml",
                "urllib3",
            ]
        )
    )
    st.stop()

# If we reach here, all libs are present
import pandas as pd
import numpy as np
import requests
import yfinance as yf

# ----------------- Helpers ----------------- #
@st.cache_data(ttl=86400)
def get_nse500_symbols():
    """
    Fetch NIFTY 500 symbols from NSE archive CSV and append .NS for Yahoo.
    Returns a Python list of symbols like 'RELIANCE.NS'
    """
    url = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
    try:
        r = requests.get(url, timeout=10)
        r.encoding = "utf-8"
        df = pd.read_csv(pd.compat.StringIO(r.text))
        if "Symbol" not in df.columns:
            # fallback: try alternate content
            raise ValueError("NSE CSV format not recognized")
        syms = df["Symbol"].astype(str).str.strip().tolist()
        syms_ns = [s + ".NS" for s in syms if str(s).strip() != ""]
        return syms_ns
    except Exception:
        # very small fallback hardcoded sample to allow the app to run
        sample = [
            "RELIANCE.NS",
            "TCS.NS",
            "INFY.NS",
            "HDFCBANK.NS",
            "ICICIBANK.NS",
            "SBIN.NS",
        ]
        return sample

@st.cache_data(ttl=600)
def fetch_30m_data(symbol, period="7d", interval="30m", max_retries=2):
    """
    Fetch 30m OHLCV for given symbol using yfinance.
    Returns a dataframe or None on error.
    """
    for attempt in range(max_retries):
        try:
            df = yf.download(symbol, period=period, interval=interval, progress=False, threads=False)
            if df is None or df.empty:
                time.sleep(1)
                continue
            df = df.dropna()
            return df
        except Exception:
            time.sleep(1)
            continue
    return None

# ----------------- App UI ----------------- #
st.set_page_config(page_title="Tight Range Intraday Screener (30m)", layout="wide")
st.title("📈 Tight Range Intraday Screener — 30 min (NSE 500)")
st.markdown(
    """
**Filters:**
- Universe: NIFTY 500 (auto-fetched)  
- Candle timeframe: **30 minutes**  
- Tight range: **High − Low = 0.30% to 0.40% of CMP**  
- EMA 21 support: **CMP within ±0.5% of EMA21**  
- Volume: **Latest volume > 20-period average (SMA)**  
"""
)

# Controls
col1, col2, col3 = st.columns([1, 1, 1])
with col1:
    max_stocks = st.number_input("Max stocks to scan (to avoid rate limits)", min_value=20, max_value=500, value=200, step=10)
with col2:
    period_days = st.selectbox("History period for 30m candles", options=["5d", "7d", "10d"], index=1)
with col3:
    run_button = st.button("Run Scan")

st.write("⚠️ Tip: Scanning all 500 symbols may take several minutes and can hit Yahoo/NSE throttling. Use a smaller `max stocks` for faster results.")

# When user hits run
if run_button:
    symbols = get_nse500_symbols()[:int(max_stocks)]
    progress = st.progress(0)
    status_text = st.empty()
    results = []

    for idx, sym in enumerate(symbols):
        status_text.info(f"Fetching {sym} ({idx+1}/{len(symbols)})")
        df = fetch_30m_data(sym, period=period_days, interval="30m")
        # basic sanity checks
        if df is None or len(df) < 30:
            progress.progress((idx + 1) / len(symbols))
            continue

        # indicators
        df["EMA21"] = df["Close"].ewm(span=21, adjust=False).mean()
        df["Vol20"] = df["Volume"].rolling(20).mean()

        latest = df.iloc[-1]
        try:
            high = float(latest["High"])
            low = float(latest["Low"])
            close = float(latest["Close"])
            ema21 = float(latest["EMA21"])
            vol = float(latest["Volume"])
            vol20 = float(latest["Vol20"])
        except Exception:
            progress.progress((idx + 1) / len(symbols))
            continue

        # calculations
        if close == 0 or math.isnan(close) or math.isnan(ema21) or math.isnan(vol20):
            progress.progress((idx + 1) / len(symbols))
            continue

        range_pct = ((high - low) / close) * 100
        ema_dist_pct = abs(close - ema21) / ema21 * 100 if ema21 != 0 else 999

        cond_range = (0.30 <= range_pct <= 0.40)
        cond_ema = (ema_dist_pct <= 0.50)
        cond_vol = (vol > vol20)

        if cond_range and cond_ema and cond_vol:
            results.append(
                {
                    "Symbol": sym.replace(".NS", ""),
                    "CMP": round(close, 2),
                    "Range%": round(range_pct, 3),
                    "EMA21 Dist%": round(ema_dist_pct, 3),
                    "Volume": int(vol),
                    "AvgVol20": int(vol20) if not math.isnan(vol20) else None,
                }
            )

        progress.progress((idx + 1) / len(symbols))
        # polite delay to reduce throttling
        time.sleep(0.15)

    status_text.success("Scan complete")
    if results:
        df_out = pd.DataFrame(results).sort_values(by="Range%", ascending=True)
        st.subheader(f"Results — {len(df_out)} stocks found")
        st.dataframe(df_out.reset_index(drop=True))
        csv = df_out.to_csv(index=False)
        st.download_button("Download CSV", csv, file_name="tight_range_results.csv")
    else:
        st.info("No stocks matched the criteria in this run.")

    st.markdown("---")
    st.markdown("If you still see `ModuleNotFoundError: yfinance`, make sure `yfinance` is listed in `requirements.txt` (see instructions above).")
