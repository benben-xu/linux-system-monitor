# -*- coding: utf-8 -*-
"""安全检测模块：权限 / 防火墙 / 暴露端口 / 敏感文件权限 / SSH 配置 / 杀毒状态。

每个检查项返回 {name, level, detail, suggestion}，level ∈ ok/warn/risk/info，
并汇总为总体安全评分（满分 100）。
"""
import os
import platform
import subprocess
import socket
import ipaddress
import psutil

IS_LINUX = platform.system() == "Linux"


def _run(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors="ignore")
        return r.returncode == 0, (r.stdout or "") + (r.stderr or "")
    except (FileNotFoundError, subprocess.TimeoutExpired, Exception):  # noqa: BLE001
        return False, ""


def _item(name, level, detail, suggestion=""):
    return {"name": name, "level": level, "detail": detail, "suggestion": suggestion}


# ------------------------------------------------------------ 权限与账户 ----

def check_privilege():
    if IS_LINUX:
        uid = os.geteuid() if hasattr(os, "geteuid") else -1
        if uid == 0:
            return _item("运行权限", "warn",
                         "当前进程以 root 身份运行（uid=0），监控程序本身权限过高",
                         "日常监控建议用普通用户运行，最小权限原则")
        # 读取登录用户
        ok, out = _run(["whoami"])
        user = out.strip() or "unknown"
        return _item("运行权限", "ok", f"当前以普通用户 {user} 运行（uid={uid}），符合最小权限原则")
    else:
        admin = False
        try:
            import ctypes
            admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:  # noqa: BLE001
            pass
        if admin:
            return _item("运行权限", "warn", "当前进程以管理员身份运行，监控程序本身权限过高",
                         "日常监控建议用普通用户运行")
        return _item("运行权限", "ok", "当前以普通用户身份运行，符合最小权限原则")


# ---------------------------------------------------------------- 防火墙 ----

def check_firewall():
    if IS_LINUX:
        for tool, args, active_kw in (
            ("ufw", ["ufw", "status"], "active"),
            ("firewalld", ["firewall-cmd", "--state"], "running"),
        ):
            ok, out = _run(args)
            if ok:
                low = out.lower()
                if active_kw in low and "inactive" not in low:
                    return _item("防火墙状态", "ok", f"{tool} 已启用: {out.strip().splitlines()[0][:80]}")
                return _item("防火墙状态", "risk", f"{tool} 未启用（{out.strip().splitlines()[0][:60]}）",
                             f"建议启用防火墙: sudo ufw enable / systemctl start firewalld")
        ok, out = _run(["iptables", "-L", "-n"])
        if ok and out.strip():
            lines = [l for l in out.splitlines() if l.strip()]
            has_rules = len(lines) > 4
            level = "ok" if has_rules else "warn"
            return _item("防火墙状态", level,
                         f"iptables 存在规则（{len(lines)} 行），未检测到 ufw/firewalld" if has_rules
                         else "iptables 无自定义规则且无 ufw/firewalld，主机可能完全依赖默认策略",
                         "建议配置 iptables 规则或启用 ufw/firewalld")
        return _item("防火墙状态", "warn", "未检测到 ufw / firewalld / iptables 管理工具",
                     "建议安装并启用防火墙: sudo apt install ufw && sudo ufw enable")
    else:
        ok, out = _run(["netsh", "advfirewall", "show", "allprofiles", "state"])
        if not ok:
            return _item("防火墙状态", "warn", "无法查询 Windows 防火墙状态（需要足够权限）")
        profiles = {}
        cur = None
        for line in out.splitlines():
            if "配置文件" in line or "Profile" in line:
                cur = line.strip()
            if cur and ("ON" in line.upper() and "STATE" in line.upper() or "启用" in line):
                profiles[cur] = "ON"
            elif cur and ("OFF" in line.upper() or "禁用" in line):
                profiles[cur] = "OFF"
        if not profiles:
            return _item("防火墙状态", "info", f"防火墙状态解析结果: {out.strip()[:100]}")
        off = [k for k, v in profiles.items() if v == "OFF"]
        if off:
            return _item("防火墙状态", "risk", f"以下网络配置文件的防火墙已关闭: {', '.join(off)}",
                         "建议开启: netsh advfirewall set allprofiles state on")
        return _item("防火墙状态", "ok", f"所有网络配置文件防火墙均已开启（{len(profiles)} 个）")


