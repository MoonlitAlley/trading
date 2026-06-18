"""
富途 OpenAPI MACD 量化策略包。

模块：
    config       全局配置
    indicators   MACD 指标计算（纯 pandas）
    strategy     金叉/死叉信号生成（防未来函数）
    performance  收益统计与绘图
    data         历史/实时行情获取 + CSV
    backtest     事件驱动回测引擎
    live         实盘/模拟实时交易（富途回调框架）
    report       实盘收益统计（账户查询）
    cli          命令行入口
"""

__version__ = "1.0.0"

from .config import StrategyConfig  # noqa: F401
