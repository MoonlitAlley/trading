"""
技术指标计算（纯 pandas/numpy，不依赖 futu，可独立单测）。

MACD（指数平滑异同移动平均线）标准定义：
    EMA_fast = EMA(close, fast)          默认 fast = 12
    EMA_slow = EMA(close, slow)          默认 slow = 26
    DIF      = EMA_fast - EMA_slow       （快慢线之差，又称 MACD 线）
    DEA      = EMA(DIF, signal)          默认 signal = 9（信号线，又称 MACD 的 EMA）
    MACD     = (DIF - DEA) * 2           （柱状图 / 能量柱）

说明：
- EMA 采用 adjust=False 的递归算法，与同花顺/富途/通达信等行情软件口径一致。
- DIF 上穿 DEA 为金叉（看多）；DIF 下穿 DEA 为死叉（看空）。
"""
from __future__ import annotations

import pandas as pd


def ema(series: pd.Series, span: int) -> pd.Series:
    """指数移动平均（递归口径，adjust=False，与行情软件一致）。"""
    return series.ewm(span=span, adjust=False).mean()


def macd(
    close: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> pd.DataFrame:
    """计算 MACD，返回包含 dif / dea / macd 三列的 DataFrame（索引与 close 对齐）。"""
    if fast <= 0 or slow <= 0 or signal <= 0:
        raise ValueError("MACD 周期必须为正整数")
    if fast >= slow:
        raise ValueError(f"快线周期 fast({fast}) 应当小于慢线周期 slow({slow})")

    ema_fast = ema(close, fast)
    ema_slow = ema(close, slow)
    dif = ema_fast - ema_slow
    dea = ema(dif, signal)
    hist = (dif - dea) * 2.0

    return pd.DataFrame(
        {
            "dif": dif,
            "dea": dea,
            "macd": hist,
        },
        index=close.index,
    )


def append_macd(
    df: pd.DataFrame,
    price_col: str = "close",
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> pd.DataFrame:
    """在原始 K 线 DataFrame 上追加 dif/dea/macd 三列，返回新的 DataFrame。"""
    out = df.copy()
    macd_df = macd(out[price_col], fast=fast, slow=slow, signal=signal)
    out["dif"] = macd_df["dif"].values
    out["dea"] = macd_df["dea"].values
    out["macd"] = macd_df["macd"].values
    return out