# ------------------------------------------------------------ 端口暴露 ----

_RISKY_PORTS = {
    23: "Telnet（明文协议）", 21: "FTP（明文协议）", 3389: "RDP 远程桌面",
    445: "SMB（勒索软件常用入口）", 135: "RPC（蠕虫常用入口）",
    6379: "Redis（常见未授权访问）", 27017: "MongoDB（常见未授权访问）",
    3306: "MySQL", 5432: "PostgreSQL",
}


def check_listening_ports():
    try:
        conns = psutil.net_connections(kind="inet")
    except psutil.AccessDenied:
        return _item("端口暴露", "info", "无权限枚举网络连接（Windows 需管理员），已跳过该检查")
    exposed, risky = [], []
    seen = set()
    for c in conns:
        if c.status != psutil.CONN_LISTEN or not c.laddr:
            continue
        key = (c.laddr.ip, c.laddr.port)
        if key in seen:
            continue
        seen.add(key)
        ip, port = c.laddr.ip, c.laddr.port
        if ip in ("0.0.0.0", "::") and not ip.startswith("127"):
            pname = "?"
            try:
                pname = psutil.Process(c.pid).name()[:24] if c.pid else "?"
            except Exception:  # noqa: BLE001
                pass
            exposed.append(f"{port}({pname})")
            if port in _RISKY_PORTS:
                risky.append(f"{port} - {_RISKY_PORTS[port]}")
    detail = f"共 {len(seen)} 个监听端口，其中 {len(exposed)} 个绑定全部接口: {', '.join(exposed[:12])}"
    if risky:
        return _item("端口暴露", "risk", detail + f"；高风险端口: {'; '.join(risky[:5])}",
                     "监听全部接口的高风险服务建议加防火墙规则限制来源 IP 或绑定 127.0.0.1")
    if exposed:
        return _item("端口暴露", "warn", detail, "确认这些服务均需要对外提供，否则建议绑定 127.0.0.1")
    return _item("端口暴露", "ok", f"共 {len(seen)} 个监听端口，无 0.0.0.0 全网暴露")


# -------------------------------------------------------- 可疑外联统计 ----

def check_outbound():
    try:
        conns = psutil.net_connections(kind="inet")
    except psutil.AccessDenied:
        return _item("外联连接", "info", "无权限枚举网络连接，已跳过该检查")
    ext = set()
    for c in conns:
        if c.status == psutil.CONN_ESTABLISHED and c.raddr:
            rip = c.raddr.ip
            if not rip.startswith(("127.", "10.", "192.168.", "169.254.", "::1", "fe80:")) \
                    and not _is_private(rip):
                ext.add(rip)
    if len(ext) > 30:
        return _item("外联连接", "warn", f"存在 {len(ext)} 个不同的外部 IP 连接，数量偏多",
                     "建议核对是否为预期业务流量，防范挖矿/僵尸网络类外联")
    sample = ", ".join(sorted(ext)[:8])
    return _item("外联连接", "ok", f"当前 {len(ext)} 个外部 IP 连接{('，示例: ' + sample) if sample else ''}")


def _is_private(ip):
    try:
        return ipaddress.ip_address(ip).is_private
    except ValueError:
        return True


# -------------------------------------------------------- 敏感文件权限 ----

def check_sensitive_files():
    if not IS_LINUX:
        return None  # Windows 权限模型不同，用 Defender 检查替代
    checks = [
        ("/etc/passwd", "644"), ("/etc/shadow", "640 or 600 or 000"),
        ("/etc/ssh/sshd_config", "600 or 644"), ("/etc/crontab", "600 or 644"),
    ]
    items = []
    for path, expect in checks:
        if not os.path.exists(path):
            continue
        mode = oct(os.stat(path).st_mode & 0o777)[2:]
        others_write = bool(int(mode[-1]) & 2) if mode.isdigit() and len(mode) >= 1 else False
        if path == "/etc/shadow":
            bad = mode not in ("600", "640", "000")
        else:
            bad = others_write
        items.append((path, mode, bad))
    bad = [f"{p}({m})" for p, m, b in items if b]
    if bad:
        return _item("敏感文件权限", "risk", f"以下敏感文件权限过宽: {', '.join(bad)}",
                     "建议: chmod 600 /etc/shadow 等，避免全局可读写")
    return _item("敏感文件权限", "ok",
                 f"{len(items)} 个系统敏感文件权限均符合规范（passwd 644、shadow 600/640 等）")


