"""隔离库验证编辑、关联删除、执行保护和空库重启。"""
import copy
import tempfile
import unittest
from pathlib import Path

import test_review_workflow as helpers
import test_versions as versions
from server import COLLECTIONS, Platform
from ui_execution import demo_steps
from maintenance_reset import reset_business_data


class RecordManagementTests(unittest.TestCase):
    setUpClass = classmethod(helpers.ReviewWorkflowTests.setUpClass.__func__)
    tearDownClass = classmethod(helpers.ReviewWorkflowTests.tearDownClass.__func__)
    request = helpers.ReviewWorkflowTests.request
    draft = helpers.ReviewWorkflowTests.draft
    review = helpers.ReviewWorkflowTests.review
    fixture = versions.VersionTests.fixture
    plan = versions.VersionTests.plan
    round = versions.VersionTests.round
    result = versions.VersionTests.result
    finish = versions.VersionTests.finish

    def preview(self, collection, record_id):
        return self.request(f'/api/{collection}/{record_id}/deletion-preview')

    def delete(self, collection, record_id, expected=200, token=None):
        if token is None:
            token = self.preview(collection, record_id)['confirmation_token']
        return self.request(f'/api/{collection}/{record_id}', {'confirmation_token': token}, 'DELETE', expected=expected)

    def test_empty_database_stays_empty_after_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / 'empty.db'
            for _ in range(2):
                platform = Platform(database, self.origin)
                try:
                    self.assertTrue(all(platform.list(key) == [] for key in COLLECTIONS))
                finally:
                    platform.shutdown_versions()
                    platform.shutdown_execution()

    def test_offline_reset_backs_up_all_collections_and_screenshots(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            database = root / 'data' / 'platform.db'
            platform = Platform(database, self.origin, seed_demo=True)
            platform.save('legacy-hidden', {'id': 'legacy', 'content': '也要清空的旧数据'})
            evidence = database.parent / 'ui-evidence'
            evidence.mkdir()
            (evidence / 'example.png').write_bytes(b'example-image')
            before = {key: platform.list(key) for key in [*COLLECTIONS, 'legacy-hidden']}
            platform.shutdown_versions()
            platform.shutdown_execution()
            result = reset_business_data(database, root / 'backups')
            self.assertEqual(result['remaining_records'], 0)
            self.assertEqual(list(evidence.iterdir()), [])
            backup = Platform(Path(result['backup']) / 'platform.db', self.origin)
            reopened = Platform(database, self.origin)
            try:
                for key in before:
                    self.assertEqual(backup.list(key), before[key])
                    self.assertEqual(reopened.list(key), [])
                self.assertEqual((Path(result['backup']) / 'ui-evidence' / 'example.png').read_bytes(), b'example-image')
            finally:
                for instance in [backup, reopened]:
                    instance.shutdown_versions()
                    instance.shutdown_execution()

    def test_system_requirement_edit_and_reference_checks(self):
        system = self.request('/api/systems', {'name': '可维护系统'}, expected=201)
        updated = self.request('/api/systems/' + system['id'], {'name': '修改后的系统'}, 'PUT')
        self.assertEqual(updated['name'], '修改后的系统')
        req = self.request('/api/requirements', {'name': '待维护需求', 'system_id': system['id'], 'module': '查询', 'content': '查询，显示结果'}, expected=201)
        before = self.request('/api/bootstrap')
        self.assertFalse(self.preview('systems', system['id'])['can_delete'])
        self.delete('systems', system['id'], expected=400)
        self.assertEqual(before, self.request('/api/bootstrap'))
        req = self.request('/api/requirements/' + req['id'], {**req, 'name': '修改后的需求'}, 'PUT')
        self.assertEqual(req['version'], 2)
        self.delete('requirements', req['id'])
        self.delete('systems', system['id'])
        self.request('/api/systems/' + system['id'], expected=400)

    def test_parents_cannot_leave_dangling_references(self):
        project, release, req, cases = self.fixture()
        plan = self.plan(release, cases)
        before = self.request('/api/bootstrap')
        for collection, record in [('projects', project), ('releases', release), ('requirements', req), ('functional_cases', cases[0])]:
            self.assertFalse(self.preview(collection, record['id'])['can_delete'])
            self.delete(collection, record['id'], expected=400)
        self.assertEqual(before, self.request('/api/bootstrap'))
        self.delete('test_plans', plan['id'])
        self.delete('releases', release['id'])
        self.delete('projects', project['id'])
        for case in cases:
            self.delete('functional_cases', case['id'])
        self.delete('requirements', req['id'])

    def test_delete_requires_current_confirmation_and_preserves_other_records(self):
        system = self.request('/api/systems', {'name': '删除前版本'}, expected=201)
        token = self.preview('systems', system['id'])['confirmation_token']
        self.request('/api/systems/' + system['id'], {'name': '删除前已修改'}, 'PUT')
        before = self.request('/api/bootstrap')
        self.delete('systems', system['id'], token=token, expected=400)
        self.request('/api/systems/' + system['id'], {}, 'DELETE', expected=400)
        self.assertEqual(before, self.request('/api/bootstrap'))
        self.delete('systems', system['id'])
        self.assertEqual([s for s in before['systems'] if s['id'] != system['id']], self.request('/api/systems'))
        self.request('/api/functional_runs/missing', {}, 'DELETE', expected=400)

    def test_plan_scope_edits_before_execution_and_metadata_afterwards(self):
        project, release, _, cases = self.fixture()
        plan = self.plan(release, cases)
        before_snapshot = copy.deepcopy(plan['release_snapshot'])
        self.request('/api/releases/' + release['id'], {**release, 'name': 'V2', 'target_urls': {'sys-location': 'http://new.invalid'}}, 'PUT')
        update = {'name': '修改后的计划', 'owner': '新负责人', 'revision': plan['revision'],
                  'items': [{'case_id': cases[1]['id'], 'case_revision': cases[1]['revision'], 'test_type': 'regression'}]}
        revised = self.request('/api/test_plans/' + plan['id'], update, 'PUT')
        self.assertEqual(revised['release_snapshot'], before_snapshot)
        self.assertEqual(revised['system_targets'], plan['system_targets'])
        self.assertEqual([i['case_id'] for i in revised['items']], [cases[1]['id']])
        self.request('/api/test_plans/' + plan['id'], update, 'PUT', expected=400)
        manual = self.round(revised)
        self.result(manual, 0)
        history = self.request('/api/test_rounds/' + manual['id'])
        self.request('/api/test_plans/' + plan['id'], {**update, 'revision': revised['revision']}, 'PUT', expected=400)
        changed = self.request('/api/test_plans/' + plan['id'], {'name': '仅改名称', 'owner': '', 'revision': revised['revision']}, 'PUT')
        self.assertEqual(changed['items'], revised['items'])
        self.assertEqual(history, self.request('/api/test_rounds/' + manual['id']))
        self.request('/api/test_plans/' + plan['id'], {'name': '拒绝改快照', 'owner': '', 'revision': changed['revision'], 'system_targets': {}}, 'PUT', expected=400)

    def test_plan_deletion_removes_only_its_rounds_reports_and_screenshots(self):
        _, release, _, cases = self.fixture()
        self.request('/api/functional_cases/' + cases[0]['id'] + '/automation', {'case_revision': cases[0]['revision'],
            'base_url': self.origin + '/functional-demo', 'steps': demo_steps(), 'timeout_ms': 1000}, 'PUT')
        plan = self.plan(release, cases)
        automated = self.finish(self.round(plan, 'automated', 'new'))
        self.assertEqual(automated['status'], 'passed')
        report_id = automated['items'][0]['functional_run_id']
        screenshot = self.server.platform.evidence_root / (report_id + '.png')
        self.assertTrue(screenshot.exists())
        unrelated_plan = self.plan(release, cases)
        unrelated_round = self.round(unrelated_plan)
        preview = self.preview('test_plans', plan['id'])
        self.assertEqual(preview['counts'], {'test_plans': 1, 'test_rounds': 1, 'functional_runs': 1})
        self.delete('test_plans', plan['id'])
        self.assertFalse(screenshot.exists())
        self.request('/api/test_rounds/' + automated['id'], expected=400)
        self.request('/api/functional_runs/' + report_id, expected=400)
        self.assertEqual(self.request('/api/test_plans/' + unrelated_plan['id']), unrelated_plan)
        self.assertEqual(self.request('/api/test_rounds/' + unrelated_round['id']), unrelated_round)
        self.assertEqual(self.request('/api/functional_cases/' + cases[0]['id']), cases[0])

    def test_active_plan_and_configuration_deletion_are_blocked(self):
        _, release, _, cases = self.fixture()
        plan = self.plan(release, cases)
        script = self.request('/api/functional_cases/' + cases[0]['id'] + '/automation', {'case_revision': cases[0]['revision'],
            'base_url': '', 'steps': demo_steps(), 'timeout_ms': 1000}, 'PUT')
        # 在锁内固定正在执行的状态，不提交虚构浏览器任务。
        active = {'id': 'active-' + plan['id'], 'plan_id': plan['id'], 'mode': 'automated', 'status': 'running',
                  'items': [{'case_id': cases[0]['id']}], 'created_at': '2026-12-31T00:00:00Z'}
        platform = self.server.platform
        platform.save('test_rounds', active)
        self.assertFalse(self.preview('test_plans', plan['id'])['can_delete'])
        self.assertFalse(self.preview('ui_scripts', script['id'])['can_delete'])
        self.delete('test_plans', plan['id'], expected=400)
        self.delete('ui_scripts', script['id'], expected=400)
        self.request('/api/test_plans/' + plan['id'], {'name': plan['name'], 'owner': '', 'revision': plan['revision']}, 'PUT', expected=400)
        platform.save('test_rounds', {**active, 'status': 'blocked'})
        self.delete('ui_scripts', script['id'])
        self.delete('test_plans', plan['id'])

    def test_configuration_delete_preserves_report_snapshots(self):
        _, release, _, cases = self.fixture()
        script = self.request('/api/functional_cases/' + cases[0]['id'] + '/automation', {'case_revision': cases[0]['revision'],
            'base_url': self.origin + '/functional-demo', 'steps': demo_steps(), 'timeout_ms': 1000}, 'PUT')
        plan = self.plan(release, cases)
        automated = self.finish(self.round(plan, 'automated', 'new'))
        report_id = automated['items'][0]['functional_run_id']
        report = self.request('/api/functional_runs/' + report_id)
        self.delete('ui_scripts', script['id'])
        self.assertEqual(report, self.request('/api/functional_runs/' + report_id))
        self.assertEqual(automated, self.request('/api/test_rounds/' + automated['id']))
        recreated = self.request('/api/functional_cases/' + cases[0]['id'] + '/automation', {'case_revision': cases[0]['revision'],
            'base_url': self.origin + '/functional-demo', 'steps': demo_steps(), 'timeout_ms': 1000}, 'PUT')
        self.assertGreater(recreated['version'], script['version'])
        self.request('/api/test_plans/' + plan['id'] + '/rounds', {'mode': 'automated', 'executor': 'boss',
            'case_ids': [cases[0]['id']], 'script_versions': {cases[0]['id']: script['version']}}, expected=400)


if __name__ == '__main__':
    unittest.main()
