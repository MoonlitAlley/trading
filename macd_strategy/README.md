# 富途 OpenAPI MACD 量化策略

基于 [富途 OpenAPI](https://openapi.futunn.com/futu-api-doc/) 的标准 **MACD 策略**，包含三大能力：

| 能力 | 命令 | 说明 |
|------|------|------|
| 历史回测 | `backtest` | 拉历史 K 线 → 计算 MACD → 模拟撮合 → 绩效统计 + 图表 |
| 实盘/模拟实时交易 | `live` | 订阅实时 K 线 → 金叉买入/死叉卖出 → 自动下单 |
| 收益统计（复盘） | `report` | 查询账户资金、持仓浮盈、历史成交已实现盈亏 |

> ⚠️ **风险提示**：本项目仅供学习与研究，不构成任何投资建议。务必先在**模拟环境**充分验证，再考虑真实资金；真实交易的一切后果由使用者自行承担。

---

## 一、策略逻辑（标准 MACD）

```
EMA_fast = EMA(close, 12)
EMA_slow = EMA(close, 26)
DIF      = EMA_fast - EMA_slow      # 快慢线之差
DEA      = EMA(DIF, 9)              # 信号线
MACD     = (DIF - DEA) * 2          # 能量柱
```

- **金叉**（DIF 上穿 DEA）→ 买入开多
- **死叉**（DIF 下穿 DEA）→ 卖出平仓
- `--signal-mode zero_cross`：仅在零轴上方金叉才买入、跌破零轴或死叉才平仓（过滤震荡，更保守）
- **防未来函数**：第 t 根 K 线收盘后才确认信号，在 t+1 根开盘（实盘为下一根新 K 线）成交。

回测与实盘共用同一套指标/信号代码（`indicators.py` + `strategy.py`），保证"回测即实盘"。

---

## 二、项目结构

```
macd_strategy/
├── config.py        # 全局配置（OpenD/交易/MACD 参数）
├── indicators.py    # MACD 指标计算（纯 pandas）
├── strategy.py      # 金叉/死叉信号生成（防未来函数）
├── performance.py   # 收益统计与绘图
├── data.py          # 历史/实时行情获取 + CSV 读写
├── backtest.py      # 事件驱动回测引擎
├── live.py          # 实盘/模拟实时交易（富途回调框架）
├── report.py        # 实盘收益统计（账户查询）
├── cli.py           # 命令行入口
├── sample_data.py   # 合成行情生成器（离线试跑用）
├── requirements.txt
└── README.md
```

---

## 三、服务器环境要求

### 3.1 硬件 / 系统
- **操作系统**（OpenD 支持，64 位）：
  - Windows 7/10+
  - macOS 10.11+
  - CentOS 7+
  - Ubuntu 16.04+
- **配置建议**：2 核 CPU / 2 GB 内存 / 10 GB 磁盘起步（单标的策略足够）；7×24 运行建议用云服务器（轻量级 ECS 即可）。
- **网络**：需能访问富途服务器（境外行情/交易，国内服务器请确认网络可达；建议部署在低延迟、稳定的节点）。

### 3.2 软件
- **Python 3.8+**（推荐 3.8/3.10；本项目在 3.10 验证通过）
- **OpenD 网关**：富途 API 的必备中转程序，运行在你的服务器上，负责把本地请求转发到富途服务器。**策略进程通过 TCP（默认 127.0.0.1:11111）连接 OpenD。**
- **富途账号**：已开户的富途牛牛账号；行情需对应市场的行情权限；真实交易需开通对应市场交易权限。

### 3.3 账号与权限
- 模拟交易：富途提供**模拟账户**，无需真实资金即可下单测试（`--env SIMULATE`）。
- 真实交易：需 `--env REAL` 并提供交易解锁密码（通过环境变量 `FUTU_TRADE_PWD` 提供，切勿写进代码）。

---

## 四、安装

### 4.1 安装 Python 依赖

```bash
cd macd_strategy
pip install -r requirements.txt
# 或最小依赖：pip install futu-api pandas numpy matplotlib
```

### 4.2 下载并配置 OpenD（命令行版，适合服务器）

1. 下载对应系统的命令行 OpenD：
   - [Windows](https://www.futunn.com/download/fetch-lasted-link?name=opend-windows) ·
     [macOS](https://www.futunn.com/download/fetch-lasted-link?name=opend-macos) ·
     [CentOS](https://www.futunn.com/download/fetch-lasted-link?name=opend-centos) ·
     [Ubuntu](https://www.futunn.com/download/fetch-lasted-link?name=opend-ubuntu)
2. 解压后编辑同目录下的 `FutuOpenD.xml`，至少填写：

```xml
<login_account>你的牛牛号</login_account>
<login_pwd>你的登录密码</login_pwd>     <!-- 或用 login_pwd_md5 填密文 -->
<ip>127.0.0.1</ip>                      <!-- 仅本机访问；如需远程则 0.0.0.0 并务必配置 RSA 私钥 -->
<api_port>11111</api_port>
<lang>chs</lang>
<log_level>info</log_level>
```

> 安全：若 `ip` 不是本地（如 0.0.0.0），**必须配置 `rsa_private_key` 加密**才能使用交易接口（行情接口不受限）。

### 4.3 启动 OpenD

在 OpenD 解压目录下执行：

```bash
# Linux（CentOS/Ubuntu，服务器最常用）
./FutuOpenD

# macOS
./FutuOpenD.app/Contents/MacOS/FutuOpenD

# Windows
FutuOpenD.exe
```

也可用命令行参数覆盖配置：

```bash
./FutuOpenD -login_account=100000 -login_pwd=你的密码 -api_port=11111 -lang=chs
```

首次登录可能需要**手机验证码**，按 OpenD 控制台提示输入即可（命令行版用运维命令 `input_phone_verify_code`）。看到登录成功日志后，OpenD 即在 `127.0.0.1:11111` 监听，策略可以连接。

---

## 五、回测

### 5.1 离线试跑（无需 OpenD，先验证环境）

```bash
# 生成一份合成日线数据
python -m macd_strategy.sample_data --out data/sample_day.csv --n 500 --period K_DAY

# 用 CSV 回测
python -m macd_strategy backtest --csv data/sample_day.csv --period K_DAY --code TEST.SAMPLE
```

### 5.2 用富途真实历史数据回测（需 OpenD 已启动）

```bash
python -m macd_strategy backtest \
  --code HK.00700 --period K_DAY \
  --start 2022-01-01 --end 2024-01-01 \
  --cash 1000000 --commission 0.0003 --slippage 1 \
  --save-csv data/hk00700_day.csv      # 顺便缓存历史数据
```

**常用参数**：

| 参数 | 默认 | 说明 |
|------|------|------|
| `--code` | HK.00700 | 标的，如 `US.AAPL` / `SZ.000001` |
| `--period` | K_DAY | `K_1M/K_5M/K_15M/K_30M/K_60M/K_DAY/...` |
| `--fast/--slow/--signal` | 12/26/9 | MACD 参数 |
| `--signal-mode` | cross | `cross` 标准金叉死叉 / `zero_cross` 零轴过滤 |
| `--sizing` | percent | `percent` 按资金比例 / `fixed` 固定手数 |
| `--position-pct` | 0.95 | percent 模式投入资金比例 |
| `--commission` | 0.0003 | 单边手续费率 |
| `--slippage` | 1 | 滑点（基点 bp，1bp=0.01%）|

**输出**（`output/` 目录）：绩效报告 `*_report.txt`、成交流水 `*_trades.csv`、净值序列 `*_equity.csv`、四联图 `*.png`（价格+买卖点 / MACD / 净值对比基准 / 回撤）。

绩效指标包含：累计/年化收益、年化波动、夏普、索提诺、最大回撤、卡玛、成交笔数、胜率、盈亏比等。

---

## 六、实盘 / 模拟实时运行

### 6.1 先跑模拟盘（强烈建议）

```bash
python -m macd_strategy live \
  --code HK.00700 --period K_15M \
  --env SIMULATE --market HK \
  --sizing percent --position-pct 0.95
```

策略会订阅 15 分钟 K 线，每出现一根**新的已收盘 K 线**就计算一次 MACD：空仓遇金叉买入、持多遇死叉卖出。所有成交写入 `output/live_fills_*.csv`，日志写入 `logs/macd_live.log`。`Ctrl+C` 退出。

### 6.2 真实盘

```bash
# 交易解锁密码通过环境变量提供，不要写进命令历史/代码
export FUTU_TRADE_PWD='你的交易密码'

python -m macd_strategy live \
  --code HK.00700 --period K_15M \
  --env REAL --market HK \
  --sizing fixed --lots 1          # 真实盘建议先小仓位
```

> `--market` 用于筛选对应市场权限的证券账户：港股 `HK`、美股 `US`、A 股 `CN`。
> 期货等其它品种需改用 `OpenFutureTradeContext`（可在 `live.py` 扩展）。

### 6.3 服务器 7×24 后台运行

**方式 A：nohup（简单）**

```bash
# 1) 先启动 OpenD（同样可后台）
nohup ./FutuOpenD > opend.log 2>&1 &

# 2) 再后台启动策略
cd /path/to/macd_strategy/..
nohup python -m macd_strategy live --code HK.00700 --period K_15M --env SIMULATE --market HK \
  > strategy.out 2>&1 &

# 查看运行日志
tail -f logs/macd_live.log
```

**方式 B：systemd（推荐，开机自启 + 自动拉起）**

`/etc/systemd/system/futu-opend.service`：

```ini
[Unit]
Description=Futu OpenD Gateway
After=network-online.target

[Service]
WorkingDirectory=/opt/opend
ExecStart=/opt/opend/FutuOpenD
Restart=always
RestartSec=5
User=trader

[Install]
WantedBy=multi-user.target
```

`/etc/systemd/system/macd-strategy.service`：

```ini
[Unit]
Description=MACD Strategy
After=futu-opend.service
Requires=futu-opend.service

[Service]
WorkingDirectory=/opt/trading
Environment=FUTU_TRADE_PWD=你的交易密码
ExecStart=/usr/bin/python3 -m macd_strategy live --code HK.00700 --period K_15M --env SIMULATE --market HK
Restart=always
RestartSec=10
User=trader

[Install]
WantedBy=multi-user.target
```

启用：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now futu-opend.service macd-strategy.service
sudo systemctl status macd-strategy.service
journalctl -u macd-strategy.service -f      # 跟踪日志
```

---

## 七、收益统计（复盘）

```bash
# 模拟盘：统计当日成交 + 当前持仓浮盈
python -m macd_strategy report --env SIMULATE --market HK

# 真实盘：统计近 90 天历史成交的已实现盈亏 + 账户资金 + 持仓浮盈
python -m macd_strategy report --env REAL --market HK --days 90
```

输出包含：总资产净值、现金、证券市值、购买力；当前持仓及浮动盈亏；按 FIFO 配对的历史平仓已实现盈亏、胜率、按标的汇总。

> 说明：富途 `history_deal_list_query`（历史成交）**仅支持真实环境**，模拟环境用当日成交 `deal_list_query` 做近似统计。

---

## 八、常见问题

- **连不上 OpenD**：确认 OpenD 已启动并登录成功，`--host/--port` 与 `FutuOpenD.xml` 一致（默认 `127.0.0.1:11111`）。
- **下单失败 / 无行情**：检查账号是否有对应市场的**行情权限**与**交易权限**；真实盘是否已 `unlock_trade`（已自动处理，但需 `FUTU_TRADE_PWD`）。
- **实时无信号**：策略只在**交易时段**、且**新 K 线收盘**时决策；非交易时段会跳过。
- **A 股标的代码**：用 `SZ.000001`、`SH.600000` 形式；港股 `HK.00700`；美股 `US.AAPL`。
- **年化口径**：分钟级周期按交易时长估算每年 bar 数（见 `config.PERIOD_MAP`），可用 `bars_per_year` 字段覆盖。
```