# ------------------------------------------------------------ SSH 加固 ----

def check_ssh():
    if not IS_LINUX or not os.path.exists("/etc/ssh/sshd_config"):
        return None
    issues = []
    try:
        with open("/etc/ssh/sshd_config", "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if line.startswith("#") or not line:
                    continue
                low = line.lower()
                if low.startswith("permitrootlogin yes"):
                    issues.append("允许 root 直接登录 (PermitRootLogin yes)")
                if low.startswith("passwordauthentication yes"):
                    issues.append("允许密码认证 (PasswordAuthentication yes)，易遭爆破")
    except Exception:  # noqa: BLE001
        return None
    if issues:
        return _item("SSH 加固", "warn", "；".join(issues),
                     "建议 PermitRootLogin no 并优先使用密钥认证")
    return _item("SSH 加固", "ok", "sshd 配置未发现 root 登录/密码认证等高风险项")


# ------------------------------------------------------ Windows Defender ---

def check_defender():
    if IS_LINUX:
        return None
    ok, out = _run(
        ["powershell", "-NoProfile", "-Command",
         "(Get-MpComputerStatus | Select-Object AMRunningEnabled,RealTimeProtectionEnabled,"
         "AntivirusSignatureLastUpdated | ConvertTo-Json)"], timeout=15)
    if ok and out.strip():
        import json
        try:
            d = json.loads(out)
            rt = d.get("RealTimeProtectionEnabled", d.get("AMRunningEnabled"))
            if rt:
                return _item("杀毒防护", "ok", "Windows Defender 实时保护已开启")
            return _item("杀毒防护", "risk", "Windows Defender 实时保护未开启",
                         "建议开启实时保护: Set-MpPreference -DisableRealtimeMonitoring $false")
        except (ValueError, TypeError):
            pass
    return _item("杀毒防护", "info", "未获取到 Defender 状态（可能被第三方杀软接管或策略限制）")


# ------------------------------------------------------------ 资源健康 ----

def check_resource_health():
    vm = psutil.virtual_memory()
    disk_risk = [p for p in psutil.disk_partitions(all=False)
                 if p.fstype and "cdrom" not in p.opts
                 and _try_usage_ok(p.mountpoint)]
    full = []
    for p in disk_risk:
        try:
            if psutil.disk_usage(p.mountpoint).percent >= 90:
                full.append(p.mountpoint)
        except (PermissionError, OSError):
            continue
    if vm.percent >= 90 or full:
        detail = []
        if vm.percent >= 90:
            detail.append(f"内存使用率 {vm.percent}%")
        if full:
            detail.append(f"磁盘使用率≥90%: {', '.join(full)}")
        return _item("资源健康", "warn", "；".join(detail),
                     "资源耗尽可能导致服务 OOM/不可写，建议清理或扩容")
    return _item("资源健康", "ok", f"内存使用率 {vm.percent}%，各磁盘分区均低于 90%",
                 "")


def _try_usage_ok(mount):
    try:
        psutil.disk_usage(mount)
        return True
    except (PermissionError, OSError):
        return False


# ---------------------------------------------------------------- 汇总 ----

_WEIGHT = {"risk": 25, "warn": 10, "info": 0}


def run_all_checks():
    checks = [c for c in (
        check_privilege(),
        check_firewall(),
        check_listening_ports(),
        check_outbound(),
        check_sensitive_files(),
        check_ssh(),
        check_defender(),
        check_resource_health(),
    ) if c is not None]
    score = 100
    for c in checks:
        score -= _WEIGHT.get(c["level"], 0)
    score = max(0, min(100, score))
    level = "良好" if score >= 80 else ("中等" if score >= 60 else "较差")
    counts = {"ok": 0, "warn": 0, "risk": 0, "info": 0}
    for c in checks:
        counts[c["level"]] = counts.get(c["level"], 0) + 1
    return {"score": score, "level": level, "counts": counts, "checks": checks}
