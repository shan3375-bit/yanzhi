"""隔离数据库上的 HTTP 集成测试；不改动 Demo 的演示数据。"""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import Platform, build_server


class PlatformIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.temp.name) / "test.db"
        cls.server = build_server(port=0, db_path=cls.db_path)
        cls.origin = cls.server.platform.origin
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server.platform.executor.shutdown(wait=True)
        cls.thread.join()
        cls.temp.cleanup()

    def request(self, path, body=None, method=None, headers=None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = Request(self.origin + path, data=data, method=method or ("POST" if body is not None else "GET"), headers=headers or {"Content-Type": "application/json"})
        try:
            response = urlopen(request, timeout=12)
        except HTTPError as exc:
            response = exc
        with response:
            raw = response.read()
            return response.status, json.loads(raw)

    def run_cases(self, ids=None, **extra):
        body = {"environment_id": "env-demo", **extra}
        if ids is not None:
            body["case_ids"] = ids
        status, run = self.request("/api/runs", body)
        self.assertEqual(status, 201, run)
        deadline = time.monotonic() + 12
        while run["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.02)
            _, run = self.request("/api/runs/" + run["id"])
        self.assertNotEqual(run["status"], "running", run)
        return run

    def test_01_bootstrap_two_systems_and_no_fake_history(self):
        status, data = self.request("/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["systems"]), 2)
        self.assertEqual(data["runs"], [])
        self.assertEqual(len(data["workflows"]), 1)

    def test_02_real_http_variable_extraction_and_assertions(self):
        run = self.run_cases(["case-login-query"])
        self.assertEqual(run["status"], "passed", run)
        steps = run["results"][0]["steps"]
        self.assertEqual(steps[0]["extracted"], {"token": "已提取"})
        self.assertEqual(steps[1]["request"]["headers"]["Authorization"], "••••••")
        self.assertEqual(steps[1]["response"]["body"]["data"]["total"], 2)
        self.assertIn("%E5", steps[1]["request"]["url"])

    def test_03_negative_case_expected_401_is_passed(self):
        run = self.run_cases(["case-invalid-login"])
        self.assertEqual(run["status"], "passed")
        self.assertEqual(run["results"][0]["steps"][0]["response"]["status"], 401)

    def test_04_failure_records_expected_and_actual(self):
        run = self.run_cases(["case-intentional-failure"])
        self.assertEqual(run["status"], "failed")
        assertion = run["results"][0]["steps"][0]["assertions"][1]
        self.assertEqual((assertion["expected"], assertion["actual"], assertion["status"]), ("offline", "online", "failed"))

    def test_05_plan_aggregates_real_results(self):
        run = self.run_cases(plan_id="plan-regression")
        self.assertEqual((run["total"], run["passed"], run["failed"]), (3, 2, 1))
        _, plan = self.request("/api/plans/plan-regression")
        self.assertEqual(plan["last_run_id"], run["id"])

    def test_06_snapshot_survives_case_edit_and_database_reopen(self):
        run = self.run_cases(["case-login-query"])
        _, case = self.request("/api/cases/case-login-query")
        original_name = case["name"]
        status, _ = self.request("/api/cases/case-login-query", {"name": "修改后的标题"}, "PUT")
        self.assertEqual(status, 200)
        self.addCleanup(lambda: self.request("/api/cases/case-login-query", {"name": original_name}, "PUT"))
        second = Platform(self.db_path, self.origin)
        self.addCleanup(lambda: second.executor.shutdown(wait=True))
        historical = second.get("runs", run["id"])
        self.assertEqual(historical["case_snapshots"][0]["name"], original_name)
        self.assertEqual(historical["results"][0]["name"], original_name)

    def test_07_reject_cross_system_and_malformed_assertion(self):
        status, _ = self.request("/api/runs", {"case_ids": ["case-alarms"], "environment_id": "env-demo"})
        self.assertEqual(status, 400)
        status, _ = self.request("/api/cases", {"name": "非法断言", "system_id": "sys-location", "type": "api", "steps": [{"path": "/mock/health", "assertions": [{"type": "unknown"}]}]})
        self.assertEqual(status, 400)

    def test_08_missing_variable_is_error_and_following_step_skipped(self):
        status, case = self.request("/api/cases", {"name": "未定义变量", "system_id": "sys-location", "type": "api", "steps": [
            {"name": "变量错误", "path": "/mock/${missing}", "assertions": []},
            {"name": "后续请求", "path": "/mock/health", "assertions": []}]})
        self.assertEqual(status, 201)
        run = self.run_cases([case["id"]])
        self.assertEqual(run["status"], "error")
        self.assertEqual([step["status"] for step in run["results"][0]["steps"]], ["error", "skipped"])

    def test_09_business_workflow_writes_watchlist_idempotently(self):
        for _ in range(2):
            run = self.run_cases(workflow_id="workflow-watch")
            self.assertEqual((run["kind"], run["status"]), ("business", "passed"), run)
        status, data = self.request("/mock/watchlist", headers={"Authorization": "Bearer demo-token"})
        self.assertEqual(status, 200)
        self.assertEqual(data["data"]["total"], 1)
        self.assertEqual(data["data"]["items"][0]["id"], "device-001")

    def test_10_ui_run_requires_complete_success_evidence_and_no_duplicates(self):
        status, run = self.request("/api/ui-runs", {"case_id": "case-ui", "environment_id": "env-demo"})
        self.assertEqual(status, 201)
        status, _ = self.request(f"/api/ui-runs/{run['id']}/complete", {"status": "passed", "steps": [{"name": "单个步骤", "status": "passed"}]})
        self.assertEqual(status, 400)
        result = {"status": "failed", "steps": [{"name": "无法找到页面元素", "status": "failed"}], "duration_ms": 20}
        status, stored = self.request(f"/api/ui-runs/{run['id']}/complete", result)
        self.assertEqual(status, 200)
        self.assertEqual(stored["status"], "failed")
        status, _ = self.request(f"/api/ui-runs/{run['id']}/complete", result)
        self.assertEqual(status, 400)

    def test_11_connection_error_finishes_with_diagnostic(self):
        status, env = self.request("/api/environments", {"name": "不可达地址", "system_id": "sys-location", "base_url": "http://127.0.0.1:1", "variables": {}})
        self.assertEqual(status, 201)
        run = self.run_cases(["case-intentional-failure"], environment_id=env["id"])
        self.assertEqual(run["status"], "error")
        self.assertTrue(run["results"][0]["steps"][0]["error"])

    def test_12_new_assets_persist_and_unknown_route_is_404(self):
        status, system = self.request("/api/systems", {"name": "新接入系统", "code": "NEW", "owner": "boss"})
        self.assertEqual(status, 201)
        status, saved = self.request("/api/systems/" + system["id"])
        self.assertEqual(saved["owner"], "boss")
        self.assertEqual(self.request("/api/unknown")[0], 404)

    def test_13_abandoned_ui_task_expires_and_releases_execution_slot(self):
        _, run = self.request("/api/ui-runs", {"case_id": "case-ui", "environment_id": "env-demo"})
        run["expires_at"] = time.time() - 1
        self.server.platform.save("runs", run)
        _, stored = self.request("/api/runs/" + run["id"])
        self.assertEqual((stored["status"], stored["failed"]), ("error", 1))
        self.assertIn("2分钟", stored["error"])
        self.assertEqual(self.run_cases(["case-invalid-login"])["status"], "passed")

    def test_14_builtin_environments_follow_new_server_port(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ports.db"
            first = Platform(path, "http://127.0.0.1:8765")
            first.executor.shutdown(wait=True)
            second = Platform(path, "http://127.0.0.1:8766")
            self.assertEqual(second.get("environments", "env-demo")["base_url"], "http://127.0.0.1:8766")
            self.assertEqual(second.get("environments", "env-ops")["base_url"], "http://127.0.0.1:8766")
            second.executor.shutdown(wait=True)

    def test_15_duplicate_case_ids_rejected_when_saving_plan(self):
        status, data = self.request("/api/plans", {"name": "重复用例计划", "environment_id": "env-demo", "case_ids": ["case-invalid-login", "case-invalid-login"]})
        self.assertEqual(status, 400)
        self.assertIn("重复", data["error"])


if __name__ == "__main__":
    unittest.main()
