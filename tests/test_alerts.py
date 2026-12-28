"""告警规则、队列和外部发送边界的可重复回归测试。"""

from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import app
from alert_store import AlertStore
from collectors import tools_collector as tools
from monitor import Monitor
from notifications import DeepSeek, Mailer
from settings import Rule, load_settings


def sample(disk=20, cpu=12, memory=60, include_disk=True):
    return {
        "cpu": {"percent": cpu},
        "memory": {"percent": memory, "available_gb": 2.1, "swap_percent": 0},
        "disk": {"partitions": [{"mount": "/", "percent": disk, "free_gb": 4.7}] if include_disk else []},
    }


class AlertsTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        config = base / "config.ini"
        config.write_text("[monitor]\nsample_seconds=5\n", encoding="utf-8")
        settings = load_settings(config)
        rules = {key: Rule(rule.high, 10, rule.low, 10) for key, rule in settings.rules.items()}
        self.settings = replace(settings, rules=rules, smtp_host="fixture.example",
                                smtp_from="source@example.test", smtp_to="dest@example.test")
        self.store = AlertStore(base / "alerts.sqlite3")
        self.monitor = Monitor(self.settings, self.store)
        self.monitor.model = Mock()
        self.monitor.model.analyze.return_value = ("ready", "测试排查建议")
        self.monitor.mailer = Mock()
        self.monitor.mailer.send.return_value = ("accepted", "")

    def trigger_disk(self):
        for second in range(0, 11, 5):
            self.monitor.record_sample(sample(disk=93), second, f"2026-12-07T00:00:{second:02}+00:00")

    def test_snapshot_is_refreshed_after_ai_and_single_combined_email(self):
        self.trigger_disk()
        def analyze(context):
            self.assertEqual(context["trigger_snapshot"]["disks"][0]["percent"], 93)
            self.monitor.record_sample(sample(disk=97, cpu=31), 15, "2026-12-07T00:00:15+00:00")
            return "ready", "检查近期增长目录"
        self.monitor.model.analyze.side_effect = analyze
        self.assertTrue(self.monitor.process_next())
        self.assertFalse(self.monitor.process_next())
        self.monitor.mailer.send.assert_called_once()
        subject, body = self.monitor.mailer.send.call_args.args
        self.assertIn("资源告警", subject)
        self.assertIn("93%", body)
        self.assertIn("97%", body)
        self.assertIn("CPU 31%", body)
        self.assertIn("检查近期增长目录", body)
        event = self.store.history()[0]
        self.assertEqual(event["mail_status"], "accepted")
        self.assertEqual(event["mail_snapshot"]["sampled_at"], "2026-12-07T00:00:15+00:00")

    def test_short_spike_missing_sample_and_fallback_email(self):
        for value, second in [(94, 0), (10, 5), (94, 10), (None, 15), (94, 20), (94, 25)]:
            self.monitor.record_sample(sample(disk=value, include_disk=value is not None), second)
        self.assertEqual(self.store.history(), [])
        self.monitor.record_sample(sample(disk=94), 30)
        self.monitor.model.analyze.return_value = ("timeout", "测试超时")
        self.assertTrue(self.monitor.process_next())
        body = self.monitor.mailer.send.call_args.args[1]
        self.assertIn("AI 分析暂不可用", body)
        self.assertIn("94%", body)
        self.assertEqual(self.store.history()[0]["ai_status"], "timeout")

    def test_active_events_survive_restart_and_recovery_has_hysteresis(self):
        self.trigger_disk()
        self.monitor.process_next()
        after_restart = Monitor(self.settings, self.store)
        for second in [15, 20, 25]:
            after_restart.record_sample(sample(disk=89), second)
        self.assertIsNone(self.store.history()[0]["recovered_at"])
        for second in [30, 35, 40]:
            after_restart.record_sample(sample(disk=86), second)
        self.assertIsNotNone(self.store.history()[0]["recovered_at"])
        self.assertIsNone(self.store.history()[0]["recovery_mail_status"])
        self.assertFalse(after_restart.process_next())

    def test_cpu_memory_and_configurable_recovery_email(self):
        self.monitor.settings = replace(self.settings, recovery_mail=True)
        for second in [0, 5, 10]:
            self.monitor.record_sample(sample(cpu=96, memory=95), second)
        for second in [15, 20, 25]:
            self.monitor.record_sample(sample(), second)
        while self.monitor.process_next():
            pass
        self.assertEqual({event["metric"] for event in self.store.history()}, {"cpu", "memory"})
        self.assertTrue(all(event["recovery_mail_status"] == "accepted" for event in self.store.history()))
        self.assertEqual(self.monitor.model.analyze.call_count, 2)

    def test_in_flight_email_becomes_uncertain_and_is_not_requeued(self):
        self.trigger_disk()
        job = self.store.claim_next()
        self.store.prepared(job, "ready", "test", None, True)
        self.store.resume(True)
        self.assertEqual(self.store.history()[0]["mail_status"], "uncertain")
        self.assertIsNone(self.store.claim_next())

    def test_read_only_api_and_process_validation(self):
        with patch.dict(app.app.extensions, {"monitor": self.monitor}):
            client = app.app.test_client()
            self.assertEqual(client.get("/api/metrics").status_code, 503)
            self.trigger_disk()
            self.assertEqual(client.get("/api/metrics").status_code, 200)
            data = client.get("/api/alerts").json["data"]
            self.assertEqual(len(data["events"]), 1)
            self.assertNotIn("smtp_host", data)
            self.assertEqual(client.get("/api/processes?limit=-1").status_code, 400)
            self.assertEqual(client.get("/api/processes?limit=abc").status_code, 400)
            self.assertEqual(client.get("/api/processes?sort=invalid").status_code, 400)

    def test_smtp_accepted_and_ambiguous_transport_result(self):
        with patch("notifications.smtplib.SMTP_SSL") as connection:
            client = connection.return_value
            client.send_message.return_value = {}
            self.assertEqual(Mailer(self.settings).send("主题", "正文")[0], "accepted")
            message = client.send_message.call_args.args[0]
            self.assertEqual(str(message["To"]), "dest@example.test")
            self.assertEqual(message.get_content().strip(), "正文")
            client.send_message.side_effect = TimeoutError
            self.assertEqual(Mailer(self.settings).send("主题", "正文")[0], "uncertain")


