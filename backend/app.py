"""系统监控平台：Flask 页面、后台采样、事件和通知。"""

import argparse
from dataclasses import asdict
import logging
from pathlib import Path
import signal
import sqlite3
import sys

# 统一管道中的中文输出编码。
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from flask import Flask, jsonify, request, send_from_directory

from alert_store import AlertStore
from collectors import psutil_collector as pc
from collectors import security_checker as sc
from collectors import tools_collector as tc
from monitor import Monitor
from notifications import DeepSeek, Mailer
from settings import ROOT, load_settings


FRONTEND = ROOT / "frontend"
app = Flask(__name__, static_folder=None)


def success(data):
    return jsonify({"code": 0, "data": data})


def failure(message, status):
    return jsonify({"code": status, "msg": message}), status


@app.route("/")
def index():
    return send_from_directory(FRONTEND, "index.html")


@app.route("/<path:path>")
def static_files(path):
    return send_from_directory(FRONTEND, path)


@app.route("/api/system")
def api_system():
    return success(pc.get_system_info())


@app.route("/api/metrics")
def api_metrics():
    monitor = app.extensions.get("monitor")
    snapshot = monitor.latest if monitor else None
    if snapshot is None:
        return failure("正在等待首份采样", 503)
    return success({
        **snapshot["metrics"],
        "sampled_at": snapshot["sampled_at"],
        "sample_failed": monitor.sample_error,
    })


@app.route("/api/processes")
def api_processes():
    sort_by = request.args.get("sort", "cpu")
    try:
        limit = int(request.args.get("limit", "15"))
    except ValueError:
        return failure("limit 须为 1–50 的整数", 400)
    if not 1 <= limit <= 50 or sort_by not in {"cpu", "mem"}:
        return failure("sort 须为 cpu 或 mem，limit 须为 1–50", 400)
    return success(pc.get_processes(sort_by, limit))


@app.route("/api/security")
def api_security():
    try:
        return success(sc.run_all_checks())
    except Exception:
        app.logger.exception("安全检查失败")
        return failure("安全检查失败", 500)


@app.route("/api/compare")
def api_compare():
    try:
        return success(tc.compare())
    except Exception:
        app.logger.exception("工具对比采样失败")
        return failure("工具对比采样失败", 500)


@app.route("/api/alerts")
def api_alerts():
    monitor = app.extensions.get("monitor")
    if monitor is None:
        return failure("告警采集尚未启动", 503)
    settings = monitor.settings
    try:
        events = monitor.store.history()
    except sqlite3.Error:
        app.logger.exception("读取告警记录失败")
        return failure("读取告警记录失败", 503)
    snapshot = monitor.latest
    return success({
        "sampled_at": snapshot["sampled_at"] if snapshot else None,
        "sample_failed": monitor.sample_error,
        "sample_seconds": settings.sample_seconds,
        "smtp_configured": settings.mail_ready,
        "ai_configured": settings.ai_ready,
        "ai_wait_seconds": settings.ai_wait,
        "recovery_mail": settings.recovery_mail,
        "rules": {metric: asdict(rule) for metric, rule in settings.rules.items()},
        "events": events,
    })


@app.errorhandler(404)
def not_found(_error):
    return failure("not found", 404)


def shutdown_on_signal(_signal, _frame):
    raise KeyboardInterrupt


def main():
    from waitress import create_server

    parser = argparse.ArgumentParser(description="系统监控平台 · AI 分析和邮件告警")
    parser.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1"])
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--database", type=Path, default=ROOT / "data" / "alerts.sqlite3")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--test-email", action="store_true", help="向配置文件的收件地址发送一封测试邮件")
    action.add_argument("--test-ai", action="store_true", help="发送一份示例数据以检查模型连接")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    try:
        settings = load_settings(args.config)
    except (OSError, ValueError) as error:
        parser.exit(2, f"无法读取配置：{error}\n")
    except Exception:
        parser.exit(2, "配置格式无效，请按 config.example.ini 检查。\n")

    if args.test_email:
        state, detail = Mailer(settings).send(
            "【系统监控】SMTP 测试邮件",
            "这是一封通过项目配置发出的测试邮件，用于确认收件链路。",
        )
        print("SMTP 已接受，请核对收件箱。" if state == "accepted" else detail)
        return 0 if state == "accepted" else 1
    if args.test_ai:
        state, detail = DeepSeek(settings).analyze({
            "alert": "测试样本",
            "trigger_snapshot": {"cpu_percent": 50, "memory_percent": 62, "disk_percent": 92},
        })
        print(f"{state} · {detail}")
        return 0 if state in {"ready", "partial"} else 1

    server = create_server(app, host=args.host, port=args.port, threads=8)
    monitor = None
    try:
        monitor = Monitor(settings, AlertStore(args.database))
        app.extensions["monitor"] = monitor
        monitor.start()
        signal.signal(signal.SIGTERM, shutdown_on_signal)
        logging.info("系统监控已启动 · http://%s:%s", args.host, args.port)
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
        if monitor is not None:
            monitor.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
