import pathlib
import sys
import unittest
from unittest.mock import patch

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
        with patch("app.pc.get_all_metrics", return_value={"cpu": {"percent": 12.5}}):
            self.assertEqual(self.client.get("/api/metrics").json["data"]["cpu"]["percent"], 12.5)

    def test_process_params(self):
        with patch("app.pc.get_processes", return_value={"total": 0, "list": []}) as collect:
            self.assertEqual(self.client.get("/api/processes?sort=mem&limit=999").status_code, 200)
            collect.assert_called_with("mem", 50)
            self.assertEqual(self.client.get("/api/processes?limit=bad").status_code, 200)
            collect.assert_called_with("cpu", 15)
        self.assertEqual(self.client.get("/api/processes?sort=bogus").status_code, 400)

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
