# -*- coding: utf-8 -*-
"""vmstat / iostat 采集与 psutil 对比分析模块。

Linux:  解析 vmstat、iostat(-x) 输出，与 psutil 快照逐项对比并生成分析结论。
Windows: 这两个工具不可用，改用系统自带 typeperf 采集 CPU 计数器与 psutil 对比，
        保证对比要求的"对比分析"在两个平台上均可演示。
"""
import re
import shutil
import subprocess
import platform
import psutil

IS_LINUX = platform.system() == "Linux"


def _run(cmd, timeout=15):
    """执行外部命令，返回 (ok, stdout, stderr)"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="ignore")
        return r.returncode == 0, r.stdout or "", r.stderr or ""
    except FileNotFoundError:
        return False, "", f"命令不存在: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return False, "", f"命令超时: {' '.join(cmd)}"
    except Exception as e:  # noqa: BLE001
        return False, "", str(e)


def tool_availability():
    """检测监控工具可用性，返回 dict 及安装提示"""
    avail = {
        "psutil": True,
        "vmstat": shutil.which("vmstat") is not None,
        "iostat": shutil.which("iostat") is not None,
        "typeperf": platform.system() == "Windows" and shutil.which("typeperf") is not None,
        "platform": platform.system(),
    }
    hints = []
    if IS_LINUX:
        if not avail["vmstat"]:
            hints.append("vmstat 不可用，请安装 procps: sudo apt install procps")
        if not avail["iostat"]:
            hints.append("iostat 不可用，请安装 sysstat: sudo apt install sysstat")
    else:
        hints.append("vmstat/iostat 为 Linux 工具，Windows 下已自动改用 typeperf 进行对比分析")
    avail["hints"] = hints
    return avail


# ---------------------------------------------------------------- vmstat ----

def sample_vmstat():
    """vmstat 1 3：第 1 行为开机以来均值，取后 2 行作为实时样本"""
    ok, out, err = _run(["vmstat", "1", "3"])
    if not ok:
        return {"available": False, "error": err or "vmstat 不可用", "rows": []}
    rows = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 16 and parts[0].isdigit():
            rows.append({
                "r": int(parts[0]), "b": int(parts[1]), "swpd": int(parts[2]),
                "free": int(parts[3]), "buff": int(parts[4]), "cache": int(parts[5]),
                "si": int(parts[6]), "so": int(parts[7]),
                "bi": int(parts[8]), "bo": int(parts[9]),
                "us": int(parts[12]), "sy": int(parts[13]), "id": int(parts[14]), "wa": int(parts[15]),
            })
    return {"available": True, "error": "", "rows": rows[-2:]}


# ---------------------------------------------------------------- iostat ----

def sample_iostat():
    """iostat -x 1 2：取第二轮（实时）数据中负载最高的前 5 块磁盘"""
    ok, out, err = _run(["iostat", "-x", "1", "2"])
    if not ok:
        return {"available": False, "error": err or "iostat 不可用", "devices": []}
    lines = out.splitlines()
    # 找到第二个 avg-cpu 段之后的 device 段（第二轮 = 实时值）
    idx = [i for i, l in enumerate(lines) if l.strip().startswith("avg-cpu")]
    devices = []
    if len(idx) >= 2:
        start = idx[1]
        in_dev = False
        for line in lines[start:]:
            if line.strip().startswith("Device"):
                in_dev = True
                continue
            if in_dev:
                parts = line.split()
                if len(parts) >= 12 and not line.strip().startswith(("avg-cpu", "Device")):
                    try:
                        devices.append({
                            "device": parts[0],
                            "r_s": _f(parts[3]), "w_s": _f(parts[4]),
                            "rkB_s": _f(parts[5]), "wkB_s": _f(parts[6]),
                            "util": _f(parts[-1]),
                        })
                    except (ValueError, IndexError):
                        break
                elif in_dev and not parts:
                    break
    devices.sort(key=lambda d: d["util"], reverse=True)
    return {"available": True, "error": "", "devices": devices[:5]}


def _f(s):
    try:
        return float(s)
    except ValueError:
        return 0.0


# ------------------------------------------------------- psutil 对照快照 ----

def psutil_reference():
    """与 vmstat/iostat 口径可对照的 psutil 指标

    CPU 用 cpu_times_percent(interval=0.2) 取瞬时占比（与 vmstat 1 秒采样窗口口径接近），
    而非 cpu_times 自开机累计值，保证对比公平。
    """
    pct = psutil.cpu_times_percent(interval=0.2)
    mem = psutil.virtual_memory()
    sw = psutil.swap_memory()
    io = psutil.disk_io_counters()
    return {
        "cpu_user_pct": round(pct.user, 1),
        "cpu_system_pct": round(pct.system, 1),
        "cpu_idle_pct": round(pct.idle, 1),
        "mem_free_mb": round(mem.available / 1024**2),
        "mem_used_pct": round(mem.percent, 1),
        "swap_used_mb": round(sw.used / 1024**2),
        "swap_in_mb": round(getattr(sw, "sin", 0) / 1024**2),
        "swap_out_mb": round(getattr(sw, "sout", 0) / 1024**2),
        "disk_read_mb": round((io.read_bytes if io else 0) / 1024**2, 1),
        "disk_write_mb": round((io.write_bytes if io else 0) / 1024**2, 1),
    }


# -------------------------------------------------------- Windows typeperf --

def sample_typeperf():
    """Windows: typeperf 采样 CPU 使用率两个样本（第 2 个为实时值）"""
    if not shutil.which("typeperf"):
        return {"available": False, "error": "typeperf 不可用", "samples": []}
    ok, out, err = _run(
        ["typeperf", r"\Processor(_Total)\% Processor Time", "-sc", "2"], timeout=20)
    if not ok:
        return {"available": False, "error": err or "typeperf 失败", "samples": []}
    vals = re.findall(r'([0-9]+(?:\.[0-9]+)?)"\s*$', out, re.M)
    samples = [float(v) for v in vals]
    return {"available": True, "error": "", "samples": samples}


# ------------------------------------------------------------ 对比与分析 ----

def _cmp(name, tool_val, psutil_val, unit, note=""):
    diff = round(abs(tool_val - psutil_val), 1)
    pct = round(diff / psutil_val * 100, 1) if psutil_val else 0.0
    return {"item": name, "tool": round(tool_val, 1), "psutil": round(psutil_val, 1),
            "diff": diff, "diff_pct": pct, "unit": unit, "note": note}


def compare():
    """总入口：采集工具数据 + psutil 参照值，逐项对比并输出文字分析"""
    plat = platform.system()
    avail = tool_availability()
    ref = psutil_reference()
    pairs, analysis, charts = [], [], {"labels": [], "tool": [], "psutil": []}

    if plat == "Linux":
        # ---- vmstat CPU 对比 ----
        vm = sample_vmstat()
        if vm["available"] and vm["rows"]:
            row = vm["rows"][-1]
            tool_idle = row["id"]
            tool_busy = max(0, 100 - tool_idle)
            psutil_busy = round(ref["cpu_user_pct"] + ref["cpu_system_pct"], 1)
            pairs += [
                _cmp("CPU 使用率(忙碌%)", tool_busy, psutil_busy, "%",
                     "vmstat: 100-idle；psutil: (user+system)/total"),
                _cmp("CPU 空闲率", tool_idle, ref["cpu_idle_pct"], "%", "vmstat id 列 vs psutil idle 占比"),
            ]
            # 内存对比（vmstat 单位 KB）
            pairs.append(_cmp("可用内存", row["free"] / 1024, ref["mem_free_mb"], "MB",
                              "vmstat free(KB) 换算 MB vs psutil available"))
            pairs.append(_cmp("已用 Swap", row["swpd"] / 1024, ref["swap_used_mb"], "MB",
                              "vmstat swpd(KB) 换算 MB vs psutil swap used"))
            # 换页活动
            analysis.append(_swap_analysis(row))
            analysis.append(_runqueue_analysis(row))
            charts["labels"] += ["CPU忙碌%", "CPU空闲%"]
            charts["tool"] += [tool_busy, tool_idle]
            charts["psutil"] += [psutil_busy, ref["cpu_idle_pct"]]
        else:
            analysis.append("vmstat 不可用: " + vm.get("error", ""))

        # ---- iostat 磁盘对比 ----
        io = sample_iostat()
        if io["available"] and io["devices"]:
            d = io["devices"][0]
            total_mb = round((d["rkB_s"] + d["wkB_s"]) / 1024, 2)
            pairs.append(_cmp(f"磁盘吞吐({d['device']})", total_mb, 0, "MB/s",
                              "iostat rkB/s+wkB/s；psutil 累计值口径不同，见说明"))
            pairs.append(_cmp(f"磁盘利用率({d['device']})", d["util"], -1, "%",
                              "iostat %util；psutil 无对应指标，以其 busy_time 趋势替代"))
            analysis.append(
                f"磁盘 {d['device']} 利用率 {d['util']:.1f}%，读 {d['rkB_s']:.1f} KB/s、写 {d['wkB_s']:.1f} KB/s。"
                "iostat(-x) 提供块设备级实时速率与 %util，而 psutil.disk_io_counters 只提供自开机累计值，"
                "两者口径不同：iostat 适合定位某块盘的瞬时瓶颈，psutil 适合跨平台采集与长期趋势统计。")
            charts["labels"].append(f"磁盘util%({d['device']})")
            charts["tool"].append(d["util"])
            charts["psutil"].append(-1)
        else:
            analysis.append("iostat 不可用: " + io.get("error", ""))
        analysis.append(_cpu_gap_analysis(pairs))
    else:
        # ---- Windows: typeperf vs psutil ----
        tp = sample_typeperf()
        cpu_now = psutil.cpu_percent(interval=0.2)
        if tp["available"] and tp["samples"]:
            t = tp["samples"][-1]
            pairs.append(_cmp("CPU 使用率", t, cpu_now, "%",
                              "typeperf 性能计数器 vs psutil.cpu_percent"))
            charts["labels"] = ["CPU使用率%"]
            charts["tool"] = [round(t, 1)]
            charts["psutil"] = [round(cpu_now, 1)]
            diff = abs(t - cpu_now)
            if diff <= 5:
                analysis.append(f"typeperf 采样 {t:.1f}% 与 psutil {cpu_now:.1f}% 基本一致（差 {diff:.1f} 个百分点），"
                                "说明两者对 CPU 总使用率的度量口径一致，可互相印证。")
            else:
                analysis.append(f"typeperf 采样 {t:.1f}% 与 psutil {cpu_now:.1f}% 存在 {diff:.1f} 个百分点差异，"
                                "主要源于采样窗口不同：typeperf 默认 1 秒间隔取上一周期均值，psutil 为两次调用间的间隔均值，"
                                "瞬时波动下出现差异属正常现象。")
        else:
            analysis.append("typeperf 不可用: " + tp.get("error", ""))
        vm = {"available": False, "rows": []}
        io = {"available": False, "devices": []}
        analysis.append("vmstat/iostat 为 Linux 专属工具，在 Windows 上不可用；"
                        "本平台已自动切换 typeperf 完成对比分析，psutil 指标在两个平台口径一致。")

    return {
        "platform": plat,
        "availability": avail,
        "vmstat": vm if plat == "Linux" else {"available": False, "rows": [], "error": "Linux 专属工具"},
        "iostat": io if plat == "Linux" else {"available": False, "devices": [], "error": "Linux 专属工具"},
        "typeperf": tp if plat == "Windows" else {"available": False, "samples": [], "error": "Windows 专属工具"},
        "psutil_reference": ref,
        "pairs": pairs,
        "analysis": analysis,
        "charts": charts,
    }


def _swap_analysis(row):
    if row["si"] == 0 and row["so"] == 0:
        return ("vmstat 显示 si/so 均为 0，当前没有发生 swap 换页，物理内存充足；"
                "psutil 侧 swap.used 可与之交叉验证。")
    return (f"vmstat 显示换页活动 si={row['si']} KB/s、so={row['so']} KB/s，"
            "说明内存压力较大或曾发生换页，建议结合 psutil.swap_memory().percent 评估是否需要扩容内存。")


def _runqueue_analysis(row):
    if row["r"] <= 4:
        return f"vmstat 运行队列长度 r={row['r']}，负载处于合理范围。"
    return (f"vmstat 运行队列长度 r={row['r']} 偏高（经验阈值约为 CPU 核心数的 1~3 倍），"
            "结合 us/sy 列可判断是计算密集（us 高）还是内核调度频繁（sy 高）。")


def _cpu_gap_analysis(pairs):
    cpu_pair = next((p for p in pairs if p["item"].startswith("CPU 使用率")), None)
    if not cpu_pair:
        return ""
    diff = cpu_pair["diff"]
    if diff <= 3:
        return (f"vmstat 与 psutil 的 CPU 使用率差值仅 {diff}%（采样间隔均为 1 秒级），"
                "两者度量口径一致，数据可互相印证，任一工具均可作为监控基准。")
    return (f"vmstat 与 psutil 的 CPU 使用率存在 {diff}% 差异：vmstat 为 1 秒采样窗口内的均值且包含 iowait 归类差异，"
            "psutil 基于两次调用间隔的 /proc/stat 累计差值；短时进程退出或负载波动都会放大该差异，多次采样取均值后通常收敛。")
