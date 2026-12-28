import pathlib
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "backend"))
from app import app

class ApiTest(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_index(self):
        with self.client.get("/") as response:
            self.assertEqual(response.status_code, 200)

    def test_system(self):
        with patch("app.pc.get_system_info", return_value={"hostname": "demo-host"}):
            self.assertEqual(self.client.get("/api/system").json["data"]["hostname"], "demo-host")

    def test_metrics(self):
        monitor = Mock()
        monitor.latest = {"metrics": {"cpu": {"percent": 12.5}}, "sampled_at": "2026-01-01T00:00:00+00:00"}
        monitor.sample_error = False
        with patch.dict(app.extensions, {"monitor": monitor}):
            self.assertEqual(self.client.get("/api/metrics").json["data"]["cpu"]["percent"], 12.5)
        with patch.dict(app.extensions, {"monitor": None}):
            self.assertEqual(self.client.get("/api/metrics").status_code, 503)

    def test_process_params(self):
        with patch("app.pc.get_processes", return_value={"total": 0, "list": []}) as collect:
            self.assertEqual(self.client.get("/api/processes?sort=mem&limit=50").status_code, 200)
            collect.assert_called_with("mem", 50)
            self.assertEqual(self.client.get("/api/processes").status_code, 200)
            collect.assert_called_with("cpu", 15)
            for query in ("limit=999", "limit=bad", "sort=bogus"):
                self.assertEqual(self.client.get("/api/processes?" + query).status_code, 400)

    def test_security(self):
        with patch("app.sc.run_all_checks", return_value={"score": 75, "checks": []}):
            self.assertEqual(self.client.get("/api/security").json["data"]["score"], 75)

    def test_compare(self):
        with patch("app.tc.compare", return_value={"platform": "Linux"}):
            self.assertEqual(self.client.get("/api/compare").json["data"]["platform"], "Linux")

    def test_not_found(self):
        self.assertEqual(self.client.get("/no-such-resource").status_code, 404)

if __name__ == "__main__":
    unittest.main()
