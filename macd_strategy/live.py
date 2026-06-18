"""
实盘 / 模拟实时交易（基于富途 OpenAPI 回调框架）。

运行前提：本机或服务器已启动 OpenD 网关并登录成功。

逻辑（与回测一致，保证回测=实盘同源）：
- 订阅信号周期 K 线；每收到一根**新的已收盘** K 线触发一次决策；
- 用最近 N 根已收盘 K 线计算 MACD，得到最新交叉与目标仓位；
- 目标多头且空仓 -> 金叉买入；目标空仓且持多 -> 死叉卖出平仓；
- 所有成交写入 CSV 流水，便于事后收益统计（report 命令）。

安全：真实环境下单前会调用 unlock_trade 解锁；下单前校验购买力。
"""
from __future__ import annotations

import os
import logging
from datetime import datetime

from .config import StrategyConfig, PERIOD_MAP
from . import data as datamod
from . import strategy


def _setup_logger(cfg: StrategyConfig) -> logging.Logger:
    os.makedirs(cfg.log_dir, exist_ok=True)
    logger = logging.getLogger("macd_live")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    fh = logging.FileHandler(os.path.join(cfg.log_dir, "macd_live.log"), encoding="utf-8")
    fh.setFormatter(fmt)
    ch = logging.StreamHandler()
    ch.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(ch)
    return logger


