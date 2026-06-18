"""
事件驱动回测引擎。

特性：
- 信号在第 t 根 K 线收盘确认，在第 t+1 根 K 线**开盘价**成交（防未来函数）；
- 计入手续费（双边）与滑点；
- 逐 bar 记录净值曲线，逐笔记录成交，配对计算每轮平仓盈亏；
- 输出绩效指标、净值/回撤图、成交流水 CSV。

仓位模型：本策略不加仓/不分批，持仓只在「满仓多 / 空仓 / 满仓空」之间切换，
因此用「单一净持仓 + 平均成本」即可精确计算每轮平仓的已实现盈亏。
"""
from __future__ import annotations

import os
import numpy as np
import pandas as pd

from . import strategy, performance
from .config import StrategyConfig, bars_per_year


def run_backtest(df: pd.DataFrame, cfg: StrategyConfig) -> dict:
    """
    在历史 K 线 df（含 time_key/open/high/low/close）上运行 MACD 回测。

    返回 dict：df（明细）、equity（净值）、trades（成交流水）、
    closed_trades（含平仓 pnl）、metrics（绩效）、benchmark（买入持有基准）。
    """
    if df is None or len(df) < cfg.slow + cfg.signal + 2:
        raise ValueError("K 线数量不足以计算 MACD，请增加回测区间或减小周期参数")

    sig = strategy.generate_signals(
        df, fast=cfg.fast, slow=cfg.slow, signal=cfg.signal,
        signal_mode=cfg.signal_mode, allow_short=cfg.allow_short,
    ).reset_index(drop=True)

    lot = max(1, int(cfg.trade_lot_size))
    fee_rate = cfg.commission_rate
    slip = cfg.slippage_bps / 10_000.0
    fixed_unit = lot * max(1, int(cfg.lots))  # fixed 模式每个方向的满仓股数

    cash = cfg.initial_cash
    shares = 0.0       # 当前持仓股数（做空为负）
    avg_cost = 0.0     # 当前持仓平均成本价
    equity_curve = []
    trades = []

    closes = sig["close"].values
    opens = sig["open"].values if "open" in sig.columns else closes
    target = sig["target_position"].values

    def fee(amount: float) -> float:
        return max(abs(amount) * fee_rate, cfg.min_commission) if amount else 0.0

    def target_unit(equity_now: float, price: float) -> float:
        """根据仓位模式计算满仓股数（向下取整到整手）。"""
        if cfg.position_sizing == "fixed":
            return float(fixed_unit)
        if price <= 0:
            return 0.0
        affordable = (equity_now * cfg.position_pct) / price
        return float(int(affordable // lot) * lot)

    def sign(x: float) -> int:
        return int(x > 0) - int(x < 0)

    def do_fill(i, delta, price_open):
        """执行一笔成交并记录流水，返回本次已实现盈亏（扣费后）。"""
        nonlocal cash, shares, avg_cost
        exec_price = price_open * (1 + slip) if delta > 0 else price_open * (1 - slip)
        trade_amount = exec_price * abs(delta)
        commission = fee(trade_amount)
        side = "BUY" if delta > 0 else "SELL"
        cash += (-trade_amount - commission) if delta > 0 else (trade_amount - commission)
        shares, avg_cost, realized = _apply_fill(shares, avg_cost, delta, exec_price)
        net = (realized - commission) if realized != 0 else 0.0
        trades.append({
            "time_key": sig["time_key"].iloc[i] if "time_key" in sig.columns else i,
            "side": side,
            "price": round(float(exec_price), 4),
            "qty": abs(float(delta)),
            "commission": round(float(commission), 2),
            "position_after": float(shares),
            "cash_after": round(float(cash), 2),
            "pnl": round(float(net), 2),
        })

    prev_target = 0.0
    for i in range(len(sig)):
        price_open = opens[i]
        price_close = closes[i]

        # 仅当「目标仓位状态」相对当前持仓发生方向性变化时才交易（防 churn）：
        #   建仓时一次性按仓位模式定量，持仓期间股数保持不变，直到反向信号清仓。
        desired_sign = sign(prev_target) if (prev_target >= 0 or cfg.allow_short) else 0
        cur_sign = sign(shares)
        if desired_sign != cur_sign and not np.isnan(price_open):
            # 1) 若持有仓位且方向需要改变 -> 先平掉现有仓位
            if cur_sign != 0:
                do_fill(i, -shares, price_open)
            # 2) 若目标为多/空 -> 按建仓时点权益定量开仓
            if desired_sign != 0:
                cur_equity = cash  # 平仓后已全为现金
                unit = target_unit(cur_equity, price_open)
                if unit > 0:
                    do_fill(i, desired_sign * unit, price_open)

        equity_curve.append(cash + shares * price_close)
        prev_target = target[i]

    equity = pd.Series(equity_curve, index=sig.index, name="equity")
    trades_df = pd.DataFrame(trades)
    closed = (trades_df[trades_df["pnl"] != 0] if len(trades_df) else trades_df)

    ppy = cfg.bars_per_year or bars_per_year(cfg.kl_period)
    metrics = performance.compute_metrics(
        equity, periods_per_year=ppy, risk_free_rate=cfg.risk_free_rate, trades=closed,
    )

    benchmark = pd.Series((closes / closes[0]) * cfg.initial_cash, index=sig.index, name="benchmark")

    return {
        "df": sig,
        "equity": equity,
        "trades": trades_df,
        "closed_trades": closed,
        "metrics": metrics,
        "benchmark": benchmark,
    }


def _apply_fill(shares: float, avg_cost: float, delta: float, price: float):
    """
    将一笔成交（带符号 delta）作用到「净持仓 + 平均成本」上。
    返回 (新持仓, 新平均成本, 已实现盈亏)。
    """
    realized = 0.0
    new_shares = shares + delta

    if shares == 0 or np.sign(shares) == np.sign(delta):
        # 开仓 / 同向加仓：更新加权平均成本
        total_cost = avg_cost * abs(shares) + price * abs(delta)
        avg_cost = total_cost / abs(new_shares) if new_shares != 0 else 0.0
    else:
        # 反向：先平旧仓
        close_qty = min(abs(shares), abs(delta))
        if shares > 0:      # 平多
            realized = (price - avg_cost) * close_qty
        else:               # 平空
            realized = (avg_cost - price) * close_qty
        if abs(delta) > abs(shares):
            # 反手开新仓
            avg_cost = price
        elif new_shares == 0:
            avg_cost = 0.0
        # 否则部分平仓，avg_cost 不变（本策略不会出现部分平仓，但保留通用性）

    return new_shares, avg_cost, realized


def save_outputs(result: dict, cfg: StrategyConfig, tag: str = "backtest") -> dict:
    """保存绩效报告、成交流水 CSV、净值曲线图，返回各文件路径。"""
    os.makedirs(cfg.output_dir, exist_ok=True)
    base = os.path.join(cfg.output_dir, f"{tag}_{cfg.code.replace('.', '_')}_{cfg.kl_period}")

    report_txt = performance.format_report(
        result["metrics"],
        title=f"MACD 回测 | {cfg.code} | {cfg.kl_period} | {cfg.fast}/{cfg.slow}/{cfg.signal}",
    )
    report_path = f"{base}_report.txt"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report_txt)

    trades_path = f"{base}_trades.csv"
    result["trades"].to_csv(trades_path, index=False)

    equity_path = f"{base}_equity.csv"
    eq = result["df"][["time_key"]].copy() if "time_key" in result["df"].columns else pd.DataFrame(index=result["equity"].index)
    eq["equity"] = result["equity"].values
    eq.to_csv(equity_path, index=False)

    plot_path = performance.plot_backtest(
        result["df"], result["equity"],
        title=f"MACD Backtest | {cfg.code} | {cfg.kl_period}",
        path=f"{base}.png", benchmark=result.get("benchmark"),
    )

    return {"report": report_path, "trades": trades_path, "equity": equity_path, "plot": plot_path}
