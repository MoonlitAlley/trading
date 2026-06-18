"""
全局配置。

所有可调参数集中在此处，实盘敏感信息（交易密码）优先从环境变量读取，
避免硬编码到代码仓库中。CLI 也可覆盖这里的默认值。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, asdict


# ----------------------------------------------------------------------------
# 常量：与富途枚举保持一致的字符串，避免在未安装 futu 时也能 import 本模块
# （真正转换为 futu 枚举的逻辑放在 data.py / live.py 内部，按需 import futu）
# ----------------------------------------------------------------------------

# 交易环境
ENV_SIMULATE = "SIMULATE"  # 模拟交易
ENV_REAL = "REAL"          # 真实交易

# 交易市场（用于筛选对应市场权限的证券账户）
MARKET_HK = "HK"
MARKET_US = "US"
MARKET_CN = "CN"   # A 股
MARKET_HK_FUND = "HK_FUND"


@dataclass
class StrategyConfig:
    """MACD 策略统一配置。"""

    # ---------------- OpenD 网关 ----------------
    opend_host: str = "127.0.0.1"          # OpenD 监听地址
    opend_port: int = 11111                # OpenD 监听端口

    # ---------------- 交易账户 ----------------
    trd_env: str = ENV_SIMULATE            # SIMULATE / REAL
    trd_market: str = MARKET_HK            # HK / US / CN ...
    security_firm: str = "FUTUSECURITIES"  # 券商：FUTUSECURITIES/FUTUINC/FUTUSG/FUTUAU/FUTUJP
    # 真实交易解锁密码：强烈建议用环境变量 FUTU_TRADE_PWD，不要写进代码
    trade_pwd: str = field(default_factory=lambda: os.environ.get("FUTU_TRADE_PWD", ""))

    # ---------------- 交易标的 ----------------
    code: str = "HK.00700"                 # 标的代码，例如 HK.00700 / US.AAPL / SZ.000001
    kl_period: str = "K_15M"               # 信号 K 线周期，见 PERIOD_MAP

    # ---------------- MACD 参数 ----------------
    fast: int = 12                         # 快线 EMA 周期
    slow: int = 26                         # 慢线 EMA 周期
    signal: int = 9                        # DEA（信号线）EMA 周期
    # 信号模式：
    #   "cross"      —— 标准金叉买入 / 死叉卖出
    #   "zero_cross" —— 仅在零轴上方金叉买入、跌破零轴或死叉卖出（更保守）
    signal_mode: str = "cross"
    allow_short: bool = False              # 是否允许做空（股票默认只做多）

    # ---------------- 仓位 / 下单 ----------------
    # 仓位模式：
    #   "percent" —— 每次开仓投入 position_pct 比例的可用资金（回测默认，净值更有意义）
    #   "fixed"   —— 每次固定下单 lots 手（实盘示例口径，股数 = lots * lot_size）
    position_sizing: str = "percent"
    position_pct: float = 0.95             # percent 模式下投入的资金比例
    lots: int = 1                          # fixed 模式下每次下单手数
    order_type: str = "NORMAL"             # NORMAL（限价）/ MARKET（市价，部分市场支持）

    # ---------------- 回测参数 ----------------
    bt_start: str = ""                     # 回测开始日期 yyyy-MM-dd，空表示由富途默认（end 往前一年）
    bt_end: str = ""                       # 回测结束日期 yyyy-MM-dd，空表示当前
    bt_autype: str = "QFQ"                 # 复权：QFQ 前复权 / HFQ 后复权 / NONE 不复权
    initial_cash: float = 1_000_000.0      # 初始资金
    commission_rate: float = 0.0003        # 单边手续费率（含佣金/印花税近似）
    min_commission: float = 0.0            # 单笔最低手续费
    slippage_bps: float = 1.0              # 滑点（基点，1bp = 0.01%）
    trade_lot_size: int = 100              # 回测每手股数（港股常见 100，可按标的调整）
    risk_free_rate: float = 0.02           # 无风险年利率（计算夏普用）

    # ---------------- 运行 / 输出 ----------------
    bars_per_year: int = 0                 # 年化用每年 bar 数，0 表示按周期自动推断
    output_dir: str = "output"             # 回测/实盘产物输出目录
    log_dir: str = "logs"                  # 日志目录

    def to_dict(self) -> dict:
        d = asdict(self)
        d["trade_pwd"] = "***" if d.get("trade_pwd") else ""  # 脱敏
        return d


# 周期字符串 -> (futu KLType 名称, SubType 名称, 每年 bar 数估算)
# 每年 bar 数用于年化：日线≈252；分钟线按港股每日约 5.5 小时交易估算
PERIOD_MAP = {
    "K_1M":   ("K_1M",   "K_1M",   252 * 330),
    "K_3M":   ("K_3M",   "K_3M",   252 * 110),
    "K_5M":   ("K_5M",   "K_5M",   252 * 66),
    "K_15M":  ("K_15M",  "K_15M",  252 * 22),
    "K_30M":  ("K_30M",  "K_30M",  252 * 11),
    "K_60M":  ("K_60M",  "K_60M",  252 * 5),
    "K_DAY":  ("K_DAY",  "K_DAY",  252),
    "K_WEEK": ("K_WEEK", "K_WEEK", 52),
    "K_MON":  ("K_MON",  "K_MON",  12),
}


def bars_per_year(period: str) -> int:
    """返回某周期下一年大约的 bar 数，用于年化收益/夏普。"""
    if period not in PERIOD_MAP:
        return 252
    return PERIOD_MAP[period][2]
