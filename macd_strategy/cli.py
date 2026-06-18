"""
命令行入口。

用法示例：
    # 回测（从 OpenD 拉历史数据）
    python -m macd_strategy backtest --code HK.00700 --period K_DAY --start 2022-01-01

    # 回测（从本地 CSV，无需 OpenD）
    python -m macd_strategy backtest --csv data/hk00700_day.csv --period K_DAY

    # 实盘 / 模拟实时交易
    python -m macd_strategy live --code HK.00700 --period K_15M --env SIMULATE --market HK

    # 收益统计（查询账户）
    python -m macd_strategy report --env SIMULATE --market HK
"""
from __future__ import annotations

import argparse
import sys

from .config import StrategyConfig


def _add_common(p: argparse.ArgumentParser):
    p.add_argument("--host", default="127.0.0.1", help="OpenD 监听地址")
    p.add_argument("--port", type=int, default=11111, help="OpenD 监听端口")
    p.add_argument("--code", default="HK.00700", help="标的代码，如 HK.00700 / US.AAPL / SZ.000001")
    p.add_argument("--period", default="K_DAY", help="K 线周期：K_1M/K_5M/K_15M/K_30M/K_60M/K_DAY/K_WEEK/K_MON")
    p.add_argument("--fast", type=int, default=12, help="MACD 快线周期")
    p.add_argument("--slow", type=int, default=26, help="MACD 慢线周期")
    p.add_argument("--signal", type=int, default=9, help="MACD 信号线(DEA)周期")
    p.add_argument("--signal-mode", default="cross", choices=["cross", "zero_cross"], help="信号模式")
    p.add_argument("--allow-short", action="store_true", help="允许做空（默认只做多）")
    p.add_argument("--market", default="HK", help="交易市场：HK/US/CN")
    p.add_argument("--env", default="SIMULATE", choices=["SIMULATE", "REAL"], help="交易环境")
    p.add_argument("--output-dir", default="output", help="输出目录")


def _build_cfg(args) -> StrategyConfig:
    cfg = StrategyConfig()
    cfg.opend_host = args.host
    cfg.opend_port = args.port
    cfg.code = args.code
    cfg.kl_period = args.period
    cfg.fast, cfg.slow, cfg.signal = args.fast, args.slow, args.signal
    cfg.signal_mode = args.signal_mode
    cfg.allow_short = getattr(args, "allow_short", False)
    cfg.trd_market = args.market
    cfg.trd_env = args.env
    cfg.output_dir = args.output_dir
    return cfg


def cmd_backtest(args):
    from . import backtest as bt
    from . import data as datamod

    cfg = _build_cfg(args)
    cfg.bt_start = args.start
    cfg.bt_end = args.end
    cfg.initial_cash = args.cash
    cfg.commission_rate = args.commission
    cfg.slippage_bps = args.slippage
    cfg.trade_lot_size = args.lot_size
    cfg.lots = args.lots
    cfg.position_sizing = args.sizing
    cfg.position_pct = args.position_pct

    if args.csv:
        print(f"从 CSV 读取历史数据：{args.csv}")
        df = datamod.load_csv(args.csv)
    else:
        print(f"从 OpenD 拉取历史 K 线：{cfg.code} {cfg.kl_period} {cfg.bt_start}~{cfg.bt_end or '今'}")
        df = datamod.fetch_history_kline(
            cfg.code, start=cfg.bt_start, end=cfg.bt_end, period=cfg.kl_period,
            autype=cfg.bt_autype, host=cfg.opend_host, port=cfg.opend_port)
        if args.save_csv:
            datamod.save_csv(df, args.save_csv)
            print(f"历史数据已缓存到：{args.save_csv}")

    print(f"共 {len(df)} 根 K 线，开始回测……")
    result = bt.run_backtest(df, cfg)
    from .performance import format_report
    print()
    print(format_report(result["metrics"],
                        title=f"MACD 回测 | {cfg.code} | {cfg.kl_period} | {cfg.fast}/{cfg.slow}/{cfg.signal}"))
    paths = bt.save_outputs(result, cfg)
    print("\n输出文件：")
    for k, v in paths.items():
        print(f"  {k:8s}: {v}")


def cmd_live(args):
    from . import live
    cfg = _build_cfg(args)
    cfg.lots = args.lots
    cfg.order_type = args.order_type
    live.run_live(cfg)


def cmd_report(args):
    from . import report
    cfg = _build_cfg(args)
    print(report.run_report(cfg, days=args.days))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="macd_strategy", description="富途 OpenAPI MACD 策略：回测 / 实盘 / 收益统计")
    sub = parser.add_subparsers(dest="command", required=True)

    # backtest
    p_bt = sub.add_parser("backtest", help="历史回测")
    _add_common(p_bt)
    p_bt.add_argument("--start", default="", help="回测开始日期 yyyy-MM-dd")
    p_bt.add_argument("--end", default="", help="回测结束日期 yyyy-MM-dd")
    p_bt.add_argument("--cash", type=float, default=1_000_000.0, help="初始资金")
    p_bt.add_argument("--commission", type=float, default=0.0003, help="单边手续费率")
    p_bt.add_argument("--slippage", type=float, default=1.0, help="滑点(基点 bp)")
    p_bt.add_argument("--lot-size", type=int, default=100, help="每手股数")
    p_bt.add_argument("--lots", type=int, default=1, help="fixed 模式下单手数")
    p_bt.add_argument("--sizing", default="percent", choices=["percent", "fixed"], help="仓位模式")
    p_bt.add_argument("--position-pct", type=float, default=0.95, help="percent 模式投入资金比例")
    p_bt.add_argument("--csv", default="", help="从本地 CSV 读取（无需 OpenD）")
    p_bt.add_argument("--save-csv", default="", help="把拉取的历史数据缓存到该 CSV 路径")
    p_bt.set_defaults(func=cmd_backtest)

    # live
    p_live = sub.add_parser("live", help="实盘 / 模拟实时交易")
    _add_common(p_live)
    p_live.add_argument("--lots", type=int, default=1, help="下单手数")
    p_live.add_argument("--order-type", default="NORMAL", help="订单类型 NORMAL/MARKET")
    p_live.set_defaults(func=cmd_live)

    # report
    p_rep = sub.add_parser("report", help="收益统计（查询账户）")
    _add_common(p_rep)
    p_rep.add_argument("--days", type=int, default=90, help="历史成交回溯天数（真实环境最长 90）")
    p_rep.set_defaults(func=cmd_report)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    try:
        args.func(args)
    except ImportError as e:
        print(f"[依赖缺失] {e}")
        sys.exit(1)
    except (RuntimeError, ConnectionError) as e:
        print(f"[运行错误] {e}\n请检查 OpenD 是否已启动并登录，以及 --host/--port 配置是否正确。")
        sys.exit(1)


if __name__ == "__main__":
    main()
