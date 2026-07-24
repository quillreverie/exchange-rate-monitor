# 汇率监控脚本设计文档

- 日期：2026-07-24
- 状态：已批准（plan mode），待实现
- 作者：协作产出（用户 + Claude）

## 1. 背景与目标

用户需要一个自用脚本：关注若干汇率货币对，**最近一段时间内变动超过一定百分比就经 Telegram Bot 推送**，部署到 Linux 云服务器。默认关注 USD/CNY，货币对应可在配置中灵活增改。

## 2. 设计前提的推翻与重定

初版按"分钟级盘中振幅 + 长驻进程 + `open.er-api.com`"设计。经 3 个独立 subagent 审查（数据源 / 算法 / 架构三维度）发现关键事实：

- `open.er-api.com` 免费无 key 源实为**日级更新**（实测 `time_next_update` 间隔 ≈24h，官方文档 "Updates Once Per Day"），并非接近实时。
- 分钟级滚动窗口在此数据节奏下不成立：99.9% 采点重读同一帧常量，振幅恒为 0；每分钟拉一次也属高频空转（8.6 万次/月），易被封禁。

与用户确认后**重定为日级参考价偏离监控**：

- 数据节奏：日级免费源，零成本、无 key
- 波动口径：**净涨跌 net-change**（窗口首尾，带方向）
- 触发方式：**cron 每日 1 次**，跑完即退
- 冷启动：DB 不足 N 天数据则不告警，先积累

由此初版的拉取空洞、同步推送阻塞、长驻挂死等问题自然消失。

## 3. 需求快照

| 项 | 决定 |
|---|---|
| 监控对象类型 | 外汇货币对，默认 USD/CNY，可配 |
| 波动判定 | 滚动时间窗口内 net-change（首尾净涨跌，带方向） |
| 数据源 | `open.er-api.com` 免费无 key（USD 基准，含 CNY/CNH/KRW） |
| 数据频率 | 日级 |
| 运行形态 | cron 每日 1 次单次脚本 |
| 默认窗口 | 7 天 |
| 默认阈值 | 1.0% |
| 冷启动 | 不足 N 天不告警 |
| 告警去重 | 边沿触发 + 方向分桶冷却 |
| TG 凭证 | 环境变量 `TG_BOT_TOKEN` / `TG_CHAT_ID` |
| 部署 | 先本地开发调通 → Linux 云 systemd-timer 或 cron |

## 4. 审查问题吸收对照

| 审查问题 | 处理 |
|---|---|
| P0 数据源日级 | 接受，重定为日级监控 |
| P1 振幅语义 | 改 net-change 带方向 |
| P2 冷却去重 | 边沿触发 + 方向分桶 |
| P3 单源无自检 | 连续 N 次拉取失败/价无变化 → "源失联"自检告警 |
| P4 配置校验 | 启动 fail-fast 校验所有字段 |
| P5/P6/P10 空洞/阻塞/挂死 | cron 单次 → 自然消失 |
| P7 token 安全 | 环境变量，不进 yaml |
| P8 时钟/时区 | 全程 UTC + ISO 日期 |
| P9 SQLite 竞态 | 单进程瞬时读写，开 WAL 保险；清理与窗口错开 Δ |
| P11 形态 | cron 单次 |
| P12 拆分偏厚 | 薄拆分 |
| P13 测试注入 | 构造根注入 |
| P14 语义偏差 | 告警文案标注"参考价偏离，非可成交价" |
| P15 TG 补发 | pending_alerts 表，下个 cron 补发 |
| P16 日志/编码 | cron 下写文件（UTF-8）+ logrotate 准则 |

## 5. 架构

```
cron/systemd-timer (每日 1 次)
        │
        v
   monitor.py ──► config.load()  校验(fail-fast)
        │
        ├─► fetcher.fetch(pair)        open.er-api.com → rate 或 None；校验合理性
        ├─► store.record(pair,date,rate)   SQLite，(pair,date) 唯一
        ├─► analyzer.evaluate(...)    net-change + 方向 + 稀疏度护栏
        ├─► alerting.should_alert(...) 边沿触发 + 方向分桶冷却
        └─► notifier.send(msg)         TG 推送 + 幂等 seq
                失败 → pending_alerts，下个 cron 补发
                拉取连续失败 → "源失联"自检告警
```

