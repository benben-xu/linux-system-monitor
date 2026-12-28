# Agent deployment guide / AI 部署指南

These instructions describe how to deploy and verify this repository for its owner. They apply only to this checkout. Follow the user's current request and environment permissions; do not make unrelated system changes.

## 1. Inspect the environment

- Read `README.md`, `backend/requirements.txt`, `package.json` and `config.example.ini`.
- Check the OS, current working directory, Python (3.10+), Node.js and npm.
- Choose a non-admin user, an isolated virtual environment, and an unused loopback port (default 5000). Do not stop an existing service or overwrite another checkout.
- For updates, inspect Git status first. Preserve uncommitted user changes, existing private configuration, and the alert database. Do not reset or delete them.

## 2. Install and start locally

Run commands from the repository root. Use the virtual environment's Python directly; activation is optional.

**Windows (PowerShell):**

```powershell
npm.cmd ci
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -B backend/app.py
```

If `py` is unavailable, check that `python --version` is at least 3.10 and use `python -m venv .venv`.

**Linux/macOS:**

```bash
npm ci
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -B backend/app.py
```

Do not reinstall dependencies unnecessarily if the existing environment is healthy. If system tools are missing, explain why; `vmstat` and `iostat` are optional Linux tools, not blockers for the basic dashboard.

Open **http://127.0.0.1:5000**. If the port is occupied, use `--port 5001` or another free port and tell the owner which address to open. The application intentionally allows only `127.0.0.1`; do not expose this unauthenticated dashboard to a LAN, public tunnel, reverse proxy or Internet.

## 3. Verify deployment rather than just reporting installation

Run the tests with the virtual environment's Python:

```text
python -m unittest discover -s tests -v
```

Replace `python` with the platform-specific virtual environment executable above. Check that all tests pass. The tests use local synthetic fixtures, a mock SMTP transport, and a loopback model endpoint.

After the first background sample, verify HTTP 200 for:

- `/` (dashboard)
- `/lib/chart.umd.min.js` (local chart dependency)
- `/api/system`
- `/api/metrics` (CPU, memory, disk, network and sampled_at)
- `/api/processes?limit=3`
- `/api/alerts` (alert center data and configuration status)

For example, on Windows use `Invoke-RestMethod http://127.0.0.1:5000/api/alerts`; on Linux/macOS use `curl --fail --silent http://127.0.0.1:5000/api/alerts`. Check results locally and summarize status rather than dumping real host data into logs or chats. A temporary HTTP 503 on metrics before the first sample is expected; retry briefly. Some process or tool checks may take longer to complete.

If available, open the browser and check the dashboard and Alert Center render with no JavaScript errors. Do not claim a UI test unless actually performed. Do not claim a real AI request or email succeeded unless explicitly verified.

## 4. Optional AI and email configuration

Basic monitoring works without credentials. Do not fill in secrets or use external endpoints by default.

- If the owner asks for model analysis, copy `config.example.ini` to `config.ini` only if that file doesn't already exist. In `[deepseek]`, configure the owner's trusted OpenAI-compatible base URL and model. A local example is `http://127.0.0.1:11434/v1`. Prefer HTTPS for remote endpoints. Use the owner's private configuration; never request a secret in a public issue or print a secret in logs.
- For email alerts, configure `[smtp]` privately: host, port, TLS mode, account/app-specific password, sender and recipient. Confirm the intended recipient. Model requests can disclose resource and mount data; email alerts include host information.
- On Linux restrict access to private configuration (`chmod 600 config.ini`) and data. Do not commit `config.ini`, API keys, SMTP credentials, databases, logs, screenshots of real hosts or other private information.
- `--test-ai` and `--test-email` make real configured calls. Run them only when the owner explicitly requests testing those endpoints and agrees to the data being sent. The automated regression tests do not need real services.
- Do not fabricate results, artificially overload the computer or run destructive commands to trigger alerts. Use synthetic tests for threshold and recovery scenarios.

## 5. Optional persistent Linux deployment

Only configure auto-start if the owner requests it. The sample `deploy/linux-system-monitor.service` expects `~/linux-system-monitor`; inspect and adapt paths to the actual checkout and verify it stays loopback-only.

```bash
mkdir -p ~/.config/systemd/user/
cp deploy/linux-system-monitor.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now linux-system-monitor.service
systemctl --user status linux-system-monitor.service --no-pager
```

Do not overwrite an existing service file without checking it. If systemd is unavailable, use an appropriate user-level supervisor only with the owner's agreement. Avoid root, global firewall changes and any operating-system restart.

## 6. Handoff

Report the exact checkout/version, installation status, process/service status, URL, tests passed, and whether AI/SMTP are unconfigured or verified. Explain only actual blockers. On request, show how to stop the newly created service; preserve the source and alert database. Never publish the owner's private configuration.

## 中文摘要

AI 接到“帮我部署此项目”后，应先检查系统和依赖，再建立独立虚拟环境、安装依赖、运行并验证仪表盘。默认仅本机访问，不依赖模型密钥和 SMTP；AI 分析、发信与开机自启均为可选功能。不要修改无关服务，也不要把真实配置、数据库或监控数据上传到仓库。