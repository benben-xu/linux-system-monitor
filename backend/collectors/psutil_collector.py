# -*- coding: utf-8 -*-
"""psutil 系统信息采集模块：CPU / 内存 / 磁盘 / 网络 / 进程 / 系统静态信息"""
import platform
import socket
import datetime
import psutil


def _ts():
    return datetime.datetime.now().strftime("%H:%M:%S")


def get_system_info():
    """静态系统信息（变化少，前端只需请求一次）"""
    boot = datetime.datetime.fromtimestamp(psutil.boot_time())
    uname = platform.uname()
    return {
        "hostname": socket.gethostname(),
        "os": f"{uname.system} {uname.release}",
        "os_full": f"{uname.system} {uname.release} {uname.version}",
        "kernel": uname.version,
        "arch": uname.machine,
        "python": platform.python_version(),
        "cpu_model": _cpu_model(),
        "cpu_cores_logical": psutil.cpu_count(logical=True),
        "cpu_cores_physical": psutil.cpu_count(logical=False),
        "total_mem_gb": round(psutil.virtual_memory().total / 1024**3, 2),
        "total_swap_gb": round(psutil.swap_memory().total / 1024**3, 2),
        "boot_time": boot.strftime("%Y-%m-%d %H:%M:%S"),
        "uptime": _uptime(boot),
        "platform": uname.system,  # Windows / Linux
    }


def _cpu_model():
    if platform.system() == "Windows":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as k:
                return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except Exception:
            pass
    else:
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if "model name" in line:
                        return line.split(":", 1)[1].strip()
        except Exception:
            pass
    return platform.processor() or "Unknown"


