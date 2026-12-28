# Linux System Monitor v2.0 | 系统监控平台

An AI-assisted educational project for local system monitoring, built with Flask, psutil, Chart.js and SQLite. Version 2 adds persistent threshold alerts, optional model-assisted analysis and email notifications. It is not a production observability or vulnerability-audit system.

## Features / 功能

- CPU, memory/Swap, disk partitions, network throughput and top processes.
- Linux vmstat/iostat or Windows typeperf comparison; read-only heuristic security checks.
- Fixed background sampling (default 5 seconds); browser polls and shows a bounded chart history.
- Threshold alerts for CPU (85%/60 s), memory (90%/60 s) and each disk (90%/120 s), with configurable recovery thresholds and durations.
- SQLite alert events, deduplication, recovery and delivery records. Uncertain SMTP delivery is not automatically retried.
- Optional OpenAI-compatible model analysis (including self-hosted DeepSeek-compatible endpoints). If unavailable, the alert uses measured system data instead.
- Optional TLS SMTP; alert email includes trigger-time and most recent sampled status. Alert center is read-only.

## AI-assisted deployment / AI 辅助部署

Using Codex, Claude Code, or another coding agent? Ask it to **deploy and verify this project according to [AGENTS.md](AGENTS.md)**. The guide covers Windows/Linux/macOS installation, smoke tests, optional private AI/SMTP configuration, and safe local-only operation.

使用 AI 编程助手时，可直接输入：“请读取 AGENTS.md，部署并验证此项目，不要修改其他系统服务。”

## Run locally

Python 3.10+ and Node.js/npm are required. Optional Linux comparison tools: procps and sysstat.

```sh
npm ci
python -m venv .venv
# Linux: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
python backend/app.py
```

Open http://127.0.0.1:5000. The dashboard works without AI or email credentials. Chart.js is installed via npm, not committed.

### Optional AI and mail
Copy `config.example.ini` to `config.ini`. Fill in the `[deepseek]` and/or `[smtp]` sections privately, and restart the application. The model endpoint receives a resource snapshot and recent summary; the configured mail server receives the alert and host information. Use only endpoints and recipients you trust. Prefer HTTPS for remote model endpoints; do not send credentials over untrusted HTTP networks. On Linux keep the configuration file and data directory private (e.g. `chmod 600 config.ini`). Never commit your credentials or data.

The explicit commands below make real configured service calls; run only if you intend to test your own endpoints.

```sh
python backend/app.py --test-ai
python backend/app.py --test-email
```

Local alerts are recorded in `data/alerts.sqlite3`. The optional user-level systemd unit in `deploy/` assumes a checkout at `~/linux-system-monitor`; edit the paths if needed.

## Tests

```sh
python -m unittest discover -s tests -v
```

Tests use synthetic samples, temporary SQLite databases, mocked SMTP, and a loopback-only fake model for API compatibility. No real mail or external AI call is needed.

## Privacy and limitations

Run as a regular user. This public version listens only on loopback (127.0.0.1); it has no authentication, so do not expose it through a tunnel, port forwarding or reverse proxy. Live results and alerts can reveal host information, processes, accounts, network addresses, mount names and local security settings. The dashboard is not a general historical time-series database; it retains the chart history in memory and records alert events locally. Security checks are heuristic, and a score is not evidence of protection. AI suggestions are advisory, not executed. SMTP acceptance does not prove receipt.

Only source, example settings, tests and generic deployment configuration are distributed. No real monitoring records, model keys, mailbox credentials, university reports/screenshots, personal paths, alternative frontend assets or fonts are included. Flask, psutil, Waitress and Chart.js are installed separately under their respective licenses.

## 中文简介

在原有的实时监控、进程分析、系统工具对比、安全检测基础上，v2.0 加入后台采样、持续超限与恢复告警、可选 AI 分析、SMTP 邮件、SQLite 事件记录和告警中心。默认无需填写任何密钥即可本地运行。告警规则可以在配置文件中调整；不要公开自己的配置或数据库。
