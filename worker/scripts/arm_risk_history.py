"""VM1. Reduce complete UTC minute bars to fixed-point daily OHLC, offline only."""

import hashlib
import json
import sys
from pathlib import Path


def reduce_bars(frame):
    import numpy as np

    ts = frame["ts"]
    if (
        str(ts.dt.tz) != "UTC"
        or not ts.dt.floor("min").equals(ts)
        or not frame.symbol.eq("BTCUSDT").all()
        or ts.duplicated().any()
        or not ts.is_monotonic_increasing
    ):
        raise ValueError("invalid market clock")
    x = frame[["open", "high", "low", "close"]]
    if (
        not np.isfinite(x).all().all()
        or (x <= 0).any().any()
        or (x.high < x.max(axis=1)).any()
        or (x.low > x.min(axis=1)).any()
    ):
        raise ValueError("invalid OHLC")
    g = x.groupby(ts.dt.floor("D"))
    bars = g.agg({"open": "first", "high": "max", "low": "min", "close": "last"})
    full = bars[g.size() == 1440]
    prices = (full * 100).round()
    if not np.allclose(full * 100, prices, rtol=0, atol=1e-6):
        raise ValueError("sub-cent input")
    return [[int(t.timestamp()), *map(int, row)] for t, row in prices.iterrows()]


def archive(path):
    import pandas as pd

    with Path(path).open("rb") as f:
        pin = hashlib.file_digest(f, "sha256").hexdigest()
        f.seek(0)
        rows = reduce_bars(pd.read_parquet(f))
        f.seek(0)
        if pin != hashlib.file_digest(f, "sha256").hexdigest():
            raise ValueError("archive changed")
    return {
        "instrument": "BTCUSDT",
        "interval": "UTC day",
        "parquet_sha256": pin,
        "bars": rows,
    }


if __name__ == "__main__":
    print(json.dumps(archive(sys.argv[1]), separators=(",", ":")))
