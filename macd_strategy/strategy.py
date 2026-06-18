"""
MACD 交易信号生成（纯逻辑，不依赖 futu）。

约定：
- cross  ：DIF 上穿 DEA -> 金叉买入；DIF 下穿 DEA -> 死叉卖出/平仓。
- zero_cross：金叉且 DIF>0（零轴上方）才买入；死叉或 DIF<0 才平仓（更保守，过滤震荡）。

为避免“未来函数”：
- 在第 t 根 K 线收盘后才能确认 t 根的金叉/死叉；
- 因此目标仓位 target_position 表示“从下一根 K 线开始应持有的仓位”；
- 回测/实盘据此在 t+1 开盘（或下一 tick）成交。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators


def _cross_signals(dif: pd.Series, dea: pd.Series) -> pd.Series:
    """返回每根 K 线的交叉事件：+1 金叉，-1 死叉，0 无交叉。"""
    diff = dif - dea
    prev = diff.shift(1)
    golden = (prev <= 0) & (diff > 0)   # 由下向上穿越 -> 金叉
    death = (prev >= 0) & (diff < 0)    # 由上向下穿越 -> 死叉
    sig = pd.Series(0, index=dif.index, dtype=int)
    sig[golden] = 1
    sig[death] = -1
    return sig


def generate_signals(
    df: pd.DataFrame,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
    signal_mode: str = "cross",
    allow_short: bool = False,
    price_col: str = "close",
) -> pd.DataFrame:
    """
    计算 MACD 并生成目标仓位。

    返回的 DataFrame 在入参基础上追加列：
        dif, dea, macd       —— MACD 指标
        cross                —— 交叉事件（+1 金叉 / -1 死叉 / 0）
        target_position      —— 该 K 线收盘后“应持有”的目标仓位（1 多 / 0 空仓 / -1 做空）
        signal               —— 实际执行仓位 = target_position.shift(1)，避免未来函数
    """
    out = indicators.append_macd(df, price_col=price_col, fast=fast, slow=slow, signal=signal)
    out["cross"] = _cross_signals(out["dif"], out["dea"])

    # 由交叉事件推导“持续持仓状态”
    raw = pd.Series(np.nan, index=out.index, dtype="float64")

    if signal_mode == "zero_cross":
        # 仅零轴上方金叉做多；死叉或 DIF 跌破零轴平仓
        long_entry = (out["cross"] == 1) & (out["dif"] > 0)
        exit_long = (out["cross"] == -1) | (out["dif"] < 0)
        raw[long_entry] = 1.0
        raw[exit_long] = 0.0
        if allow_short:
            short_entry = (out["cross"] == -1) & (out["dif"] < 0)
            cover = (out["cross"] == 1) | (out["dif"] > 0)
            raw[short_entry] = -1.0
            raw[cover] = 0.0
    else:  # "cross"：标准金叉/死叉
        raw[out["cross"] == 1] = 1.0
        if allow_short:
            raw[out["cross"] == -1] = -1.0
        else:
            raw[out["cross"] == -1] = 0.0

    # 状态向前填充：金叉后一直持有，直到出现反向信号
    target = raw.ffill().fillna(0.0)
    out["target_position"] = target.astype(float)

    # 执行仓位后移一根，确保用“已收盘”的信号在下一根成交（防未来函数）
    out["signal"] = out["target_position"].shift(1).fillna(0.0)
    return out


def latest_decision(
    df: pd.DataFrame,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
    signal_mode: str = "cross",
    allow_short: bool = False,
    price_col: str = "close",
) -> dict:
    """
    供实盘使用：根据最近 N 根“已收盘”K 线，给出最新一根确认的交叉与目标仓位。

    返回 dict：
        cross           最新一根 K 线的交叉事件（+1/-1/0）
        target_position 据此应持有的目标仓位
        dif, dea, macd  最新指标值
        time            最新 K 线时间（若存在 time_key 列）
    """
    sig = generate_signals(
        df, fast=fast, slow=slow, signal=signal,
        signal_mode=signal_mode, allow_short=allow_short, price_col=price_col,
    )
    last = sig.iloc[-1]
    return {
        "cross": int(last["cross"]),
        "target_position": float(last["target_position"]),
        "dif": float(last["dif"]),
        "dea": float(last["dea"]),
        "macd": float(last["macd"]),
        "time": (df["time_key"].iloc[-1] if "time_key" in df.columns else None),
        "close": float(last[price_col]),
    }
