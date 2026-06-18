"""
实盘 / 模拟盘收益统计（复盘）。

数据来源（富途交易接口）：
- accinfo_query        账户资产净值、现金、购买力
- position_list_query  当前持仓与浮动盈亏（未实现）
- history_deal_list_query 历史成交（仅真实环境支持）-> FIFO 配对算已实现盈亏
  模拟环境用 deal_list_query 获取当日成交做近似统计。

注：真实环境的历史成交查询区间最长 90 天。
"""
from __future__ import annotations

import pandas as pd

from .config import StrategyConfig


def _require_futu():
    try:
        import futu
        return futu
    except ImportError as e:  # pragma: no cover
        raise ImportError("未安装 futu-api，无法查询账户。请先 pip install futu-api") from e


def fifo_realized_pnl(deals: pd.DataFrame) -> pd.DataFrame:
    """
    用 FIFO 把成交配对成一轮轮平仓，计算每笔平仓的已实现盈亏。
    deals 需含列：code, trd_side, qty, price, create_time。
    返回每个 code 的平仓盈亏明细。
    """
    if deals is None or len(deals) == 0:
        return pd.DataFrame(columns=["code", "close_time", "qty", "open_price", "close_price", "pnl"])

    deals = deals.copy()
    deals["create_time"] = pd.to_datetime(deals["create_time"])
    deals = deals.sort_values("create_time")
    rows = []
    books: dict = {}  # code -> list[[qty, price]]（带方向）

    for _, d in deals.iterrows():
        code = d["code"]
        side = str(d["trd_side"]).upper()
        qty = float(d["qty"]) * (1 if "BUY" in side else -1)
        price = float(d["price"])
        book = books.setdefault(code, [])

        if not book or _sign(book[0][0]) == _sign(qty):
            book.append([qty, price])
            continue

        remaining = qty
        while remaining != 0 and book and _sign(book[0][0]) != _sign(remaining):
            lot_qty, lot_price = book[0]
            matched = min(abs(lot_qty), abs(remaining))
            # 多头平仓：close 价 - 开仓价；空头相反
            if lot_qty > 0:
                pnl = (price - lot_price) * matched
            else:
                pnl = (lot_price - price) * matched
            rows.append({
                "code": code,
                "close_time": d["create_time"],
                "qty": matched,
                "open_price": lot_price,
                "close_price": price,
                "pnl": pnl,
            })
            if matched >= abs(lot_qty):
                book.pop(0)
            else:
                book[0][0] = lot_qty - _sign(lot_qty) * matched
            remaining = _shrink(remaining, matched)
        if remaining != 0:
            book.append([remaining, price])

    return pd.DataFrame(rows)


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def _shrink(remaining: float, matched: float) -> float:
    """把 remaining 的绝对值减少 matched，保持符号。"""
    return _sign(remaining) * (abs(remaining) - matched)


def account_report(cfg: StrategyConfig, days: int = 90) -> dict:
    """连接 OpenD，汇总账户资金、持仓与历史成交盈亏。"""
    futu = _require_futu()
    trd_env = getattr(futu.TrdEnv, cfg.trd_env)
    trd_market = getattr(futu.TrdMarket, cfg.trd_market)
    security_firm = getattr(futu.SecurityFirm, cfg.security_firm, futu.SecurityFirm.FUTUSECURITIES)

    trd_ctx = futu.OpenSecTradeContext(
        filter_trdmarket=trd_market, host=cfg.opend_host, port=cfg.opend_port, security_firm=security_firm)
    result: dict = {}
    try:
        # 账户资金
        ret, acc = trd_ctx.accinfo_query(trd_env=trd_env)
        if ret == futu.RET_OK and len(acc):
            result["account"] = acc.iloc[0].to_dict()

        # 当前持仓（未实现盈亏）
        ret, pos = trd_ctx.position_list_query(trd_env=trd_env)
        if ret == futu.RET_OK:
            result["positions"] = pos

        # 历史成交 -> 已实现盈亏（仅真实环境支持 history_deal_list_query）
        deals = None
        if cfg.trd_env == "REAL":
            from datetime import datetime, timedelta
            end = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            start = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
            ret, deals = trd_ctx.history_deal_list_query(start=start, end=end, trd_env=trd_env)
            if ret != futu.RET_OK:
                deals = None
        else:
            ret, deals = trd_ctx.deal_list_query(trd_env=trd_env)  # 模拟：当日成交
            if ret != futu.RET_OK:
                deals = None

        if deals is not None and len(deals):
            result["deals"] = deals
            result["realized"] = fifo_realized_pnl(deals)
    finally:
        trd_ctx.close()
    return result


def format_account_report(result: dict, cfg: StrategyConfig) -> str:
    lines = [f"实盘收益统计 | 环境={cfg.trd_env} 市场={cfg.trd_market}", "=" * 56]

    acc = result.get("account")
    if acc:
        def g(k):
            v = acc.get(k)
            try:
                return f"{float(v):,.2f}"
            except (TypeError, ValueError):
                return str(v)
        lines.append(f"总资产净值 : {g('total_assets')}")
        lines.append(f"现金        : {g('cash')}")
        lines.append(f"证券市值   : {g('market_val')}")
        lines.append(f"最大购买力 : {g('power')}")

    pos = result.get("positions")
    if pos is not None and len(pos):
        lines.append("-" * 56)
        lines.append("当前持仓（未实现盈亏）：")
        cols = [c for c in ["code", "stock_name", "qty", "cost_price", "nominal_price", "pl_val", "pl_ratio"] if c in pos.columns]
        lines.append(pos[cols].to_string(index=False))
    else:
        lines.append("当前无持仓")

    realized = result.get("realized")
    if realized is not None and len(realized):
        total = realized["pnl"].sum()
        wins = realized[realized["pnl"] > 0]
        lines.append("-" * 56)
        lines.append(f"已实现平仓笔数 : {len(realized)}")
        lines.append(f"累计已实现盈亏 : {total:,.2f}")
        lines.append(f"胜率           : {len(wins) / len(realized):.2%}")
        by_code = realized.groupby("code")["pnl"].agg(["count", "sum"])
        lines.append("按标的：")
        lines.append(by_code.to_string())
    else:
        lines.append("-" * 56)
        lines.append("无可统计的平仓成交（模拟环境仅当日成交，真实环境近 90 天）")

    lines.append("=" * 56)
    return "\n".join(lines)


def run_report(cfg: StrategyConfig, days: int = 90) -> str:
    result = account_report(cfg, days=days)
    return format_account_report(result, cfg)
