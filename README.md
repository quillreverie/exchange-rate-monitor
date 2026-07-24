# exchange-rate-monitor

监控配置的汇率货币对，最近 N 天**净涨跌**超过阈值则经 **Telegram Bot** 推送告警。

> 数据源为 `open.er-api.com` 免费无 key 源，**每日刷新一次参考价**——所以这是"日级参考价偏离监控"，**非盘中实时波动监控**。告警文案会注明"基于每日参考价偏离，非可成交盘中价波动"。

## 工作方式

- 每日 cron / systemd-timer 触发一次脚本：拉当日参考价 → 写 SQLite → 算每币对近 N 天净涨跌 → 超阈且方向/边沿判定通过 → Telegram 推送。
- 告警去重采用 **边沿触发 + 方向分桶冷却**：持续超阈不重复推；探测到反向超阈立即打破冷却告警；同方向冷却期内（默认 7 天）不重推。
- 冷启动：DB 内某币对历史不足 `min_ticks` → 不告警，先积累数据。
- 失败拉取连续 `source_fail_threshold` 次 → 推送"源失联"自检告警。
- Telegram 推送失败 → 入 `pending_alerts`，下次触发先补发。

## 安装

```bash
git clone <this repo> exchange-rate-monitor
cd exchange-rate-monitor
python -m venv .venv
# Windows: .venv\Scripts\activate ; Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

## 配置

```bash
cp config.example.yaml config.yaml   # 编辑货币对/窗口/阈值
```

`config.yaml` 仅含监控参数，**不含任何凭证**。Telegram token 与 chat_id 走环境变量：

```bash
export TG_BOT_TOKEN=123456:abcdef
export TG_CHAT_ID=-100123456789
```

变量含义见 `deploy/env.example`。从 [@BotFather](https://t.me/BotFather) 获取 token；`chat_id` 可从 [@userinfobot](https://t.me/userinfobot) 获取（群组以 `-100` 开头）。

## 本地试跑

```bash
# dry-run：真实拉取与计算并打印决策，但不推送、不写库、不写状态（只读）
TG_BOT_TOKEN=x TG_CHAT_ID=y python monitor_cli.py --config config.example.yaml --dry-run

# 真实单次：拉价、写库、超阈则推送
TG_BOT_TOKEN=<真实> TG_CHAT_ID=<真实> python monitor_cli.py

# 冷启动下（DB 空或不足 min_ticks）不会告警，属正常。
```

测试：`pytest -q`

## 上云部署（Linux）

```bash
scp -r exchange-rate-monitor user@server:/opt/
ssh user@server
cd /opt/exchange-rate-monitor
python -m venv .venv && source .venv/bin/activate
pip install -e .

cp deploy/env.example deploy/env
chmod 600 deploy/env
# 编辑 deploy/env 填入真实 TG_BOT_TOKEN / TG_CHAT_ID

cp config.example.yaml config.yaml   # 按需改币对/窗口/阈值

# 装 systemd unit
sudo cp deploy/exchange-monitor.service /etc/systemd/system/
sudo cp deploy/exchange-monitor.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now exchange-monitor.timer
systemctl status exchange-monitor.timer

# 立即手动跑一次并看日志
sudo systemctl start exchange-monitor.service
journalctl -u exchange-monitor.service -n 50
```

timer 每天 UTC 00:30 触发；改 `config.yaml` 后**下次触发即生效**（oneshot 模式每次都重读配置，无需重启 timer）。

## 常见问题

- **收不到告警**：先 dry-run 看日志；确认窗口数据已积累到 `min_ticks`；确认阈值未设过大。
- **CNY 不可成交**：免费源给的是参考价，告警为"偏离"判断，别拿来下单。
- **想改币对**：改 `config.yaml` 的 `pairs`，`quote` 是 `open.er-api.com` USD 基准 rates 里的 key，如 `CNY` / `CNH` / `KRW`。
- **想换数据源**：实现 `fetcher.Fetcher` Protocol，在 `build_app` 注入。
- **数据库/日志文件膨胀**：日志需自行 logrotate；SQLite 历史数据量很小（每币对每天 1 行）。

## 成本

- 数据源：¥0（免费无 key）
- 月请求量：~30 次（每日 1 次；同进程多币对共享缓存，不随币对数放大），远低于任何封禁线
- 服务器：既有云主机，无新增