class LocalModelTest(unittest.TestCase):
    def test_openai_compatible_request_and_visible_answer(self):
        received = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.path, self.headers.get("Authorization"), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                result = {"choices": [{"finish_reason": "stop", "message": {
                    "content": "<think>中间推理</think>检查文件增长",
                }}]}
                data = json.dumps(result).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                settings = replace(load_settings(), ai_url=f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                                   ai_model="fixture", ai_key="fixture-token", ai_wait=2)
                self.assertEqual(DeepSeek(settings).analyze({"cpu_percent": 91}), ("ready", "检查文件增长"))
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(received[0][:2], ("/v1/chat/completions", "Bearer fixture-token"))
        self.assertIn('"cpu_percent": 91', received[0][2]["messages"][0]["content"])


class IoStatTest(unittest.TestCase):
    def test_parse_latest_report_using_column_headers(self):
        out = ("avg-cpu:  %idle\n   100\n\n"
               "Device  r/s rkB/s rrqm/s w/s wkB/s %util\nsda  1  2  3  4  5  6\n\n"
               "avg-cpu:  %idle\n   100\n\n"
               "Device  r/s rkB/s rrqm/s w/s wkB/s %util\nsda  11  120  0  7  200  9\n\n")
        with patch.object(tools, "_run", return_value=(True, out, "")):
            self.assertEqual(tools.sample_iostat()["devices"], [{
                "device": "sda", "r_s": 11.0, "w_s": 7.0, "rkB_s": 120.0, "wkB_s": 200.0, "util": 9.0,
            }])