class MACDLiveTrader:
    """MACD 实时交易引擎。"""

    def __init__(self, cfg: StrategyConfig):
        self.cfg = cfg
        self.log = _setup_logger(cfg)
        self.quote_ctx = None
        self.trade_ctx = None
        self.futu = None
        self.ktype_enum = None
        self.subtype_enum = None
        self.trd_env_enum = None
        self.order_type_enum = None
        self._fills_csv = os.path.join(cfg.output_dir, f"live_fills_{cfg.code.replace('.', '_')}.csv")

    # ---------------- 连接 / 初始化 ----------------
    def connect(self):
        try:
            import futu
        except ImportError as e:
            raise ImportError(
                "未安装 futu-api。请先执行：pip install futu-api，并确保已启动 OpenD 网关。") from e
        self.futu = futu
        cfg = self.cfg
        period_name = PERIOD_MAP.get(cfg.kl_period, ("K_DAY", "K_DAY"))[0]
        self.ktype_enum = getattr(futu.KLType, period_name)
        self.subtype_enum = getattr(futu.SubType, PERIOD_MAP.get(cfg.kl_period, ("", "K_DAY"))[1])
        self.trd_env_enum = getattr(futu.TrdEnv, cfg.trd_env)
        self.order_type_enum = getattr(futu.OrderType, cfg.order_type, futu.OrderType.NORMAL)

        self.quote_ctx = futu.OpenQuoteContext(host=cfg.opend_host, port=cfg.opend_port)
        trd_market = getattr(futu.TrdMarket, cfg.trd_market)
        security_firm = getattr(futu.SecurityFirm, cfg.security_firm, futu.SecurityFirm.FUTUSECURITIES)
        self.trade_ctx = futu.OpenSecTradeContext(
            filter_trdmarket=trd_market, host=cfg.opend_host, port=cfg.opend_port,
            security_firm=security_firm,
        )
        self.log.info("已连接 OpenD %s:%s | 环境=%s | 市场=%s | 标的=%s | 周期=%s",
                      cfg.opend_host, cfg.opend_port, cfg.trd_env, cfg.trd_market, cfg.code, cfg.kl_period)

    def unlock(self) -> bool:
        if self.cfg.trd_env != "REAL":
            return True
        if not self.cfg.trade_pwd:
            self.log.error("真实交易需要解锁密码，请设置环境变量 FUTU_TRADE_PWD")
            return False
        ret, data = self.trade_ctx.unlock_trade(self.cfg.trade_pwd)
        if ret != self.futu.RET_OK:
            self.log.error("解锁交易失败：%s", data)
            return False
        self.log.info("解锁交易成功")
        return True

    # ---------------- 行情 / 账户辅助 ----------------
    def is_trading_time(self) -> bool:
        futu = self.futu
        ret, data = self.quote_ctx.get_market_state([self.cfg.code])
        if ret != futu.RET_OK:
            self.log.warning("获取市场状态失败：%s", data)
            return False
        state = data["market_state"][0]
        ok = {
            futu.MarketState.MORNING, futu.MarketState.AFTERNOON,
            futu.MarketState.FUTURE_DAY_OPEN, futu.MarketState.FUTURE_OPEN,
            futu.MarketState.FUTURE_BREAK_OVER, futu.MarketState.NIGHT_OPEN,
        }
        if state in ok:
            return True
        self.log.info("当前非持续交易时段（state=%s），跳过决策", state)
        return False

    def get_holding(self) -> float:
        futu = self.futu
        ret, data = self.trade_ctx.position_list_query(code=self.cfg.code, trd_env=self.trd_env_enum)
        if ret != futu.RET_OK:
            self.log.warning("获取持仓失败：%s", data)
            return 0.0
        return float(data["qty"].sum()) if len(data) else 0.0

    def get_ask_bid(self):
        futu = self.futu
        ret, data = self.quote_ctx.get_order_book(self.cfg.code, num=1)
        if ret != futu.RET_OK:
            self.log.warning("获取摆盘失败：%s", data)
            return None, None
        return data["Ask"][0][0], data["Bid"][0][0]

    def _lot_size(self) -> float:
        futu = self.futu
        ret, data = self.quote_ctx.get_market_snapshot([self.cfg.code])
        if ret != futu.RET_OK:
            self.log.warning("获取快照失败：%s", data)
            return 0.0
        return float(data["lot_size"][0])

    def _max_cash_buy(self, price: float) -> float:
        futu = self.futu
        ret, data = self.trade_ctx.acctradinginfo_query(
            order_type=self.order_type_enum, code=self.cfg.code, price=price, trd_env=self.trd_env_enum)
        if ret != futu.RET_OK:
            self.log.warning("获取最大可买可卖失败：%s", data)
            return 0.0
        return float(data["max_cash_buy"][0])

    def calc_qty(self, price: float) -> float:
        """按仓位模式计算下单股数（向下取整到整手，并受购买力约束）。"""
        lot_size = self._lot_size()
        if lot_size <= 0:
            return 0.0
        max_buy = self._max_cash_buy(price)
        if self.cfg.position_sizing == "fixed":
            qty = lot_size * max(1, self.cfg.lots)
        else:  # percent：投入 position_pct 比例的可买资金
            target = max_buy * self.cfg.position_pct
            qty = int(target // lot_size) * lot_size
        qty = min(qty, int(max_buy // lot_size) * lot_size)  # 不超过购买力
        return float(max(0.0, qty))

    def place(self, side: str, qty: float, price: float):
        futu = self.futu
        trd_side = futu.TrdSide.BUY if side == "BUY" else futu.TrdSide.SELL
        ret, data = self.trade_ctx.place_order(
            price=price, qty=qty, code=self.cfg.code, trd_side=trd_side,
            order_type=self.order_type_enum, trd_env=self.trd_env_enum, remark="macd_strategy")
        if ret != futu.RET_OK:
            self.log.error("%s 下单失败：%s", side, data)
            return False
        self.log.info("%s 下单提交成功：qty=%s price=%s order_id=%s", side, qty, price, data["order_id"][0])
        return True

    # ---------------- 核心决策 ----------------
    def on_bar_open(self):
        cfg = self.cfg
        self.log.info("-" * 40)
        if not self.is_trading_time():
            return
        # 取足够多的已收盘 K 线计算 MACD（最后一根可能是当前根，去掉以防未来函数）
        need = max(250, (cfg.slow + cfg.signal) * 5)
        df = datamod.get_cur_kline(self.quote_ctx, cfg.code, cfg.kl_period, num=min(1000, need + 5))
        if len(df) > 1:
            df = df.iloc[:-1]  # 去掉当前未完全收盘的一根，仅用已收盘数据决策

        decision = strategy.latest_decision(
            df, fast=cfg.fast, slow=cfg.slow, signal=cfg.signal,
            signal_mode=cfg.signal_mode, allow_short=cfg.allow_short)
        self.log.info("MACD 决策 | 时间=%s 收盘=%.3f DIF=%.4f DEA=%.4f MACD=%.4f cross=%s 目标仓位=%s",
                      decision["time"], decision["close"], decision["dif"], decision["dea"],
                      decision["macd"], decision["cross"], decision["target_position"])

        holding = self.get_holding()
        self.log.info("当前持仓 %s = %s", cfg.code, holding)
        ask, bid = self.get_ask_bid()
        if ask is None:
            return
        target = decision["target_position"]

        if holding == 0:
            if target > 0:
                qty = self.calc_qty(ask)
                if qty > 0:
                    self.log.info("【金叉】空仓 -> 买入开多 qty=%s", qty)
                    self.place("BUY", qty, ask)
                else:
                    self.log.warning("可买数量为 0（购买力不足或快照异常），放弃买入")
        elif holding > 0:
            if target <= 0:
                self.log.info("【死叉/平仓信号】持多 -> 卖出平仓 qty=%s", holding)
                self.place("SELL", holding, bid)

    # ---------------- 启动 / 停止 ----------------
    def start(self):
        if not self.connect_and_init():
            return
        futu = self.futu
        handlers = _build_handlers(futu, self)
        self.quote_ctx.set_handler(handlers["bar"])
        self.trade_ctx.set_handler(handlers["order"])
        self.trade_ctx.set_handler(handlers["deal"])

        ret, data = self.quote_ctx.subscribe(
            code_list=[self.cfg.code],
            subtype_list=[self.subtype_enum, futu.SubType.ORDER_BOOK])
        if ret != futu.RET_OK:
            self.log.error("订阅失败：%s", data)
            self.stop()
            return
        self.log.info("订阅成功，策略开始运行，等待新 K 线触发决策……（Ctrl+C 退出）")
        try:
            import time
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            self.log.info("收到退出信号，停止策略")
        finally:
            self.stop()

    def connect_and_init(self) -> bool:
        try:
            self.connect()
        except ImportError as e:
            print(e)
            return False
        os.makedirs(self.cfg.output_dir, exist_ok=True)
        if not self.unlock():
            self.stop()
            return False
        self.log.info("************  MACD 策略开始运行 ************")
        return True

    def record_fill(self, code, side, qty, price, time_str):
        """把成交写入 CSV 流水，供 report 复盘。"""
        import csv
        os.makedirs(self.cfg.output_dir, exist_ok=True)
        new = not os.path.exists(self._fills_csv)
        with open(self._fills_csv, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["time", "code", "side", "qty", "price"])
            w.writerow([time_str, code, side, qty, price])

    def stop(self):
        try:
            if self.quote_ctx:
                self.quote_ctx.close()
            if self.trade_ctx:
                self.trade_ctx.close()
        except Exception:  # noqa: BLE001
            pass
        self.log.info("连接已关闭")


def _build_handlers(futu, trader: MACDLiveTrader) -> dict:
    """在 futu 导入后构建回调处理器（持有 trader 引用）。"""

    class _BarHandler(futu.CurKlineHandlerBase):
        last_time = None

        def on_recv_rsp(self, rsp_pb):
            ret, data = super(_BarHandler, self).on_recv_rsp(rsp_pb)
            if ret != futu.RET_OK:
                return ret, data
            cur_time = data["time_key"][0]
            k_type = data["k_type"][0]
            if cur_time != self.last_time and k_type == trader.ktype_enum:
                if self.last_time is not None:  # 出现新的一根 -> 上一根已收盘
                    try:
                        trader.on_bar_open()
                    except Exception as e:  # noqa: BLE001
                        trader.log.exception("on_bar_open 异常：%s", e)
                self.last_time = cur_time
            return ret, data

    class _OrderHandler(futu.TradeOrderHandlerBase):
        def on_recv_rsp(self, rsp_pb):
            ret, data = super(_OrderHandler, self).on_recv_rsp(rsp_pb)
            if ret == futu.RET_OK and len(data):
                if data["code"][0] == trader.cfg.code:
                    trader.log.info("【订单状态】%s %s 价=%s 量=%s",
                                    data["order_status"][0], data["trd_side"][0],
                                    data["price"][0], data["qty"][0])
            return ret, data

    class _DealHandler(futu.TradeDealHandlerBase):
        def on_recv_rsp(self, rsp_pb):
            ret, data = super(_DealHandler, self).on_recv_rsp(rsp_pb)
            if ret == futu.RET_OK and len(data):
                if data["code"][0] == trader.cfg.code:
                    side = str(data["trd_side"][0])
                    qty = float(data["qty"][0])
                    price = float(data["price"][0])
                    t = str(data["create_time"][0]) if "create_time" in data.columns else datetime.now().isoformat()
                    trader.log.info("【成交】%s 量=%s 价=%s", side, qty, price)
                    trader.record_fill(trader.cfg.code, side, qty, price, t)
            return ret, data

    return {"bar": _BarHandler(), "order": _OrderHandler(), "deal": _DealHandler()}


def run_live(cfg: StrategyConfig):
    """实盘/模拟实时交易入口。"""
    trader = MACDLiveTrader(cfg)
    trader.start()
