import os

from twelvedata import TDClient

api_key = os.getenv("TWELVEDATA_API_KEY")
if not api_key:
    raise RuntimeError("Set TWELVEDATA_API_KEY before running this test")

td = TDClient(apikey=api_key)
ts = td.time_series(symbol="NDX",
    interval="1min",
    outputsize=5,)
df = ts.as_pandas()
print(df)
