"""
合成行情数据生成器（仅用于离线验证回测链路，不代表真实行情）。

用法：
    python -m macd_strategy.sample_data --out data/sample_day.csv --n 500 --period K_DAY
"""
from __future__ import annotations

import argparse
import os
import numpy as np
import pandas as pd


def generate(n: int = 500, start_price: float = 100.0, period: str = "K_DAY", seed: int = 42) -> pd.DataFrame:
    """生成带趋势与波动的 OHLC 数据，保证 MACD 会产生若干次金叉/死叉。"""
    rng = np.random.default_rng(seed)
    # 漂移项叠加几段不同方向趋势，制造金叉死叉
    trend = np.concatenate([
        np.linspace(0.0008, 0.0015, n // 3),
        np.linspace(0.0010, -0.0015, n // 3),
        np.linspace(-0.0010, 0.0012, n - 2 * (n // 3)),
    ])
    noise = rng.normal(0, 0.012, n)
    rets = trend + noise
    close = start_price * np.cumprod(1 + rets)

    opens = np.concatenate([[start_price], close[:-1]])
    highs = np.maximum(opens, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    lows = np.minimum(opens, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    volume = rng.integers(1_000_000, 5_000_000, n)

    freq = {"K_DAY": "B", "K_60M": "60min", "K_30M": "30min", "K_15M": "15min",
            "K_5M": "5min", "K_1M": "1min", "K_WEEK": "W", "K_MON": "M"}.get(period, "B")
    times = pd.date_range("2022-01-03 09:30:00", periods=n, freq=freq)

    return pd.DataFrame({
        "time_key": times,
        "open": np.round(opens, 3),
        "high": np.round(highs, 3),
        "low": np.round(lows, 3),
        "close": np.round(close, 3),
        "volume": volume,
        "turnover": np.round(close * volume, 2),
    })


def main(argv=None):
    p = argparse.ArgumentParser(description="生成合成行情 CSV，用于离线回测验证")
    p.add_argument("--out", default="data/sample_day.csv")
    p.add_argument("--n", type=int, default=500)
    p.add_argument("--start-price", type=float, default=100.0)
    p.add_argument("--period", default="K_DAY")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args(argv)

    df = generate(args.n, args.start_price, args.period, args.seed)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    df.to_csv(args.out, index=False)
    print(f"已生成 {len(df)} 根 {args.period} K 线 -> {args.out}")


if __name__ == "__main__":
    main()
