"""在隔离数据库和真实独立浏览器上验证功能用例执行。"""
import copy
import importlib.util
import json
import time
import unittest
from urllib.request import urlopen

import test_review_workflow as helpers
from server import Platform, ValidationError
from ui_execution import demo_steps


@unittest.skipUnless(importlib.util.find_spec("playwright"), "请使用已安装 requirements.txt 的虚拟环境")
class UIExecutionTests(unittest.TestCase):
    setUpClass = classmethod(helpers.ReviewWorkflowTests.setUpClass.__func__)
    tearDownClass = classmethod(helpers.ReviewWorkflowTests.tearDownClass.__func__)
    request = helpers.ReviewWorkflowTests.request
    draft = helpers.ReviewWorkflowTests.draft
    review = helpers.ReviewWorkflowTests.review
    edit = helpers.ReviewWorkflowTests.edit

    def configured(self, approved=True, steps=None, timeout=1000):
        _, cases = self.draft()
        case = cases[0]
        if approved:
            case = self.review([case])["cases"][0]
        script = self.request("/api/functional_cases/" + case["id"] + "/automation", {
            "case_revision": case["revision"], "base_url": self.origin + "/functional-demo", "steps": steps or demo_steps(),
            "timeout_ms": timeout}, "PUT")
        return case, script

    def start(self, case, script, expected=201):
        # 直接验证内部执行器的校验、浏览器操作及取消；公开入口只允许从计划发起。
        data = {"case_revision": case["revision"], "script_version": script["version"]}
        if expected == 400:
            with self.assertRaises(ValidationError):
                self.server.platform.create_functional_run(case["id"], data)
            return None
        self.assertEqual(expected, 201)
        return self.server.platform.create_functional_run(case["id"], data)

    def finish(self, run):
        deadline = time.monotonic() + 50
        while run["status"] in {"queued", "running"} and time.monotonic() < deadline:
            time.sleep(0.1)
            run = self.request("/api/functional_runs/" + run["id"])
        self.assertNotIn(run["status"], {"queued", "running"}, run)
        return run

    def test_01_config_requires_assertion_valid_url_and_current_revisions(self):
        _, cases = self.draft()
        case = cases[0]
        data = {"case_revision": 1, "base_url": self.origin + "/functional-demo", "steps": demo_steps()}
        path = "/api/functional_cases/" + case["id"] + "/automation"
        for override in ({"steps": [{"name": "只点击", "action": "click", "selector": "#login-button"}]},
                         {"base_url": "file:///C:/Windows"}, {"case_revision": 99}, {"steps": [{"action": []}]}):
            self.request(path, {**data, **override}, "PUT", expected=400)
        script = self.request(path, data, "PUT")
        self.request(path, data, "PUT", expected=400)
        self.assertEqual(script["version"], 1)

    def test_02_pending_and_stale_scripts_cannot_execute(self):
        case, script = self.configured(approved=False)
        self.start(case, script, expected=400)
        approved = self.review([case])["cases"][0]
        edited = self.request("/api/functional_cases/" + case["id"], self.edit(approved), "PUT")
        self.start(edited, script, expected=400)
        edited = self.review([edited])["cases"][0]
        self.start(edited, script, expected=400)

    def test_03_real_browser_pass_screenshot_redaction_and_snapshot(self):
        case, script = self.configured()
        run = self.finish(self.start(case, script))
        self.assertEqual(run["status"], "passed", run)
        self.assertEqual(len(run["steps"]), 11)
        self.assertTrue(all(s["status"] == "passed" for s in run["steps"]))
        self.assertNotIn("demo123", json.dumps(run))
        self.assertEqual(run["steps"][-1]["actual"], "1")
        with urlopen(self.origin + "/api/functional_runs/" + run["id"] + "/screenshot") as response:
            self.assertEqual(response.headers["Content-Type"], "image/png")
            self.assertEqual(response.read(8), b"\x89PNG\r\n\x1a\n")
        current = self.request("/api/functional_cases/" + case["id"])
        self.assertEqual(current["review_status"], "approved")
        self.assertEqual(current["actual_result"], "")
        self.request("/api/functional_cases/" + case["id"], self.edit(case, name="修订后的功能用例"), "PUT")
        self.assertEqual(run, self.request("/api/functional_runs/" + run["id"]))

    def test_04_real_assertion_failure_records_actual_and_skips_following_steps(self):
        steps = demo_steps()
        steps[6]["value"] = "3"
        case, script = self.configured(steps=steps)
        run = self.finish(self.start(case, script))
        self.assertEqual(run["status"], "failed", run)
        self.assertEqual(run["steps"][7]["status"], "failed")
        self.assertEqual(run["steps"][7]["expected"], "元素数量：3")
        self.assertEqual(run["steps"][7]["actual"], "元素数量：2")
        self.assertTrue(all(s["status"] == "skipped" for s in run["steps"][8:]))

    def test_05_duplicate_start_rejected_and_stop_finishes(self):
        case, script = self.configured(steps=[{"name": "等待不存在的元素", "action": "assert_visible", "selector": "#does-not-exist"}], timeout=5000)
        run = self.start(case, script)
        self.start(case, script, expected=400)
        requested = self.request("/api/functional_runs/" + run["id"] + "/cancel", {})
        self.assertTrue(requested["requested"])
        self.assertEqual(self.finish(run)["status"], "cancelled")

    def test_06_reports_cannot_be_forged_and_restart_recovers_incomplete_jobs(self):
        self.request("/api/functional_runs", {"name": "伪造通过", "status": "passed"}, expected=400)
        self.request("/api/ui_scripts", {"name": "伪造脚本"}, expected=400)
        run = {"id": "restart-example", "case_id": "example", "status": "queued"}
        self.server.platform.save("functional_runs", copy.deepcopy(run))
        reopened = Platform(self.db_path, self.origin)
        try:
            recovered = reopened.get("functional_runs", run["id"])
            self.assertEqual(recovered["status"], "error")
            self.assertIn("重启", recovered["error"])
        finally:
            reopened.shutdown_execution()

    def test_07_import_without_requirement_still_requires_review_then_executes(self):
        case = self.request('/api/functional_cases/import', {'system_id': 'sys-location', 'filename': '无需求导入.csv',
            'rows': [{'row': 2, 'fields': {'用例标题': '无关联需求的网页检查', '操作步骤': '登录后查询设备', '预期结果': '显示匹配设备'}}]}, expected=201)['cases'][0]
        script = self.request('/api/functional_cases/' + case['id'] + '/automation', {'case_revision': 1,
            'base_url': self.origin + '/functional-demo', 'steps': demo_steps(), 'timeout_ms': 1000}, 'PUT')
        self.start(case, script, expected=400)
        case = self.review([case])['cases'][0]
        self.assertEqual(self.finish(self.start(case, script))['status'], 'passed')
