"""
收益统计与可视化（纯 pandas/numpy/matplotlib，不依赖 futu）。

可同时服务于：
- 回测：传入逐 bar 的净值/收益序列与成交流水；
- 实盘复盘：传入由富途历史成交还原出的平仓盈亏序列。
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def compute_metrics(
    equity: pd.Series,
    periods_per_year: int = 252,
    risk_free_rate: float = 0.02,
    trades: "pd.DataFrame | None" = None,
) -> dict:
    """
    根据净值曲线 equity（已按时间排序、首值为初始资金）计算绩效指标。

    trades（可选）：成交/平仓流水，含 'pnl' 列时用于统计胜率、盈亏比等。
    """
    equity = equity.dropna().astype(float)
    metrics: dict = {}
    if len(equity) < 2:
        return {"error": "净值序列长度不足，无法统计"}

    rets = equity.pct_change().dropna()
    total_return = equity.iloc[-1] / equity.iloc[0] - 1.0
    n = len(rets)
    years = n / periods_per_year if periods_per_year else 0
    annual_return = (1 + total_return) ** (1 / years) - 1 if years > 0 else np.nan

    vol = rets.std()
    annual_vol = vol * np.sqrt(periods_per_year)

    # 夏普：超额收益 / 波动
    rf_per_period = risk_free_rate / periods_per_year
    excess = rets - rf_per_period
    sharpe = (excess.mean() / vol * np.sqrt(periods_per_year)) if vol > 0 else np.nan

    # 索提诺：仅惩罚下行波动
    downside = rets[rets < 0]
    downside_vol = downside.std()
    sortino = (excess.mean() / downside_vol * np.sqrt(periods_per_year)) if downside_vol > 0 else np.nan

    # 最大回撤
    peak = equity.cummax()
    drawdown = equity / peak - 1.0
    max_drawdown = drawdown.min()
    calmar = (annual_return / abs(max_drawdown)) if max_drawdown < 0 else np.nan

    metrics.update({
        "initial_equity": float(equity.iloc[0]),
        "final_equity": float(equity.iloc[-1]),
        "total_return": float(total_return),
        "annual_return": float(annual_return) if pd.notna(annual_return) else np.nan,
        "annual_volatility": float(annual_vol),
        "sharpe": float(sharpe) if pd.notna(sharpe) else np.nan,
        "sortino": float(sortino) if pd.notna(sortino) else np.nan,
        "max_drawdown": float(max_drawdown),
        "calmar": float(calmar) if pd.notna(calmar) else np.nan,
        "n_periods": int(n),
    })

    # 交易级统计
    if trades is not None and len(trades) > 0 and "pnl" in trades.columns:
        pnl = trades["pnl"].dropna()
        wins = pnl[pnl > 0]
        losses = pnl[pnl < 0]
        metrics.update({
            "num_trades": int(len(pnl)),
            "win_rate": float(len(wins) / len(pnl)) if len(pnl) else np.nan,
            "avg_win": float(wins.mean()) if len(wins) else 0.0,
            "avg_loss": float(losses.mean()) if len(losses) else 0.0,
            "profit_factor": float(wins.sum() / abs(losses.sum())) if losses.sum() != 0 else np.nan,
            "total_pnl": float(pnl.sum()),
        })

    return metrics


def format_report(metrics: dict, title: str = "策略绩效报告") -> str:
    """把指标 dict 格式化为可读的中文文本报告。"""
    if "error" in metrics:
        return f"{title}\n{'=' * 50}\n{metrics['error']}"

    lines = [title, "=" * 50]
    pct = lambda x: f"{x:.2%}" if pd.notna(x) else "N/A"
    num = lambda x: f"{x:,.2f}" if pd.notna(x) else "N/A"

    lines.append(f"初始资金        : {num(metrics['initial_equity'])}")
    lines.append(f"期末净值        : {num(metrics['final_equity'])}")
    lines.append(f"累计收益        : {pct(metrics['total_return'])}")
    lines.append(f"年化收益        : {pct(metrics['annual_return'])}")
    lines.append(f"年化波动        : {pct(metrics['annual_volatility'])}")
    lines.append(f"夏普比率        : {num(metrics['sharpe'])}")
    lines.append(f"索提诺比率      : {num(metrics['sortino'])}")
    lines.append(f"最大回撤        : {pct(metrics['max_drawdown'])}")
    lines.append(f"卡玛比率        : {num(metrics['calmar'])}")
    lines.append(f"统计 bar 数     : {metrics['n_periods']}")

    if "num_trades" in metrics:
        lines.append("-" * 50)
        lines.append(f"成交笔数(平仓)  : {metrics['num_trades']}")
        lines.append(f"胜率            : {pct(metrics['win_rate'])}")
        lines.append(f"平均盈利        : {num(metrics['avg_win'])}")
        lines.append(f"平均亏损        : {num(metrics['avg_loss'])}")
        lines.append(f"盈亏比(PF)      : {num(metrics['profit_factor'])}")
        lines.append(f"累计已实现盈亏  : {num(metrics['total_pnl'])}")
    lines.append("=" * 50)
    return "\n".join(lines)


def plot_backtest(
    df: pd.DataFrame,
    equity: pd.Series,
    title: str = "MACD 策略回测",
    path: str = "macd_backtest.png",
    benchmark: "pd.Series | None" = None,
) -> str:
    """
    绘制四联图：价格+信号、MACD、净值曲线、回撤。df 需含 close/dif/dea/macd/signal。
    返回保存路径。
    """
    import matplotlib
    matplotlib.use("Agg")  # 无界面服务器环境
    import matplotlib.pyplot as plt

    x = df["time_key"] if "time_key" in df.columns else df.index

    fig, axes = plt.subplots(4, 1, figsize=(15, 13), sharex=True,
                             gridspec_kw={"height_ratios": [3, 1.5, 2, 1]})

    # 1) 价格 + 买卖点
    ax = axes[0]
    ax.plot(x, df["close"], color="black", linewidth=0.9, label="Close")
    buys = df[df["signal"].diff() > 0]
    sells = df[df["signal"].diff() < 0]
    bx = buys["time_key"] if "time_key" in df.columns else buys.index
    sx = sells["time_key"] if "time_key" in df.columns else sells.index
    ax.scatter(bx, buys["close"], marker="^", color="red", s=60, label="Buy", zorder=5)
    ax.scatter(sx, sells["close"], marker="v", color="green", s=60, label="Sell", zorder=5)
    ax.set_title(title)
    ax.set_ylabel("Price")
    ax.legend(loc="upper left")
    ax.grid(alpha=0.3)

    # 2) MACD
    ax = axes[1]
    ax.plot(x, df["dif"], label="DIF", linewidth=0.9, color="#1f77b4")
    ax.plot(x, df["dea"], label="DEA", linewidth=0.9, color="#ff7f0e")
    colors = ["red" if v >= 0 else "green" for v in df["macd"]]
    ax.bar(x, df["macd"], color=colors, width=0.8, alpha=0.6, label="MACD")
    ax.axhline(0, color="gray", linewidth=0.6)
    ax.set_ylabel("MACD")
    ax.legend(loc="upper left")
    ax.grid(alpha=0.3)

    # 3) 净值曲线
    ax = axes[2]
    eq_norm = equity / equity.iloc[0]
    ax.plot(x, eq_norm, label="Strategy NAV", linewidth=1.2, color="#d62728")
    if benchmark is not None:
        bench_norm = benchmark / benchmark.iloc[0]
        ax.plot(x, bench_norm, label="Buy & Hold", linewidth=1.0, color="gray", alpha=0.8)
    ax.axhline(1, color="gray", linestyle="--", linewidth=0.6)
    ax.set_ylabel("NAV")
    ax.legend(loc="upper left")
    ax.grid(alpha=0.3)

    # 4) 回撤
    ax = axes[3]
    peak = equity.cummax()
    dd = equity / peak - 1.0
    ax.fill_between(x, dd, 0, color="green", alpha=0.4)
    ax.set_ylabel("Drawdown")
    ax.set_xlabel("Time")
    ax.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return path
