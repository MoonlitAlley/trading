"""
行情数据获取。

- 历史 K 线：request_history_kline（自动翻页），用于回测。
- 实时 K 线：get_cur_kline（需先订阅），用于实盘信号计算。
- CSV 读写：便于离线回测与缓存，无需连接 OpenD 也能跑回测。

futu 采用「按需 import」：只有真正连 OpenD 取数时才需要安装 futu-api，
纯 CSV 回测/指标/绩效逻辑无需安装 futu。
"""
from __future__ import annotations

import os
import pandas as pd


KLINE_COLUMNS = ["time_key", "open", "high", "low", "close", "volume", "turnover"]


def _require_futu():
    try:
        import futu  # noqa: F401
        return futu
    except ImportError as e:  # pragma: no cover
        raise ImportError(
            "未安装 futu-api。请先执行：pip install futu-api\n"
            "并确保本机/服务器已启动 OpenD 网关。"
        ) from e


# ----------------------------------------------------------------------------
# 历史 K 线（回测用）
# ----------------------------------------------------------------------------

def fetch_history_kline(
    code: str,
    start: str = "",
    end: str = "",
    period: str = "K_DAY",
    autype: str = "QFQ",
    host: str = "127.0.0.1",
    port: int = 11111,
    max_count: int = 1000,
) -> pd.DataFrame:
    """
    通过富途 OpenD 拉取历史 K 线，自动翻页拼接，返回按时间升序的 DataFrame。
    列：time_key, open, high, low, close, volume, turnover
    """
    futu = _require_futu()
    from .config import PERIOD_MAP

    ktype_name = PERIOD_MAP.get(period, ("K_DAY",))[0]
    ktype = getattr(futu.KLType, ktype_name)
    autype_enum = getattr(futu.AuType, autype, futu.AuType.QFQ)

    quote_ctx = futu.OpenQuoteContext(host=host, port=port)
    try:
        all_pages = []
        page_key = None
        while True:
            ret, data, page_key = quote_ctx.request_history_kline(
                code,
                start=start or None,
                end=end or None,
                ktype=ktype,
                autype=autype_enum,
                max_count=max_count,
                page_req_key=page_key,
            )
            if ret != futu.RET_OK:
                raise RuntimeError(f"获取历史 K 线失败：{data}")
            all_pages.append(data)
            if not page_key:
                break
        df = pd.concat(all_pages, ignore_index=True) if all_pages else pd.DataFrame()
    finally:
        quote_ctx.close()

    if df.empty:
        return df
    keep = [c for c in KLINE_COLUMNS if c in df.columns]
    df = df[keep].copy()
    df["time_key"] = pd.to_datetime(df["time_key"])
    df = df.sort_values("time_key").drop_duplicates("time_key").reset_index(drop=True)
    return df


# ----------------------------------------------------------------------------
# 实时 K 线（实盘用）—— 需调用方已 subscribe 对应周期
# ----------------------------------------------------------------------------

def get_cur_kline(quote_ctx, code: str, period: str, num: int = 350) -> pd.DataFrame:
    """获取已订阅标的的最新 num 根 K 线（含当前未收盘的一根）。"""
    futu = _require_futu()
    from .config import PERIOD_MAP

    ktype_name = PERIOD_MAP.get(period, ("K_DAY",))[0]
    ktype = getattr(futu.KLType, ktype_name)
    ret, data = quote_ctx.get_cur_kline(code=code, num=num, ktype=ktype)
    if ret != futu.RET_OK:
        raise RuntimeError(f"获取实时 K 线失败：{data}")
    keep = [c for c in KLINE_COLUMNS if c in data.columns]
    df = data[keep].copy()
    df["time_key"] = pd.to_datetime(df["time_key"])
    df = df.sort_values("time_key").reset_index(drop=True)
    return df


# ----------------------------------------------------------------------------
# CSV 读写
# ----------------------------------------------------------------------------

def save_csv(df: pd.DataFrame, path: str) -> str:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    df.to_csv(path, index=False)
    return path


def load_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "time_key" in df.columns:
        df["time_key"] = pd.to_datetime(df["time_key"])
        df = df.sort_values("time_key").reset_index(drop=True)
    return df