薄拆分 + 构造根注入（便于单测）：

- `src/config.py` — 加载 + fail-fast 校验
- `src/fetcher.py` — 拉价 + 数据合理性校验（鸭子类型接口）
- `src/store.py` — SQLite 读写 + 窗口查询 + 清理
- `src/analyzer.py` — net-change 计算 + 稀疏度护栏（纯逻辑）
- `src/alerting.py` — 边沿触发 + 方向分桶冷却（纯逻辑）
- `src/notifier.py` — TG 推送 + 幂等 seq + 失败补发
- `src/monitor.py` — 编排 + `build_app(config)` 根注入
- `monitor_cli.py` — argparse 入口，cron 调用

## 6. 核心算法

### 6.1 net-change

```
窗口 = 最近 N 天（ISO 日期，ts in [today-N, today]）
若窗口内有效 tick 数 < K 或日期跨度 < N·0.8 → "数据不足"，不告警
否则：
  earliest = 窗口最早那天 rate
  latest   = 今天 rate
  net_change_pct = (latest - earliest) / max(earliest, eps) × 100   # 带符号
  direction = up if net_change_pct > 0 else down
  exceeded = abs(net_change_pct) >= threshold
```

### 6.2 冷却去重（边沿触发 + 方向分桶）

`alert_state` 表：`(pair, last_alert_ts, last_alert_direction, was_exceeded)`

- 只在 `was_exceeded=False` 跃迁到 `exceeded=True` 时告警（边沿触发）→ 持续超阈不重推
- 同方向冷却期内（默认与窗口同量级，单位天）不重推；反向超阈立即打破冷却告警
- 每次跑完写回 alert_state

### 6.3 健壮性护栏

- rate 入库前校验：>0、量级合理、相对上次跳变合理；异常拒写并记错误
- fetcher 连续失败 / 价连续无变化 N 次（默认 3）→ "源失联"自检告警
- TG 幂等：告警带递增 seq
- TG 推送失败 → 写 `pending_alerts`，下次补发
- 全程 UTC + ISO 日期

### 6.4 配置 fail-fast 校验

货币对格式、`threshold>0`、`window>=1`、`cooldown>=0`、`min_ticks>=2`、环境变量 token/chat_id 非空等；非法 `exit 1`。

## 7. 安全

- TG 凭证走环境变量，cron wrapped 或 systemd `EnvironmentFile=`（chmod 600）
- `config.yaml` 仅含监控参数，不含任何凭证
- 提供 `config.example.yaml`，`.gitignore` 忽略 `config.yaml`、`data/*.db`、`logs/`

## 8. 项目结构

```
exchange-rate-monitor/
  config.example.yaml
  pyproject.toml / requirements.txt
  src/{config,fetcher,store,analyzer,alerting,notifier,monitor}.py
  monitor_cli.py
  tests/
  deploy/{exchange-monitor.timer, exchange-monitor.service, env.example}
  README.md
  specs/2026-07-24-exchange-rate-monitor-design.md
```

## 9. 告警文案

```
💱 USD/CNY 7日净涨跌告警
方向: 上涨 ↑
幅度: +1.23%（7日，6.78 → 6.86）
阈值: 1.0%  窗口: 7天
*基于每日参考价偏离，非可成交盘中价波动
```

## 10. 成本

| 项 | 成本 |
|---|---|
| 数据源 | ¥0 |
| 月 API 请求量 | ~30 次 |
| 服务器 | 既有，无新增 |
| 开发 | 约 4–6 小时 |

## 11. 验证

1. 单测 `pytest`：analyzer / alerting / store
2. 本机 dry-run：fake 注入序列验证分支
3. 真实拉取：`--once` 拉取 USD/CNY 写库
4. TG 推送：构造超阈序列收到消息
5. 冷启动：空 DB 不告警
6. 部署：scp 上云、systemd-timer、journalctl 验证
7. 自检：fetcher 连续返回 None 收到"源失联"告警