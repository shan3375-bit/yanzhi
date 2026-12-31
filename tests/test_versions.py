"""隔离数据库验证版本归属、人工结果、历史冻结及真实浏览器批次。"""
import time
import unittest

import test_review_workflow as helpers
from ui_execution import demo_steps


class VersionTests(unittest.TestCase):
    setUpClass = classmethod(helpers.ReviewWorkflowTests.setUpClass.__func__)
    tearDownClass = classmethod(helpers.ReviewWorkflowTests.tearDownClass.__func__)
    request = helpers.ReviewWorkflowTests.request
    draft = helpers.ReviewWorkflowTests.draft
    review = helpers.ReviewWorkflowTests.review
    edit = helpers.ReviewWorkflowTests.edit

    def fixture(self, approve=True):
        req, cases = self.draft()
        if approve:
            cases = self.review(cases)["cases"]
        project = self.request('/api/projects', {"name": self.id(), "system_ids": ["sys-location"]}, expected=201)
        release = self.request('/api/releases', {"name": "V1.1.0", "project_id": project["id"],
            "requirement_ids": [req["id"]], "target_urls": {"sys-location": self.origin + '/functional-demo'}}, expected=201)
        return project, release, req, cases

    def plan(self, release, cases, expected=201):
        return self.request('/api/test_plans', {"name": "新需求与回归验证", "release_id": release["id"],
            "items": [{"case_id": c["id"], "case_revision": c["revision"], "test_type": 'new' if i == 0 else 'regression'} for i, c in enumerate(cases)]}, expected=expected)

    def round(self, plan, mode='manual', scope='all', expected=201):
        return self.request('/api/test_plans/' + plan["id"] + '/rounds', {"mode": mode, "scope": scope, "executor": "boss"}, expected=expected)

    def result(self, run, index, status='passed', note='', revision=0, expected=200):
        return self.request(f'/api/test_rounds/{run["id"]}/results/{run["items"][index]["case_id"]}',
            {"status": status, "note": note, "executor": "boss", "revision": revision}, 'PUT', expected=expected)

    def finish(self, run):
        until = time.monotonic() + 60
        while run['status'] == 'running' and time.monotonic() < until:
            time.sleep(.1)
            run = self.request('/api/test_rounds/' + run['id'])
        self.assertNotEqual(run['status'], 'running', run)
        return run

    def test_project_release_validation_scope_uniqueness_and_revision(self):
        project, release, req, cases = self.fixture()
        self.request('/api/projects', {"name": "无系统", "system_ids": []}, expected=400)
        self.request('/api/releases', {"name": release['name'], "project_id": project['id']}, expected=400)
        self.request('/api/releases', {"name": "V2", "project_id": project['id'], "target_date": "2027-02-30"}, expected=400)
        self.request('/api/releases', {"name": "V2", "project_id": project['id'], "target_url": "javascript:bad"}, expected=400)
        self.request('/api/projects/' + project['id'], {**project,"revision":0}, 'PUT', expected=400)
        self.request('/api/projects/' + project['id'], {**project,"system_ids":["sys-ops"]}, 'PUT', expected=400)
        other = self.request('/api/requirements', {"name":"运维需求","system_id":"sys-ops","module":"告警","content":"点击查询，显示告警"}, expected=201)
        self.request('/api/releases', {"name":"V2","project_id":project['id'],"requirement_ids":[other['id']]}, expected=400)

    def test_pending_cases_and_wrong_project_and_wrong_new_requirement_rejected(self):
        project, release, req, cases = self.fixture(approve=False)
        self.plan(release, cases, expected=400)
        cases = self.review(cases)['cases']
        unrelated = self.request('/api/releases', {"name":"V2","project_id":project['id']}, expected=201)
        self.plan(unrelated, cases, expected=400)
        otherproject = self.request('/api/projects', {"name":"运维项目","system_ids":["sys-ops"]}, expected=201)
        otherrelease = self.request('/api/releases', {"name":"V1","project_id":otherproject['id']}, expected=201)
        self.request('/api/test_plans', {"name":"越界","release_id":otherrelease['id'],"items":[{"case_id":cases[0]['id'],"case_revision":1,"test_type":"regression"}]}, expected=400)
        self.plan(release, cases + cases[:1], expected=400)

    def test_manual_rounds_scope_history_and_results_are_separate(self):
        _, release, _, cases = self.fixture()
        plan = self.plan(release, cases)
        first = self.round(plan)
        self.result(first, 0)
        done = self.result(first, 1, 'failed', '空结果显示异常')
        self.assertEqual(done['status'], 'failed')
        second = self.round(plan, scope='regression')
        self.assertEqual(len(second['items']), 1)
        self.assertEqual(second['items'][0]['status'], 'pending')
        complete = self.result(second, 0)
        self.assertEqual(complete['status'], 'passed')
        self.assertEqual(self.request('/api/test_rounds/' + first['id']), done)
        self.assertEqual(self.request('/api/functional_cases/' + cases[0]['id'])['actual_result'], '')
        self.assertEqual(self.request('/api/functional_cases/' + cases[0]['id'])['review_status'], 'approved')

    def test_manual_failure_requires_note_and_optimistic_conflicts_preserve_result(self):
        _, release, _, cases = self.fixture()
        run = self.round(self.plan(release, cases))
        self.result(run, 0, 'failed', expected=400)
        self.result(run, 0)
        self.result(run, 0, 'failed', '并发旧结果', expected=400)
        saved = self.result(run, 0, 'failed', '复核发现异常', revision=1)
        self.assertEqual(len(saved['items'][0]['history']), 2)
        self.assertEqual(saved['items'][0]['history'][0]['status'], 'passed')

    def test_plan_snapshot_and_release_snapshot_survive_edits(self):
        _, release, _, cases = self.fixture()
        plan = self.plan(release, cases)
        self.request('/api/releases/' + release['id'], {**release,"name":"V1.1.1","requirement_ids":[]}, 'PUT')
        self.request('/api/functional_cases/' + cases[0]['id'], self.edit(cases[0],name="修订内容"), 'PUT')
        self.assertEqual(self.request('/api/test_plans/' + plan['id']), plan)
        self.round(plan, expected=400)
        self.assertEqual(plan['release_snapshot']['name'], 'V1.1.0')
        self.assertNotEqual(plan['items'][0]['case_snapshot']['name'], '修订内容')

    def test_automated_batch_real_browser_and_missing_script_blocked(self):
        _, release, _, cases = self.fixture()
        case = cases[0]
        script = self.request('/api/functional_cases/' + case['id'] + '/automation', {
            'case_revision':case['revision'], 'base_url': self.origin + '/not-found',
            'steps':demo_steps(), 'timeout_ms':1000}, 'PUT')
        plan = self.plan(release, cases)
        run = self.round(plan, 'automated')
        self.result(run, 0, expected=400)
        done = self.finish(run)
        self.assertEqual(done['items'][0]['status'], 'passed', done)
        self.assertEqual(done['items'][1]['status'], 'blocked')
        self.assertEqual(done['status'], 'blocked')
        report = self.request('/api/functional_runs/' + done['items'][0]['functional_run_id'])
        self.assertEqual(report['test_context']['release_id'], release['id'])
        self.assertEqual(report['test_context']['test_type'], 'new')
        self.assertEqual(report['script_snapshot']['base_url'], release['target_urls']['sys-location'])
        self.assertEqual(self.request('/api/ui_scripts/' + case['id']), script)

    def test_automated_stale_script_is_blocked_and_plan_remains_immutable(self):
        _, release, _, cases = self.fixture()
        self.server.platform.save('ui_scripts', {'id':cases[0]['id'], 'case_id':cases[0]['id'],
            'version':1,'case_revision':0,'base_url':release['target_urls']['sys-location'],'steps':demo_steps()})
        plan = self.plan(release, cases)
        done = self.finish(self.round(plan, 'automated', 'new'))
        self.assertEqual(done['items'][0]['status'], 'blocked')
        self.assertIn('用例已修订', done['items'][0]['note'])
        self.request('/api/test_plans/' + plan['id'], {**plan,'items':[]}, 'PUT', expected=400)

    def test_cancel_queued_automated_round_preserves_history(self):
        _, release, _, cases = self.fixture()
        plan = self.plan(release, cases)
        manual = self.result(self.round(plan), 0)
        # 单工作线程中的独立阻塞点，保证取消发生在这一轮调度前。
        import threading
        gate = threading.Event()
        self.server.platform.plan_executor.submit(gate.wait, 3)
        automated = self.round(plan, 'automated')
        self.request('/api/test_rounds/' + automated['id'] + '/cancel', {})
        gate.set()
        done = self.finish(automated)
        self.assertTrue(all(i['status']=='blocked' for i in done['items']))
        self.assertEqual(self.request('/api/test_rounds/' + manual['id']), manual)

    def test_restart_recovers_interrupted_round_and_keeps_manual_results(self):
        from server import Platform
        _, release, _, cases = self.fixture()
        plan = self.plan(release, cases)
        manual = self.result(self.round(plan), 0)
        interrupted = {**manual, 'id':'round-interrupted', 'mode':'automated','status':'running'}
        interrupted['items'] = [{**i, 'status':'running'} for i in manual['items']]
        self.server.platform.save('test_rounds', interrupted)
        reopened = Platform(self.db_path, self.origin)
        try:
            restored = reopened.get('test_rounds', interrupted['id'])
            self.assertEqual(restored['status'], 'blocked')
            self.assertTrue(all(i['status']=='blocked' for i in restored['items']))
            self.assertEqual(reopened.get('test_rounds', manual['id']), manual)
            self.assertEqual(reopened.get('test_plans', plan['id']), plan)
        finally:
            reopened.shutdown_versions()
            reopened.shutdown_execution()

    def test_case_library_execute_rejected_without_creating_a_run(self):
        _, release, _, cases = self.fixture()
        case = cases[0]
        self.request('/api/functional_cases/' + case['id'] + '/automation', {
            'case_revision':case['revision'], 'base_url':release['target_urls']['sys-location'], 'steps':demo_steps()}, 'PUT')
        before = self.request('/api/functional_runs')
        result = self.request('/api/functional_cases/' + case['id'] + '/execute', {
            'case_revision':case['revision'], 'script_version':1}, expected=400)
        self.assertIn('测试计划', result['error'])
        self.assertEqual(self.request('/api/functional_runs'), before)

    def test_round_selection_rejects_empty_duplicate_foreign_or_wrong_type_cases(self):
        _, release, _, cases = self.fixture()
        plan = self.plan(release, cases)
        base = {'mode':'manual', 'scope':'all', 'executor':'boss'}
        for ids in ([], [cases[0]['id']]*2, ['fc-not-in-plan'], 'not-a-list', [None]):
            self.request('/api/test_plans/' + plan['id'] + '/rounds', {**base,'case_ids':ids}, expected=400)
        self.request('/api/test_plans/' + plan['id'] + '/rounds', {
            **base,'scope':'new','case_ids':[cases[1]['id']]}, expected=400)
        self.assertFalse(any(r['plan_id']==plan['id'] for r in self.request('/api/test_rounds')))

    def test_selected_automation_executes_only_chosen_case_and_leaves_plan_and_old_round(self):
        _, release, _, cases = self.fixture()
        case = cases[0]
        self.request('/api/functional_cases/' + case['id'] + '/automation', {
            'case_revision':case['revision'], 'base_url':release['target_urls']['sys-location'], 'steps':demo_steps(), 'timeout_ms':1000}, 'PUT')
        plan = self.plan(release, cases)
        first = self.round(plan)
        self.result(first, 0, 'blocked', '历史手工记录')
        old = self.request('/api/test_rounds/' + first['id'])
        # 没有选择的用例即使已经修订，也不影响本轮所选用例执行。
        self.request('/api/functional_cases/' + cases[1]['id'], self.edit(cases[1],name='未选用例的修订'), 'PUT')
        run = self.request('/api/test_plans/' + plan['id'] + '/rounds', {
            'mode':'automated','scope':'new','executor':'boss','case_ids':[case['id']]}, expected=201)
        done = self.finish(run)
        self.assertEqual(done['status'], 'passed', done)
        self.assertEqual(done['case_ids'], [case['id']])
        self.assertEqual(len(done['items']), 1)
        self.assertEqual(self.request('/api/test_plans/' + plan['id']), plan)
        self.assertEqual(self.request('/api/test_rounds/' + first['id']), old)
        reports = [r for r in self.request('/api/functional_runs') if r.get('test_context',{}).get('round_id')==done['id']]
        self.assertEqual([r['case_id'] for r in reports], [case['id']])


if __name__ == '__main__':
    unittest.main()