def _uptime(boot):
    delta = datetime.datetime.now() - boot
    days, rem = divmod(int(delta.total_seconds()), 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    return f"{days}天 {hours}小时 {mins}分钟"


_cpu_prev = {"time": None, "idle": 0.0, "total": 0.0, "percent": 0.0}


def _cpu_percent_cached():
    """手工差分计算总体 CPU 使用率。

    不用 cpu_percent(interval=None)：它返回"距上次调用"的平均值，
    而上次调用时刻是全局共享的——对比分析页等任何地方调用
    cpu_percent 都会重置基线，导致监控页采样窗口过短、读数趋近 0。
    这里自行维护差分基线，采样间隔不足 0.5 秒时返回上次缓存值。
    """
    t = psutil.cpu_times()
    idle = t.idle + getattr(t, "iowait", 0.0)
    total = float(sum(t))
    global _cpu_prev
    if _cpu_prev["time"] is not None:
        dt = (datetime.datetime.now() - _cpu_prev["time"]).total_seconds()
        dtotal = total - _cpu_prev["total"]
        if dt >= 0.5 and dtotal > 0:
            didle = idle - _cpu_prev["idle"]
            pct = (1.0 - didle / dtotal) * 100.0
            _cpu_prev["percent"] = max(0.0, min(100.0, pct))
            _cpu_prev["time"] = datetime.datetime.now()
            _cpu_prev["idle"] = idle
            _cpu_prev["total"] = total
    else:
        _cpu_prev["time"] = datetime.datetime.now()
        _cpu_prev["idle"] = idle
        _cpu_prev["total"] = total
    return round(_cpu_prev["percent"], 1)


def get_cpu():
    per_core = psutil.cpu_percent(interval=None, percpu=True)
    freq = psutil.cpu_freq()
    ctx = psutil.cpu_stats()
    data = {
        "time": _ts(),
        "percent": _cpu_percent_cached(),
        "per_core": per_core,
        "load_avg": _load_avg(),
        "ctx_switches": ctx.ctx_switches,
        "interrupts": ctx.interrupts,
    }
    if freq:
        data["freq_mhz"] = round(freq.current or 0)
    return data


def _load_avg():
    if hasattr(psutil, "getloadavg"):
        try:
            la = psutil.getloadavg()
            cores = psutil.cpu_count(logical=True) or 1
            # Windows 无负载均值概念，按核心数归一化为百分比便于对比
            return {"1m": round(la[0], 2), "5m": round(la[1], 2), "15m": round(la[2], 2),
                    "percent": round(la[0] / cores * 100, 1)}
        except Exception:
            pass
    return {"1m": 0, "5m": 0, "15m": 0, "percent": 0}


def get_memory():
    vm = psutil.virtual_memory()
    sw = psutil.swap_memory()
    return {
        "time": _ts(),
        "used_gb": round(vm.used / 1024**3, 2),
        "total_gb": round(vm.total / 1024**3, 2),
        "available_gb": round(vm.available / 1024**3, 2),
        "percent": vm.percent,
        "swap_used_gb": round(sw.used / 1024**3, 2),
        "swap_total_gb": round(sw.total / 1024**3, 2),
        "swap_percent": sw.percent,
    }


def get_disk():
    parts = []
    for p in psutil.disk_partitions(all=False):
        if "cdrom" in p.opts or not p.fstype:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
            parts.append({
                "device": p.device, "mount": p.mountpoint, "fstype": p.fstype,
                "total_gb": round(u.total / 1024**3, 1),
                "used_gb": round(u.used / 1024**3, 1),
                "free_gb": round(u.free / 1024**3, 1),
                "percent": u.percent,
            })
        except (PermissionError, OSError):
            continue
    io = psutil.disk_io_counters()
    io_data = {}
    if io:
        io_data = {
            "read_mb": round(io.read_bytes / 1024**2, 1),
            "write_mb": round(io.write_bytes / 1024**2, 1),
            "read_count": io.read_count,
            "write_count": io.write_count,
        }
        busy = getattr(io, "busy_time", None)  # busy_time 仅 Linux 提供
        if busy is not None:
            io_data["busy_time"] = busy
    return {"partitions": parts, "io": io_data}


_net_prev = {"time": None, "sent": 0, "recv": 0}


def get_network():
    io = psutil.net_io_counters()
    now = datetime.datetime.now()
    sent_rate = recv_rate = 0.0
    global _net_prev
    if _net_prev["time"]:
        dt = (now - _net_prev["time"]).total_seconds()
        if dt > 0:
            sent_rate = max(0.0, (io.bytes_sent - _net_prev["sent"]) / dt / 1024)
            recv_rate = max(0.0, (io.bytes_recv - _net_prev["recv"]) / dt / 1024)
    _net_prev = {"time": now, "sent": io.bytes_sent, "recv": io.bytes_recv}
    conns = _safe_connections()
    established = sum(1 for c in conns if c.status == psutil.CONN_ESTABLISHED)
    listen = sum(1 for c in conns if c.status == psutil.CONN_LISTEN)
    ifaces = []
    for name, addrs in (psutil.net_if_addrs() or {}).items():
        ipv4 = next((a.address for a in addrs if a.family == socket.AF_INET), None)
        if ipv4:
            ifaces.append({"name": name, "ip": ipv4})
    return {
        "time": _ts(),
        "sent_kb": round(io.bytes_sent / 1024, 1),
        "recv_kb": round(io.bytes_recv / 1024, 1),
        "sent_rate_kbs": round(sent_rate, 1),
        "recv_rate_kbs": round(recv_rate, 1),
        "packets_sent": io.packets_sent,
        "packets_recv": io.packets_recv,
        "errin": io.errin, "errout": io.errout,
        "dropin": io.dropin, "dropout": io.dropout,
        "connections_total": len(conns),
        "connections_established": established,
        "connections_listen": listen,
        "interfaces": ifaces,
    }


def _safe_connections(kind="inet"):
    try:
        return psutil.net_connections(kind=kind)
    except psutil.AccessDenied:
        # Windows 无需管理员即可部分获取；失败则降级
        return []


def get_processes(sort_by="cpu", limit=15):
    cores = psutil.cpu_count(logical=True) or 1
    procs = []
    for p in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_percent", "status"]):
        try:
            info = p.info
            name = (info["name"] or "?")
            # System Idle Process 是 Windows 的"空闲统计"伪进程，
            # 系统越空闲其数值越大（核数x100%），任务管理器同样排除它
            if info["pid"] == 0 or name.lower() == "system idle process":
                continue
            procs.append({
                "pid": info["pid"],
                "name": name[:40],
                "user": (info["username"] or "-").split("\\")[-1][:20],
                # psutil 进程占用率为单核口径(100%=跑满1核)，除以核心数
                # 归一化为整机口径(100%=全部核心跑满)，与总 CPU 读数一致
                "cpu": round((info["cpu_percent"] or 0) / cores, 1),
                "mem": round(info["memory_percent"] or 0, 1),
                "status": info["status"] or "-",
            })
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    key = "cpu" if sort_by == "cpu" else "mem"
    procs.sort(key=lambda x: x[key], reverse=True)
    total = len(procs)
    return {"total": total, "list": procs[:limit]}


def get_all_metrics():
    """一次请求返回全部实时指标（前端轮询此接口）"""
    return {
        "cpu": get_cpu(),
        "memory": get_memory(),
        "disk": get_disk(),
        "network": get_network(),
    }
