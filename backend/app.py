# -*- coding: utf-8 -*-
"""系统监控平台 - 后端服务（Flask + psutil + vmstat/iostat）

跨平台支持 Windows / Linux：
  python app.py [--port 5000]
前端由本服务直接托管（同源，无 CORS 问题），浏览器访问 http://127.0.0.1:5000
"""
import argparse
import os
import sys

# 输出重定向到管道/文件时（如后台运行、日志收集），Python 默认使用系统区域编码
# （Windows 下为 GBK），会导致中文在 UTF-8 终端中显示乱码，这里强制统一为 UTF-8
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, jsonify, send_from_directory

from collectors import psutil_collector as pc
from collectors import tools_collector as tc
from collectors import security_checker as sc

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.normpath(os.path.join(BASE_DIR, "..", "frontend"))

app = Flask(__name__, static_folder=None)


# ------------------------------------------------------------- 前端托管 ----

@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/<path:path>")
def static_files(path):
    return send_from_directory(FRONTEND_DIR, path)


# --------------------------------------------------------------- API ----

@app.route("/api/system")
def api_system():
    """静态系统信息（前端只需请求一次）"""
    return jsonify({"code": 0, "data": pc.get_system_info()})


@app.route("/api/metrics")
def api_metrics():
    """实时指标快照：CPU / 内存 / 磁盘 / 网络（前端每 2 秒轮询）"""
    try:
        return jsonify({"code": 0, "data": pc.get_all_metrics()})
    except Exception as e:
        return jsonify({"code": 1, "msg": str(e)}), 500


@app.route("/api/processes")
def api_processes():
    from flask import request
    sort_by = request.args.get("sort", "cpu")
    limit = request.args.get("limit", 15, type=int)
    limit = max(1, min(limit, 50))
    if sort_by not in {"cpu", "mem"}:
        return jsonify({"code": 1, "msg": "sort must be cpu or mem"}), 400
    return jsonify({"code": 0, "data": pc.get_processes(sort_by, limit)})


@app.route("/api/security")
def api_security():
    """安全检测：权限 / 防火墙 / 端口暴露 / 敏感文件 / SSH / Defender / 资源"""
    try:
        return jsonify({"code": 0, "data": sc.run_all_checks()})
    except Exception as e:  # noqa: BLE001
        return jsonify({"code": 1, "msg": str(e)}), 500


@app.route("/api/compare")
def api_compare():
    """vmstat/iostat(Linux) 或 typeperf(Windows) 与 psutil 的对比分析"""
    try:
        return jsonify({"code": 0, "data": tc.compare()})
    except Exception as e:  # noqa: BLE001
        return jsonify({"code": 1, "msg": str(e)}), 500


@app.errorhandler(404)
def not_found(_):
    return jsonify({"code": 404, "msg": "not found"}), 404


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="系统监控平台后端")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    # 预热 psutil cpu_percent 首次采样
    pc.get_cpu()
    print(f"* 系统监控平台已启动: http://{args.host}:{args.port}")
    print(f"* 平台: {os.name} / 前端目录: {FRONTEND_DIR}")
    if args.host != "127.0.0.1":
        parser.error("For this unauthenticated local dashboard, only 127.0.0.1 is supported.")
    app.run(host=args.host, port=args.port, debug=False, threaded=True)
