"""固定后台采样、告警状态机和邮件编排。"""

from collections import deque
from datetime import datetime, timezone
import json
import logging
import socket
import threading
import time

from collectors import psutil_collector as collector
from notifications import DeepSeek, Mailer


LABELS = {"cpu": "CPU 使用率", "memory": "内存使用率", "disk": "磁盘空间"}
LOGGER = logging.getLogger(__name__)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def observations(metrics):
    observed = {
        ("cpu", "整机"): metrics["cpu"]["percent"],
        ("memory", "整机"): metrics["memory"]["percent"],
    }
    observed.update({("disk", part["mount"]): part["percent"] for part in metrics["disk"]["partitions"]})
    return observed


def compact(snapshot, mount=None):
    if snapshot is None:
        return None
    data = snapshot["metrics"]
    partitions = sorted(data["disk"]["partitions"], key=lambda part: part["percent"], reverse=True)
    selected = partitions[:8]
    selected.extend(part for part in partitions[8:] if part["mount"] == mount)
    return {
        "sampled_at": snapshot["sampled_at"],
        "cpu_percent": data["cpu"]["percent"],
        "memory_percent": data["memory"]["percent"],
        "memory_available_gib": data["memory"]["available_gb"],
        "swap_percent": data["memory"]["swap_percent"],
        "partition_count": len(partitions),
        "disks": [
            {"mount": disk["mount"], "percent": disk["percent"], "free_gib": disk["free_gb"]}
            for disk in selected
        ],
    }


def describe_snapshot(snapshot):
    if snapshot is None:
        return "暂无有效采样。"
    lines = [
        f"采样时间 {snapshot['sampled_at']}（UTC）",
        f"CPU {snapshot['cpu_percent']:g}%，内存 {snapshot['memory_percent']:g}%"
        f"（可用 {snapshot['memory_available_gib']:g} GiB），Swap {snapshot['swap_percent']:g}%",
    ]
    lines.extend(
        f"磁盘 {disk['mount']} 使用率 {disk['percent']:g}%，剩余 {disk['free_gib']:g} GiB"
        for disk in snapshot["disks"]
    )
    if snapshot["partition_count"] > len(snapshot["disks"]):
        lines.append(f"共采集 {snapshot['partition_count']} 个分区，以上为主要分区。")
    return "\n".join(lines)


class Monitor:
    def __init__(self, settings, store):
        self.settings = settings
        self.store = store
        self.mailer = Mailer(settings)
        self.model = DeepSeek(settings)
        self.hostname = socket.gethostname()
        self._stop = threading.Event()
        self._new_mail = threading.Event()
        self._workers = []
        self.latest = None
        self.sample_error = False
        self._last_sample = None
        self._started = {}
        self._history = deque()

    def start(self):
        self.store.resume(self.settings.mail_ready)
        for target, name in ((self._sample_loop, "monitor-sampler"), (self._notify_loop, "alert-delivery")):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._workers.append(thread)

    def stop(self):
        self._stop.set()
        self._new_mail.set()
        for thread in self._workers:
            thread.join(timeout=1)

    def _sample_loop(self):
        try:
            collector.get_cpu()
        except Exception:
            LOGGER.exception("CPU 差分基线预热失败")
        if self._stop.wait(0.6):
            return

        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.record_sample(collector.get_all_metrics(), time.monotonic())
                self.sample_error = False
            except Exception:
                self.sample_error = True
                self._started.clear()
                LOGGER.exception("资源采样或告警判定失败")
            self._stop.wait(max(0, self.settings.sample_seconds - (time.monotonic() - started)))

    def record_sample(self, metrics, now, sampled_at=None):
        snapshot = {"sampled_at": sampled_at or utc_now(), "metrics": metrics}
        self.latest = snapshot
        values = observations(metrics)
        if self._last_sample is not None and now - self._last_sample > 2 * self.settings.sample_seconds:
            self._started.clear()
        self._last_sample = now
        self._history.append((now, snapshot["sampled_at"], values))
        while now - self._history[0][0] > 300:
            self._history.popleft()

        active = self.store.active_keys()
        started = {}
        for key, value in values.items():
            rule = self.settings.rules[key[0]]
            is_active = key in active
            matches = value <= rule.low if is_active else value >= rule.high
            if not matches:
                continue
            since = self._started.get((key, is_active), now)
            if now - since < (rule.low_for if is_active else rule.high_for):
                started[(key, is_active)] = since
                continue
            if is_active:
                self.store.recover(key, snapshot["sampled_at"], value, self.settings.recovery_mail)
            else:
                mount = key[1] if key[0] == "disk" else None
                self.store.trigger(key, snapshot["sampled_at"], value, rule, compact(snapshot, mount), self._summarize(key))
            self._new_mail.set()
        self._started = started

    def _summarize(self, key):
        samples = [(second, timestamp, values[key]) for second, timestamp, values in self._history if key in values]
        values = [sample[2] for sample in samples]
        return {
            "sample_count": len(values), "from": samples[0][1], "to": samples[-1][1],
            "first_percent": values[0], "last_percent": values[-1],
            "min_percent": min(values), "max_percent": max(values),
            "mean_percent": round(sum(values) / len(values), 1),
        }

    def _notify_loop(self):
        while not self._stop.is_set():
            self._new_mail.clear()
            try:
                if self.process_next():
                    continue
            except Exception:
                LOGGER.exception("处理邮件队列失败")
            self._new_mail.wait(1)

    def process_next(self):
        job = self.store.claim_next()
        if job is None:
            return False
        try:
            self._deliver(job)
        except Exception:
            self.store.record_processing_error(job["mail_id"])
            raise
        return True

    def _deliver(self, job):
        mount = job["resource"] if job["metric"] == "disk" else None
        label = LABELS[job["metric"]]
        trigger = json.loads(job["trigger_snapshot"])
        if job["kind"] == "trigger":
            ai_state, analysis = self.model.analyze({
                "alert": label, "resource": job["resource"], "threshold_percent": job["threshold"],
                "duration_seconds": job["duration_seconds"], "trigger_snapshot": trigger,
                "recent_summary": json.loads(job["history"]),
            })
            subject = f"【资源告警 #{job['event_id']}】{label} · {job['resource']}"
            event_summary = (
                f"{label} · {job['resource']} 达到 {job['trigger_value']:g}%，"
                f"触发阈值 {job['threshold']:g}%，持续条件 {job['duration_seconds']} 秒。"
            )
        else:
            ai_state, analysis = "not_needed", ""
            subject = f"【资源恢复 #{job['event_id']}】{label} · {job['resource']}"
            event_summary = f"该事件于 {job['recovered_at']} 恢复，恢复时测得 {job['recovered_value']:g}%。"

        snapshot = compact(self.latest, mount)
        sections = [
            f"监控主机 {self.hostname}\n" + event_summary, "触发时系统状态\n" + describe_snapshot(trigger),
            "发信前最近一次有效采样\n" + describe_snapshot(snapshot),
        ]
        if job["kind"] == "trigger":
            note = analysis if ai_state in {"ready", "partial"} else f"AI 分析暂不可用（{analysis}）"
            sections.append("AI 分析与排查建议\n" + note)
        self.store.prepared(job, ai_state, analysis, snapshot, self.settings.mail_ready)
        if self.settings.mail_ready:
            state, reason = self.mailer.send(subject, "\n\n".join(sections))
            self.store.finish(job["mail_id"], state, reason)
