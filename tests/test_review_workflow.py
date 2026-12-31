"""验证功能用例闭环、数据保留及精简后的服务边界。"""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from server import Platform, build_server


class ReviewWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.temp.name) / "review.db"
        cls.server = build_server(port=0, db_path=cls.db_path, seed_demo=True)
        cls.origin = cls.server.platform.origin
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def request(self, path, body=None, method=None, expected=200):
        raw = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        req = Request(self.origin + path, data=raw, method=method or ("POST" if body is not None else "GET"),
                      headers={"Content-Type": "application/json"})
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            result = json.loads(response.read())
            self.assertEqual(response.status, expected, result)
            return result

    def draft(self):
        requirement = self.request("/api/requirements", {"name": self.id(), "system_id": "sys-location", "module": "设备管理",
            "content": "按设备名称查询，列表只显示匹配的设备。\n关键词无匹配设备时，列表显示空结果。"}, expected=201)
        generated = self.request(f"/api/requirements/{requirement['id']}/generate", {"version": 1}, expected=201)
        return requirement, generated["cases"]

    def review(self, cases, decision="approved", comment="", expected=200):
        return self.request("/api/reviews", {"items": [{"id": c["id"], "revision": c["revision"]} for c in cases],
            "decision": decision, "reviewer": "测试审核人", "comment": comment}, expected=expected)

    def edit(self, case, **extra):
        return {k: case[k] for k in ("name", "module", "preconditions", "test_data", "source_excerpt", "priority", "steps")} | extra

    def test_generation_preserves_source_and_defaults_to_pending(self):
        req, cases = self.draft()
        self.assertEqual(len(cases), 2)
        self.assertEqual(len({c["code"] for c in cases}), 2)
        self.assertIn("无匹配", cases[1]["source_excerpt"])
        self.assertIn("空结果", cases[1]["steps"][0]["expected"])
        for case in cases:
            self.assertEqual(case["review_status"], "pending")
            self.assertEqual(case["requirement_id"], req["id"])
            self.assertEqual(case["actual_result"], "")
            self.assertEqual(case["conclusion"], "")
            self.assertEqual(case["review_history"], [])
        more = self.request(f"/api/requirements/{req['id']}/generate", {"version": 1}, expected=201)["cases"]
        self.assertNotEqual(cases[0]["generation_batch_id"], more[0]["generation_batch_id"])
        self.assertFalse({c["code"] for c in cases} & {c["code"] for c in more})

    def test_reject_requires_reason_and_edit_resubmits(self):
        _, cases = self.draft()
        self.review(cases[:1], "rejected", expected=400)
        rejected = self.review(cases[:1], "rejected", "补充操作细节")["cases"][0]
        self.assertEqual(rejected["review_history"][0]["comment"], "补充操作细节")
        edited = self.request("/api/functional_cases/" + rejected["id"], self.edit(rejected, name="补全后的用例"), "PUT")
        self.assertEqual(edited["revision"], 2)
        self.assertEqual(edited["review_status"], "pending")
        self.assertEqual(len(edited["review_history"]), 1)
        self.assertEqual(self.review([edited])["cases"][0]["review_status"], "approved")

    def test_review_batch_prechecks_all_and_detects_stale_revision(self):
        _, cases = self.draft()
        self.request("/api/functional_cases/" + cases[1]["id"], self.edit(cases[1]), "PUT")
        self.review(cases, expected=400)
        first = self.request("/api/functional_cases/" + cases[0]["id"])
        self.assertEqual(first["review_status"], "pending")
        self.assertEqual(first["review_history"], [])

    def test_approved_edit_revokes_approval_and_protected_fields_are_rejected(self):
        _, cases = self.draft()
        approved = self.review(cases[:1])["cases"][0]
        for field, value in {"review_status": "approved", "review_history": [], "requirement_version": 88,
                             "source_stale": False, "revision": 1, "actual_result": "通过"}.items():
            self.request("/api/functional_cases/" + approved["id"], self.edit(approved, **{field: value}), "PUT", expected=400)
        edited = self.request("/api/functional_cases/" + approved["id"], self.edit(approved), "PUT")
        self.assertEqual(edited["review_status"], "pending")
        self.assertEqual(edited["revision"], 2)
        self.assertEqual(len(edited["review_history"]), 1)

    def test_requirement_version_invalidates_all_and_old_source_cannot_be_approved(self):
        req, cases = self.draft()
        self.review(cases[:1])
        self.review(cases[1:], "rejected", "待调整")
        payload = {k: req[k] for k in ("name", "system_id", "module", "content")}
        payload["content"] += "\n最多允许输入20个字符，超过20个字符不能提交。"
        changed = self.request("/api/requirements/" + req["id"], payload, "PUT")
        self.assertEqual(changed["version"], 2)
        current = [self.request("/api/functional_cases/" + c["id"]) for c in cases]
        for case in current:
            self.assertTrue(case["source_stale"])
            self.assertEqual(case["review_status"], "pending")
            self.assertEqual(len(case["review_history"]), 1)
        self.review(current, expected=400)
        self.request("/api/functional_cases/" + current[0]["id"], self.edit(current[0]), "PUT", expected=400)
        adapted = self.request("/api/functional_cases/" + current[0]["id"], self.edit(current[0], confirm_source=True), "PUT")
        self.assertEqual(adapted["requirement_version"], 2)
        self.assertFalse(adapted["source_stale"])
        self.assertEqual(self.review([adapted])["cases"][0]["review_status"], "approved")
        self.request(f"/api/requirements/{req['id']}/generate", {"version": 1}, expected=400)

    def test_removed_modules_are_unavailable(self):
        self.assertEqual(set(self.request("/api/bootstrap")), {"systems", "requirements", "functional_cases", "ui_scripts", "functional_runs", "projects", "releases", "test_plans", "test_rounds"})
        for path in ("/api/cases", "/api/endpoints", "/api/case_links", "/api/environments", "/api/runs", "/api/ui-runs", "/api/plans", "/api/workflows", "/api/features", "/mock/health", "/demo"):
            self.request(path, expected=404)
            self.request(path, {}, expected=404)
        _, cases = self.draft()
        self.request("/api/functional_cases/" + cases[0]["id"] + "/links", {"interface_case_ids": []}, "PUT", expected=404)

    def test_persistence_reopen_keeps_review_and_legacy_data_is_not_exposed(self):
        _, cases = self.draft()
        approved = self.review(cases[:1])["cases"][0]
        legacy = {"id": "legacy-record", "name": "历史数据保留样例"}
        self.server.platform.save("cases", legacy)
        count = len(self.request("/api/requirements"))
        reopened = Platform(self.db_path, self.origin)
        self.assertEqual(len(reopened.list("requirements")), count)
        self.assertEqual(reopened.get("functional_cases", approved["id"]), approved)
        self.assertEqual(reopened.get("cases", legacy["id"]), legacy)
        self.assertNotIn("cases", self.request("/api/bootstrap"))
        self.request("/api/cases/legacy-record", expected=404)
        reopened.shutdown_execution()

    def test_system_management_and_requirement_scope(self):
        system = self.request("/api/systems", {"name": "新系统", "code": "NEW"}, expected=201)
        updated = self.request("/api/systems/" + system["id"], {"name": "新系统新版", "description": "功能需求归属"}, "PUT")
        self.assertEqual(updated["name"], "新系统新版")
        req = self.request("/api/requirements", {"name": "新系统需求", "system_id": system["id"], "module": "列表", "content": "打开列表，显示已保存的数据。"}, expected=201)
        result = self.request("/api/requirements/" + req["id"] + "/generate", {"version": 1}, expected=201)
        self.assertEqual(result["cases"][0]["system_id"], system["id"])
        self.request("/api/systems", {"name": ""}, expected=400)

    def test_input_errors_are_client_errors(self):
        for payload in ({}, {"name": "x", "system_id": "sys-location", "module": "x", "content": 1}):
            self.request("/api/requirements", payload, expected=400)
        self.request("/api/reviews", {"items": [{"id": []}], "decision": "approved"}, expected=400)
        req, _ = self.draft()
        self.request(f"/api/requirements/{req['id']}/generate", {}, expected=400)


if __name__ == "__main__":
    unittest.main()
