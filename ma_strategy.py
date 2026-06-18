"""
双均线策略回测 — 最小可运行脚本
标的：002624.SZ | 周期：日 K | 均线：20/60
规则：20 日均线 > 60 日均线时持有，否则空仓
信号后移一天，避免未来函数。
"""

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from alphafeed import AlphaFeed


# —————————————————— 数据获取 ——————————————————

def fetch_data(symbol: str, count: int = 400, period: str = "1d", adjust: str = "forward") -> pd.DataFrame:
    """获取前复权日K线，按 trade_date 排序。"""
    af = AlphaFeed()
    df = af.klines.get(symbol, period=period, count=count, adjust=adjust, to_dataframe=True)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df = df.sort_values("trade_date").reset_index(drop=True)
    return df


# —————————————————— 信号生成 ——————————————————

def generate_signals(df: pd.DataFrame, fast: int = 20, slow: int = 60) -> pd.DataFrame:
    """计算均线、生成信号并 shift 一天。"""
    df = df.copy()
    df["ma_fast"] = df["close"].rolling(window=fast).mean()
    df["ma_slow"] = df["close"].rolling(window=slow).mean()
    # 原始信号：快线 > 慢线
    df["raw_signal"] = (df["ma_fast"] > df["ma_slow"]).astype(int)
    # 后移一天 → 今天收盘后才决策，明天执行
    df["signal"] = df["raw_signal"].shift(1)
    return df


# —————————————————— 绩效计算 ——————————————————

def compute_metrics(df: pd.DataFrame) -> dict:
    """计算累计收益、年化收益、最大回撤、夏普比率。"""
    df = df.dropna(subset=["signal"]).copy()
    # 日收益率 = 信号 * 当日涨跌幅（这里用 close-to-close）
    df["ret"] = df["close"].pct_change()
    df["strategy_ret"] = df["signal"] * df["ret"]
    df["cum_ret"] = (1 + df["strategy_ret"]).cumprod()

    total_return = df["cum_ret"].iloc[-1] - 1
    n_days = len(df)
    annual_return = (1 + total_return) ** (252 / n_days) - 1

    # 最大回撤
    peak = df["cum_ret"].expanding().max()
    drawdown = (df["cum_ret"] - peak) / peak
    max_drawdown = drawdown.min()

    # 夏普
    excess = df["strategy_ret"].mean() - 0.02 / 252  # 假设无风险利率 2%
    sharpe = (excess / df["strategy_ret"].std()) * np.sqrt(252) if df["strategy_ret"].std() > 0 else 0

    return {
        "total_return": total_return,
        "annual_return": annual_return,
        "max_drawdown": max_drawdown,
        "sharpe": sharpe,
        "n_days": n_days,
        "df": df,
    }


# —————————————————— 画图 ——————————————————

def plot_equity(df: pd.DataFrame, symbol: str, path: str = "ma_strategy.png") -> None:
    """绘制净值曲线并保存。"""
    fig, axes = plt.subplots(3, 1, figsize=(14, 10), sharex=True)

    # K 线 + 均线
    ax = axes[0]
    ax.plot(df["trade_date"], df["close"], label="Close", color="black", linewidth=0.8)
    ax.plot(df["trade_date"], df["ma_fast"], label="MA20", linewidth=1)
    ax.plot(df["trade_date"], df["ma_slow"], label="MA60", linewidth=1)
    ax.set_title(f"{symbol} — Dual MA Strategy (MA{20} / MA{60})")
    ax.legend(loc="upper left")
    ax.set_ylabel("Price")

    # 信号
    ax = axes[1]
    ax.plot(df["trade_date"], df["signal"], label="Signal (1=hold)", color="green", linewidth=0.8)
    ax.set_ylabel("Signal")
    ax.set_ylim(-0.2, 1.2)
    ax.legend(loc="upper left")

    # 净值曲线
    ax = axes[2]
    ax.plot(df["trade_date"], df["cum_ret"], label="Strategy NAV", linewidth=1.2)
    ax.axhline(1, color="gray", linestyle="--", linewidth=0.6)
    ax.set_ylabel("NAV")
    ax.set_xlabel("Date")
    ax.legend(loc="upper left")

    plt.tight_layout()
    plt.savefig(path, dpi=120)
    plt.close()
    print(f"净值曲线已保存至 {path}")


# —————————————————— 主流程 ——————————————————

def main():
    SYMBOL = "002624.SZ"
    FAST, SLOW = 20, 60

    print(f"回测标的: {SYMBOL}  |  策略: MA{FAST} / MA{SLOW}")
    print("=" * 55)

    # 1. 数据
    df = fetch_data(SYMBOL, count=400)
    print(f"数据: {len(df)} 根日K, {df['trade_date'].iloc[0].date()} → {df['trade_date'].iloc[-1].date()}")

    # 2. 信号
    df = generate_signals(df, fast=FAST, slow=SLOW)

    # 3. 绩效
    result = compute_metrics(df)

    print(f"有效交易日: {result['n_days']}")
    print(f"累计收益: {result['total_return']:.2%}")
    print(f"年化收益: {result['annual_return']:.2%}")
    print(f"最大回撤: {result['max_drawdown']:.2%}")
    print(f"夏普比率: {result['sharpe']:.2f}")

    # 4. 画图（用 compute_metrics 里加了 cum_ret 的 df）
    plot_equity(result["df"], SYMBOL)


if __name__ == "__main__":
    main()
