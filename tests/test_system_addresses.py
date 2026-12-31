"""隔离数据库与两个真实 HTTP 服务验证多系统地址隔离、快照和路径规则。"""
import copy
import importlib.util
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import test_review_workflow as helpers
import test_versions as versions
from test_addresses import resolve_entry


@unittest.skipUnless(importlib.util.find_spec('playwright'), '需要 Playwright')
class SystemAddressTests(unittest.TestCase):
    request = helpers.ReviewWorkflowTests.request
    review = helpers.ReviewWorkflowTests.review
    finish = versions.VersionTests.finish

    @classmethod
    def setUpClass(cls):
        helpers.ReviewWorkflowTests.setUpClass.__func__(cls)
        cls.targets = []
        cls.visits = {'sys-location': [], 'sys-ops': []}
        cls.urls = {}
        for sid in cls.visits:
            def handler(system_id):
                class Target(BaseHTTPRequestHandler):
                    def do_GET(self):
                        cls.visits[system_id].append(self.path)
                        body = f'<html><h1 id="system">{system_id}</h1></html>'.encode()
                        self.send_response(200)
                        self.send_header('Content-Type', 'text/html; charset=utf-8')
                        self.send_header('Content-Length', str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)

                    def log_message(self, *args):
                        pass
                return Target
            server = ThreadingHTTPServer(('127.0.0.1', 0), handler(sid))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            cls.targets.append((server, thread))
            cls.urls[sid] = f'http://127.0.0.1:{server.server_port}/app/'

    @classmethod
    def tearDownClass(cls):
        for server, thread in cls.targets:
            server.shutdown()
            server.server_close()
            thread.join()
        helpers.ReviewWorkflowTests.tearDownClass.__func__(cls)

    def case(self, sid, entry='', steps=None):
        case = self.request('/api/functional_cases/import', {'system_id': sid, 'filename': '系统测试.csv',
            'rows': [{'row': 2, 'fields': {'用例标题': self.id()+sid+uuid.uuid4().hex[:6], '操作步骤': '打开本系统页面', '预期结果': '显示本系统标识'}}]},
            expected=201)['cases'][0]
        case = self.review([case])['cases'][0]
        script = self.request('/api/functional_cases/'+case['id']+'/automation', {
            'case_revision': case['revision'], 'base_url': entry, 'timeout_ms': 1000,
            'steps': steps or [{'name': '核对系统归属', 'action': 'assert_text', 'selector': '#system', 'value': sid}]}, 'PUT')
        return case, script

    def setup_plan(self, urls=None, systems=None, entries=None):
        systems = systems or ['sys-location', 'sys-ops']
        project = self.request('/api/projects', {'name': self.id(), 'system_ids': systems}, expected=201)
        release = self.request('/api/releases', {'name': 'V1', 'project_id': project['id'],
            'target_urls': urls if urls is not None else {sid: self.urls[sid] for sid in systems}}, expected=201)
        pairs = [self.case(sid, (entries or {}).get(sid, '')) for sid in systems]
        plan = self.request('/api/test_plans', {'name': '多系统验证', 'release_id': release['id'],
            'items': [{'case_id': c['id'], 'case_revision': c['revision'], 'test_type': 'regression'} for c, _ in pairs]}, expected=201)
        return project, release, plan, pairs

    def execute(self, plan, ids=None):
        return self.finish(self.request('/api/test_plans/'+plan['id']+'/rounds', {
            'mode': 'automated', 'executor': '地址隔离验收',
            **({'case_ids': ids} if ids is not None else {})}, expected=201))

    def test_defaults_validation_and_version_preservation(self):
        for sid in self.urls:
            system = self.request('/api/systems/'+sid)
            self.request('/api/systems/'+sid, {**system, 'default_test_url': self.urls[sid]}, 'PUT')
        project = self.request('/api/projects', {'name': self.id(), 'system_ids': list(self.urls)}, expected=201)
        release = self.request('/api/releases', {'name': '自动带入', 'project_id': project['id']}, expected=201)
        self.assertEqual(release['target_urls'], self.urls)
        self.assertNotIn('target_url', release)
        system = self.request('/api/systems/sys-location')
        self.request('/api/systems/sys-location', {**system, 'default_test_url': 'https://changed.example.com'}, 'PUT')
        self.assertEqual(self.request('/api/releases/'+release['id']), release)
        for value in [None, 1, 'file:///C:/test', 'http://user:secret@localhost', 'http://localhost:99999', 'http://[', 'http://local host']:
            self.request('/api/systems/sys-location', {**system, 'default_test_url': value}, 'PUT', expected=400)
        for targets in [[], {'unknown': self.urls['sys-location']}, {'sys-location': None}, {'sys-location': 'javascript:bad'}]:
            self.request('/api/releases', {'name': '坏地址', 'project_id': project['id'], 'target_urls': targets}, expected=400)
        self.request('/api/releases', {'name': '不能广播', 'project_id': project['id'], 'target_url': self.urls['sys-location']}, expected=400)
        changed = self.request('/api/releases/'+release['id'], {**release, 'target_urls': {'sys-location': ''}}, 'PUT')
        self.assertEqual(changed['target_urls'], {'sys-location': '', 'sys-ops': ''})

    def test_two_real_systems_paths_preview_and_frozen_addresses(self):
        _, release, plan, pairs = self.setup_plan(entries={'sys-location': 'login', 'sys-ops': '/dashboard'})
        ids = [c['id'] for c, _ in pairs]
        before_reports = self.request('/api/functional_runs')
        preview = self.request('/api/test_plans/'+plan['id']+'/execution-preview', {'case_ids': ids})['items']
        expected = [self.urls['sys-location']+'login', self.urls['sys-ops'].replace('/app/', '/dashboard')]
        self.assertEqual([r['entry_url'] for r in preview], expected)
        self.assertTrue(all(not r['error'] for r in preview))
        self.assertEqual(self.request('/api/functional_runs'), before_reports)
        self.request('/api/releases/'+release['id'], {**release, 'target_urls': {'sys-location': self.urls['sys-ops'], 'sys-ops': ''}}, 'PUT')
        done = self.execute(plan)
        self.assertEqual(done['status'], 'passed', done)
        self.assertEqual(self.request('/api/test_plans/'+plan['id']), plan)
        for index, item in enumerate(done['items']):
            report = self.request('/api/functional_runs/'+item['functional_run_id'])
            sid = item['case_snapshot']['system_id']
            self.assertEqual(report['system_id'], sid)
            self.assertEqual(report['test_context']['system_id'], sid)
            self.assertEqual(report['test_context']['system_name'], plan['system_targets'][sid]['name'])
            self.assertEqual(report['test_context']['target_url'], self.urls[sid])
            self.assertEqual(report['script_snapshot']['base_url'], expected[index])
            self.assertIn(expected[index], report['steps'][0]['actual'])
            self.assertEqual(report['steps'][-1]['actual'], sid)
            self.assertEqual(self.request('/api/ui_scripts/'+item['case_id']), pairs[index][1])
        self.assertIn('/app/login', self.visits['sys-location'])
        self.assertIn('/dashboard', self.visits['sys-ops'])

    def test_missing_address_only_blocks_that_system_without_fallback(self):
        _, release, plan, pairs = self.setup_plan(urls={'sys-location': self.urls['sys-location'], 'sys-ops': ''})
        system = self.request('/api/systems/sys-ops')
        self.request('/api/systems/sys-ops', {**system, 'default_test_url': self.urls['sys-ops']}, 'PUT')
        # 用例中即使有完整地址，也不能补掉冻结计划中的缺失地址。
        case, script = pairs[1]
        self.request('/api/functional_cases/'+case['id']+'/automation', {**script, 'script_version': script['version'],
            'base_url': self.urls['sys-ops']}, 'PUT')
        preview = self.request('/api/test_plans/'+plan['id']+'/execution-preview', {'case_ids': [c['id'] for c, _ in pairs]})['items']
        self.assertIn('未配置测试地址', preview[1]['error'])
        done = self.execute(plan)
        self.assertEqual([i['status'] for i in done['items']], ['passed', 'blocked'])
        self.assertNotIn('functional_run_id', done['items'][1])
        selected = self.execute(plan, [pairs[0][0]['id']])
        self.assertEqual(selected['status'], 'passed')
        fixed = self.request('/api/releases/'+release['id'], {**release, 'target_urls': self.urls}, 'PUT')
        self.assertEqual(self.request('/api/test_plans/'+plan['id']), plan)
        self.assertEqual(fixed['target_urls'], self.urls)

    def test_legacy_single_system_supported_and_multisystem_never_broadcast(self):
        for systems in [['sys-location'], ['sys-location', 'sys-ops']]:
            _, release, plan, _ = self.setup_plan(systems=systems)
            old = copy.deepcopy(plan)
            old.pop('system_targets')
            old['release_snapshot'].pop('target_urls')
            old['release_snapshot']['target_url'] = self.urls['sys-location']
            self.server.platform.save('test_plans', old)
            done = self.execute(old)
            self.assertEqual(done['status'], 'passed' if len(systems) == 1 else 'blocked')
            if len(systems) > 1:
                self.assertTrue(all('未配置测试地址' in i['note'] for i in done['items']))
                self.assertTrue(all('functional_run_id' not in i for i in done['items']))
            self.assertEqual(self.request('/api/test_plans/'+old['id']), old)

    def test_path_rules_and_invalid_page_entries(self):
        self.assertEqual(resolve_entry('https://test.example.com/app/', 'login'), 'https://test.example.com/app/login')
        self.assertEqual(resolve_entry('https://test.example.com/app/', '/login'), 'https://test.example.com/login')
        self.assertEqual(resolve_entry('https://test.example.com/app/', ''), 'https://test.example.com/app/')
        self.assertEqual(resolve_entry('https://test.example.com/app/', 'https://old.example.com/login'), 'https://test.example.com/app/')
        case, script = self.case('sys-location')
        for entry in ['http://[', '//other.example.com', 'javascript:bad', '/\\other.example.com', '/bad path', None]:
            self.request('/api/functional_cases/'+case['id']+'/automation', {**script, 'script_version': script['version'], 'base_url': entry}, 'PUT', expected=400)

    def test_cross_system_open_and_changed_confirmation_are_rejected(self):
        _, _, plan, pairs = self.setup_plan()
        case, script = pairs[0]
        altered = self.request('/api/functional_cases/'+case['id']+'/automation', {**script, 'script_version': script['version'],
            'steps': [{'name': '错误系统', 'action': 'open', 'value': self.urls['sys-ops']}, *script['steps']]}, 'PUT')
        row = self.request('/api/test_plans/'+plan['id']+'/execution-preview', {'case_ids': [case['id']]})['items'][0]
        self.assertIn('其他系统地址', row['error'])
        self.assertEqual(self.execute(plan, [case['id']])['items'][0]['status'], 'blocked')
        self.request('/api/test_plans/'+plan['id']+'/rounds', {'mode': 'automated', 'executor': '旧确认',
            'case_ids': [case['id']], 'script_versions': {case['id']: script['version']}}, expected=400)
        for ids in [[], [case['id'], case['id']], ['not-in-plan']]:
            self.request('/api/test_plans/'+plan['id']+'/execution-preview', {'case_ids': ids}, expected=400)


if __name__ == '__main__':
    unittest.main()
