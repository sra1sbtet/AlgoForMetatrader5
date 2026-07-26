import yfinance as yf
df = yf.download("^NDX", interval="15m", period="5d")
print(df.columns)
df[["open", "high", "low", "close", "volume"]] = df[["Open", "High", "Low", "Close", "Volume"]]
df = df[["open", "high", "low", "close", "volume"]]
print(df.tail(60))