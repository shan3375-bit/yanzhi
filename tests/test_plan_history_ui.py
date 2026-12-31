"""隔离数据库上的真实浏览器回归：报告入口、历史上下文和旧记录保留。"""
import copy
import importlib.util
import unittest

import test_review_workflow as helpers
import test_versions as versions
from ui_execution import demo_steps


@unittest.skipUnless(importlib.util.find_spec('playwright'), '需要 Playwright')
class PlanHistoryUITests(unittest.TestCase):
    request = helpers.ReviewWorkflowTests.request
    draft = helpers.ReviewWorkflowTests.draft
    review = helpers.ReviewWorkflowTests.review
    edit = helpers.ReviewWorkflowTests.edit
    fixture = versions.VersionTests.fixture
    plan = versions.VersionTests.plan
    round = versions.VersionTests.round
    result = versions.VersionTests.result
    finish = versions.VersionTests.finish

    @classmethod
    def setUpClass(cls):
        helpers.ReviewWorkflowTests.setUpClass.__func__(cls)
        from playwright.sync_api import sync_playwright
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(channel='msedge', headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        helpers.ReviewWorkflowTests.tearDownClass.__func__(cls)

    def setUp(self):
        self.context = self.browser.new_context(viewport={'width': 1440, 'height': 1080}, locale='zh-CN')
        self.page = self.context.new_page()
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))

    def tearDown(self):
        self.context.close()
        self.assertEqual(self.errors, [])

    def open_plan(self, project, release, plan):
        self.page.goto(self.origin + '/#versions')
        self.page.locator('#version-project').select_option(project['id'])
        self.page.locator(f'[data-version="open-release"][data-id="{release["id"]}"]').click()
        self.page.locator(f'[data-version="open-plan"][data-id="{plan["id"]}"]').click()
        self.page.locator('#version-round').wait_for()

    def test_menu_library_and_old_address(self):
        from playwright.sync_api import expect
        project, release, _, cases = self.fixture()
        self.plan(release, cases)
        self.page.goto(self.origin + '/#executions')
        self.page.locator('#version-project').wait_for()
        self.assertTrue(self.page.url.endswith('#versions'))
        self.assertEqual(self.page.locator('#navigation .nav-item').count(), 5)
        self.assertNotIn('功能执行记录', self.page.locator('#navigation').inner_text())
        self.page.locator('a[href="#functional"]').click()
        expect(self.page.locator('#page-content h1')).to_have_text('功能用例库')
        self.assertIn('页面操作配置', self.page.locator('#page-content').inner_text())
        self.assertNotIn('最近执行', self.page.locator('#page-content').inner_text())
        self.assertEqual(self.page.locator('[data-wf="automation-report"]').count(), 0)
        self.page.locator(f'[data-wf="functional-detail"][data-id="{cases[0]["id"]}"]').click()
        expect(self.page.locator('#detail-dialog')).to_be_visible()
        self.assertEqual(self.page.locator('#detail-dialog [data-wf="automation-report"]').count(), 0)
        self.assertEqual(self.page.locator('#detail-dialog [data-wf="automation-config"]').count(), 1)

    def test_history_context_archive_and_query_restoration(self):
        from playwright.sync_api import expect
        project, release, _, cases = self.fixture()
        case = cases[0]
        self.request('/api/functional_cases/' + case['id'] + '/automation', {
            'case_revision': case['revision'], 'base_url': release['target_urls']['sys-location'],
            'steps': demo_steps(), 'timeout_ms': 1000}, 'PUT')
        plan = self.plan(release, cases)
        automated = self.finish(self.round(plan, 'automated', 'new'))
        report_id = automated['items'][0]['functional_run_id']
        self.assertEqual(automated['status'], 'passed')
        manual = self.round(plan)
        self.result(manual, 0, 'failed', '查询结果与预期不一致')
        self.result(manual, 1, 'skipped', '本轮暂缓回归')
        # 构造旧版无计划归属的归档快照，明确不伪造计划/轮次关系。
        legacy = copy.deepcopy(self.request('/api/functional_runs/' + report_id))
        legacy.pop('test_context')
        legacy.update(id='legacy-location', name='早期定位记录')
        self.server.platform.save('functional_runs', legacy)
        other = {**legacy, 'id': 'legacy-ops', 'name': '不应出现在定位项目的归档', 'system_id': 'sys-ops'}
        self.server.platform.save('functional_runs', other)
        before = {k: self.request('/api/' + k) for k in ['test_plans', 'test_rounds', 'functional_runs']}
        self.open_plan(project, release, plan)
        expect(self.page.locator('#version-round')).to_have_value(manual['id'])
        self.assertEqual(self.page.locator('.version-stats strong').all_text_contents(), ['2', '0', '1', '0', '1', '0'])
        self.assertIn('跳过', self.page.locator('.version-type-summary').inner_text())
        self.assertIn('结束时间', self.page.locator('.plan-round-meta').inner_text())
        self.page.locator('[data-plan-disclosure="history"] > summary').click()
        self.page.locator(f'[data-version="view-round"][data-id="{automated["id"]}"]').click()
        self.page.locator('#plan-test-filter').select_option('new')
        self.page.locator('[name="plan-execution-case"]').check()
        self.page.locator(f'[data-wf="automation-report"][data-id="{report_id}"]').click()
        report = self.page.locator('#detail-dialog')
        expect(report).to_be_visible()
        for name in [project['name'], release['name'], plan['name'], '第 1 轮', '新需求测试']:
            self.assertIn(name, report.locator('.report-context').inner_text())
        self.assertIn('预期', report.inner_text())
        self.assertEqual(report.locator('.execution-screenshot').count(), 1)
        self.page.get_by_role('button', name='返回计划查询', exact=True).click()
        expect(self.page.locator('#version-round')).to_have_value(automated['id'])
        expect(self.page.locator('#plan-test-filter')).to_have_value('new')
        expect(self.page.locator('[name="plan-execution-case"]')).to_be_checked()
        self.page.reload()
        expect(self.page.locator('#version-round')).to_have_value(automated['id'])
        expect(self.page.locator('#plan-test-filter')).to_have_value('new')
        self.page.locator('a[href="#versions"]').click()
        self.page.locator(f'[data-version="open-release"][data-id="{release["id"]}"]').click()
        self.page.locator(f'[data-version="open-plan"][data-id="{plan["id"]}"]').click()
        expect(self.page.locator('#version-round')).to_have_value(automated['id'])
        expect(self.page.locator('#plan-test-filter')).to_have_value('new')
        archive = self.page.locator('[data-plan-disclosure="archive"]')
        archive.locator('summary').click()
        self.assertIn('早期定位记录', archive.inner_text())
        self.assertNotIn(other['name'], archive.inner_text())
        self.assertEqual(archive.locator('[data-wf="automation-report"]').count(), 1)
        self.assertEqual(self.page.locator('.version-stats strong').all_text_contents(), ['1', '1', '0', '0', '0', '0'])
        archive.get_by_role('button', name='归档报告').click()
        self.assertIn('未关联测试计划', report.inner_text())
        self.assertEqual(report.locator('.report-context').count(), 0)
        self.page.get_by_role('button', name='返回计划查询', exact=True).click()
        for k, records in before.items():
            self.assertEqual(self.request('/api/' + k), records)

    def test_multi_system_defaults_version_round_trip_filter_and_execution(self):
        from playwright.sync_api import expect
        urls = {'sys-location': self.origin+'/functional-demo', 'sys-ops': self.origin+'/functional-demo?system=ops'}
        self.page.goto(self.origin+'/#systems')
        self.page.locator('[data-wf="edit-system"][data-id="sys-location"]').click()
        self.page.locator('[name="default_test_url"]').fill(urls['sys-location'])
        self.page.get_by_role('button', name='保存', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()
        ops = self.request('/api/systems/sys-ops')
        self.request('/api/systems/sys-ops', {**ops, 'default_test_url': urls['sys-ops']}, 'PUT')
        project = self.request('/api/projects', {'name': '多系统页面验收', 'system_ids': list(urls)}, expected=201)
        self.page.goto(self.origin+'/#versions')
        self.page.reload()
        self.page.locator('#version-project').select_option(project['id'])
        self.page.locator('[data-version="new-release"]').click()
        expect(self.page.locator('[name="target-url-sys-location"]')).to_have_value(urls['sys-location'])
        expect(self.page.locator('[name="target-url-sys-ops"]')).to_have_value(urls['sys-ops'])
        self.assertEqual(self.page.locator('[name="target_url"]').count(), 0)
        self.page.locator('[name="name"]').fill('多系统 V1')
        self.page.get_by_role('button', name='保存', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()
        release = next(r for r in self.request('/api/releases') if r['project_id'] == project['id'])
        self.assertEqual(release['target_urls'], urls)
        self.page.get_by_role('button', name='编辑版本', exact=True).click()
        for sid, url in urls.items():
            expect(self.page.locator('[name="target-url-'+sid+'"]')).to_have_value(url)
        self.page.get_by_role('button', name='取消', exact=True).click()
        cases = []
        for sid in urls:
            case = self.request('/api/functional_cases/import', {'system_id': sid, 'filename': '多系统页面.csv',
                'rows': [{'row': 2, 'fields': {'用例标题': '多系统浏览器-'+sid, '操作步骤': '登录并查询', '预期结果': '显示本系统结果'}}]}, expected=201)['cases'][0]
            case = self.review([case])['cases'][0]
            self.request('/api/functional_cases/'+case['id']+'/automation', {
                'case_revision': case['revision'], 'base_url': '', 'steps': demo_steps(), 'timeout_ms': 1000}, 'PUT')
            cases.append(case)
        plan = self.request('/api/test_plans', {'name': '跨系统计划', 'release_id': release['id'],
            'items': [{'case_id': c['id'], 'case_revision': c['revision'], 'test_type': 'regression'} for c in cases]}, expected=201)
        self.page.reload()
        self.open_plan(project, release, plan)
        for sid in urls:
            self.page.locator('#plan-system-filter').select_option(sid)
            self.assertEqual(self.page.locator('[name="plan-execution-case"]').count(), 1)
            self.page.locator('#plan-execution-all').check()
        self.assertIn('（2）', self.page.locator('[data-version="automate-selected"]').inner_text())
        self.page.locator('[data-version="automate-selected"]').click()
        expect(self.page.locator('.plan-execution-preview p')).to_have_count(2)
        for sid, url in urls.items():
            self.assertIn(url, self.page.locator('.plan-execution-preview').inner_text())
        self.page.get_by_role('button', name='开始自动执行', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()
        self.page.wait_for_function("document.querySelector('.plan-round-panel .badge')?.textContent==='通过'", timeout=30000)
        self.assertEqual(self.page.locator('.version-stats strong').all_text_contents()[:2], ['2', '2'])
        self.page.get_by_role('button', name='用例报告', exact=True).click()
        expect(self.page.locator('#detail-dialog')).to_be_visible()
        self.assertIn('运维管理系统', self.page.locator('.report-context').inner_text())
        self.assertIn(urls['sys-ops'], self.page.locator('#detail-dialog').inner_text())
        self.page.get_by_role('button', name='返回计划查询', exact=True).click()
        self.page.reload()
        expect(self.page.locator('#plan-system-filter')).to_have_value('sys-ops')
        self.assertEqual(self.request('/api/test_plans/'+plan['id']), plan)
        manual = self.round(plan)
        self.result(manual, 0, 'failed', '定位查询失败')
        self.result(manual, 1, 'blocked', '运维环境未就绪')
        self.page.reload()
        self.page.locator('#version-round').select_option(manual['id'])
        self.page.locator('#plan-system-filter').select_option('sys-location')
        self.page.get_by_role('button', name='勾选失败及阻塞', exact=True).click()
        expect(self.page.locator('#plan-system-filter')).to_have_value('all')
        self.assertEqual(set(self.page.locator('[name="plan-execution-case"]:checked').evaluate_all('(items)=>items.map(i=>i.value)')), {c['id'] for c in cases})

    def test_plan_ui_still_executes_only_selected_cases(self):
        from playwright.sync_api import expect
        project, release, _, cases = self.fixture()
        case = cases[0]
        self.request('/api/functional_cases/' + case['id'] + '/automation', {
            'case_revision': case['revision'], 'base_url': release['target_urls']['sys-location'],
            'steps': demo_steps(), 'timeout_ms': 1000}, 'PUT')
        plan = self.plan(release, cases)
        self.open_plan(project, release, plan)
        self.page.locator('#plan-test-filter').select_option('new')
        self.page.locator('#plan-execution-all').check()
        self.page.locator('[data-version="automate-selected"]').click()
        expect(self.page.locator('.plan-execution-preview p')).to_have_count(1)
        self.page.get_by_role('button', name='开始自动执行', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()
        expect(self.page.get_by_role('button', name='用例报告', exact=True)).to_have_count(1, timeout=20000)
        self.page.wait_for_function("document.querySelector('.plan-round-panel .badge')?.textContent==='通过'", timeout=30000)
        rounds = [r for r in self.request('/api/test_rounds') if r['plan_id'] == plan['id']]
        self.assertEqual(len(rounds), 1)
        self.assertEqual(rounds[0]['case_ids'], [case['id']])
        self.assertEqual(rounds[0]['status'], 'passed')
        self.page.locator('#plan-test-filter').select_option('all')
        self.assertIn('本轮未选', self.page.locator('#page-content').inner_text())
        self.assertEqual(self.request('/api/test_plans/' + plan['id']), plan)

    def imported_case(self, system_id, name, module):
        case = self.request('/api/functional_cases/import', {
            'system_id': system_id, 'filename': '计划交互.csv',
            'rows': [{'row': 2, 'fields': {'用例标题': self.id()+name, '测试模块': module,
                '操作步骤': '打开列表', '预期结果': '显示本系统数据'}}]}, expected=201)['cases'][0]
        return self.review([case])['cases'][0]

    def configure_case(self, case):
        return self.request('/api/functional_cases/'+case['id']+'/automation', {
            'case_revision': case['revision'], 'base_url': '', 'timeout_ms': 1000,
            'steps': [{'name': '检查登录页面', 'action': 'assert_visible', 'selector': '#login-form'}]}, 'PUT')

    def test_picker_filters_preserve_selection_and_show_stale_config(self):
        from playwright.sync_api import expect
        cases = [self.imported_case('sys-location', '待核对', '设备'),
                 self.imported_case('sys-location', '未配置', '设备'),
                 self.imported_case('sys-ops', '已配置', '告警')]
        self.configure_case(cases[0])
        self.configure_case(cases[2])
        revised = self.request('/api/functional_cases/'+cases[0]['id'], self.edit(cases[0], name=cases[0]['name']+'修订'), 'PUT')
        cases[0] = self.review([revised])['cases'][0]
        project = self.request('/api/projects', {'name': self.id(), 'system_ids': ['sys-location', 'sys-ops']}, expected=201)
        release = self.request('/api/releases', {'name': 'V1', 'project_id': project['id']}, expected=201)
        self.page.goto(self.origin+'/#functional')
        expect(self.page.locator('tr').filter(has_text=cases[0]['name'])).to_contain_text('需重新核对')
        self.page.goto(self.origin+'/#versions')
        self.page.locator('#version-project').select_option(project['id'])
        self.page.locator('[data-version="open-release"][data-id="'+release['id']+'"]').click()
        self.page.get_by_role('button', name='新建测试计划', exact=True).click()
        picker = self.page.locator('#plan-case-picker')
        for case, status in zip(cases, ['需重新核对', '未配置', '已配置']):
            expect(picker.locator('.version-plan-choice').filter(has_text=case['name'])).to_contain_text('页面操作：'+status)
        self.page.locator('#plan-picker-system').select_option('sys-location')
        self.page.locator('#plan-picker-module').select_option('设备')
        expect(picker.locator('.version-plan-choice:visible')).to_have_count(2)
        self.page.locator('#version-select-all').check()
        self.page.locator('#plan-picker-system').select_option('sys-ops')
        self.page.locator('#plan-picker-module').select_option('告警')
        expect(self.page.locator('#plan-picker-count')).to_contain_text('已选 2 条（含筛选外 2 条）')
        self.page.locator('#version-select-all').check()
        expect(self.page.locator('#plan-picker-count')).to_contain_text('已选 3 条')
        self.page.locator('#plan-picker-search').fill('不存在的查询')
        expect(picker.locator('.version-plan-choice:visible')).to_have_count(0)
        expect(self.page.locator('#plan-picker-empty')).to_be_visible()
        expect(self.page.locator('#version-select-all')).to_be_disabled()
        self.page.get_by_role('button', name='清空已选', exact=True).click()
        expect(self.page.locator('#plan-picker-count')).to_contain_text('已选 0 条')
        self.page.locator('#plan-picker-search').fill('')
        self.page.locator('#version-select-all').check()
        self.page.locator('#plan-picker-system').select_option('sys-location')
        self.page.locator('#plan-picker-module').select_option('设备')
        self.page.locator('[name="case_ids"][value="'+cases[0]['id']+'"]').check()
        self.assertTrue(self.page.locator('#version-select-all').evaluate('(el)=>el.indeterminate'))
        expect(self.page.locator('#plan-picker-count')).to_contain_text('已选 2 条（含筛选外 1 条）')
        self.page.get_by_role('button', name='保存测试计划', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()
        plan = next(p for p in self.request('/api/test_plans') if p['project_id'] == project['id'])
        self.assertEqual({i['case_id'] for i in plan['items']}, {cases[0]['id'], cases[2]['id']})

    def test_plan_edits_script_then_reruns_with_history_unchanged(self):
        from playwright.sync_api import expect
        project, release, _, cases = self.fixture()
        original_script = self.configure_case(cases[0])
        plan = self.plan(release, cases)
        first = self.finish(self.round(plan, 'automated', 'new'))
        self.assertEqual(first['status'], 'passed')
        report_id = first['items'][0]['functional_run_id']
        original_report = self.request('/api/functional_runs/'+report_id)
        self.open_plan(project, release, plan)
        self.page.locator('#plan-test-filter').select_option('new')
        self.page.locator('#plan-execution-all').check()
        self.page.get_by_role('button', name='编辑页面操作', exact=True).click()
        self.page.locator('[name="auto-selector"]').fill('#not-present-after-edit')
        self.page.get_by_role('button', name='保存', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()
        expect(self.page.locator('#version-round')).to_have_value(first['id'])
        expect(self.page.locator('#plan-test-filter')).to_have_value('new')
        expect(self.page.locator('[name="plan-execution-case"]')).to_be_checked()
        self.page.locator('[data-version="automate-selected"]').click()
        expect(self.page.locator('.plan-execution-preview p')).to_have_count(1)
        self.page.get_by_role('button', name='开始自动执行', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()
        self.page.wait_for_function("document.querySelector('.plan-round-panel .badge')?.textContent==='失败'", timeout=30000)
        rounds = [r for r in self.request('/api/test_rounds') if r['plan_id'] == plan['id']]
        self.assertEqual(len(rounds), 2)
        new_report = self.request('/api/functional_runs/'+rounds[1]['items'][0]['functional_run_id'])
        self.assertEqual(new_report['script_version'], original_script['version']+1)
        self.assertEqual(new_report['script_snapshot']['steps'][0]['selector'], '#not-present-after-edit')
        self.assertEqual(self.request('/api/functional_runs/'+report_id), original_report)
        self.assertEqual(self.request('/api/test_rounds/'+first['id']), first)
        self.assertEqual(self.request('/api/test_plans/'+plan['id']), plan)

    def test_result_filters_and_quick_selection_create_separate_round(self):
        from playwright.sync_api import expect
        project, release, _, cases = self.fixture()
        plan = self.plan(release, cases)
        first = self.round(plan)
        self.result(first, 0, 'failed', '查询异常')
        first = self.result(first, 1, 'blocked', '测试环境未就绪')
        self.open_plan(project, release, plan)
        self.page.locator('#plan-result-filter').select_option('failed')
        expect(self.page.locator('[name="plan-execution-case"]')).to_have_count(1)
        self.page.locator('#plan-execution-all').check()
        self.page.locator('#plan-result-filter').select_option('blocked')
        self.page.locator('#plan-execution-all').check()
        expect(self.page.locator('[data-version="automate-selected"]')).to_contain_text('（2）')
        self.assertEqual(self.page.locator('.version-stats strong').all_text_contents(), ['2', '0', '1', '1', '0', '0'])
        self.page.reload()
        expect(self.page.locator('#plan-result-filter')).to_have_value('blocked')
        self.page.get_by_role('button', name='勾选本轮失败', exact=True).click()
        expect(self.page.locator('#plan-result-filter')).to_have_value('all')
        expect(self.page.locator('[name="plan-execution-case"]:checked')).to_have_count(1)
        self.assertEqual(self.page.locator('[name="plan-execution-case"]:checked').input_value(), cases[0]['id'])
        self.page.get_by_role('button', name='勾选本轮阻塞', exact=True).click()
        self.assertEqual(self.page.locator('[name="plan-execution-case"]:checked').input_value(), cases[1]['id'])
        self.page.locator('#plan-test-filter').select_option('new')
        self.page.get_by_role('button', name='勾选失败及阻塞', exact=True).click()
        expect(self.page.locator('#plan-test-filter')).to_have_value('all')
        expect(self.page.locator('[name="plan-execution-case"]:checked')).to_have_count(2)
        self.page.get_by_role('button', name='手工执行所选', exact=True).click()
        expect(self.page.locator('.plan-execution-preview p')).to_have_count(2)
        self.page.get_by_role('button', name='开始手工测试', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()
        rounds = [r for r in self.request('/api/test_rounds') if r['plan_id'] == plan['id']]
        self.assertEqual(len(rounds), 2)
        self.assertEqual(set(rounds[1]['case_ids']), {c['id'] for c in cases})
        self.assertTrue(all(i['status'] == 'pending' for i in rounds[1]['items']))
        expect(self.page.locator('#plan-result-filter')).to_have_value('all')
        self.assertEqual(self.request('/api/test_rounds/'+first['id']), first)

    def test_service_version_mismatch_allows_queries_but_prevents_writes(self):
        from playwright.sync_api import expect
        before = self.request('/api/bootstrap')
        for version in [None, 'older-api']:
            def old_bootstrap(route):
                response = route.fetch()
                headers = {key: value for key, value in response.headers.items() if key.lower() != 'x-yanzhi-api-version'}
                if version:
                    headers['X-Yanzhi-API-Version'] = version
                route.fulfill(response=response, headers=headers)
            self.page.route('**/api/bootstrap', old_bootstrap)
            self.page.goto(self.origin+'/#versions')
            expect(self.page.locator('#service-banner')).to_be_visible()
            expect(self.page.locator('#connection-label')).to_have_text('服务需要更新')
            self.page.get_by_role('button', name='新建项目', exact=True).click()
            expect(self.page.locator('#workflow-dialog')).to_have_count(0)
            result = self.page.evaluate("async()=>{try{await api('/api/projects',{name:'不得保存',system_ids:['sys-location']});return 'saved';}catch(error){return error.message;}}")
            self.assertIn('暂时只可查询', result)
            self.assertEqual(self.request('/api/bootstrap'), before)
            self.page.unroute('**/api/bootstrap', old_bootstrap)
        self.page.get_by_role('button', name='刷新工作台数据', exact=True).click()
        expect(self.page.locator('#service-banner')).not_to_be_visible()
        expect(self.page.locator('#connection-label')).to_have_text('本地服务已连接')
        self.page.get_by_role('button', name='新建项目', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).to_be_visible()

    def test_workspace_pages_and_requirement_save_are_operable(self):
        from playwright.sync_api import expect
        before = self.request('/api/requirements')
        self.page.goto(self.origin)
        expect(self.page.locator('#page-content h1')).to_have_text('测试工作台')
        self.assertTrue(self.page.url.endswith('#workspace'))
        self.assertEqual(self.page.locator('[data-workspace-page]').count(), 5)
        self.assertEqual(self.page.locator('#navigation .nav-item').count(), 5)
        for route, title in [('versions', '项目与版本'), ('requirements', '需求中心'), ('reviews', '用例审核'),
                             ('functional', '功能用例库'), ('systems', '系统管理')]:
            self.page.locator('[data-workspace-page="'+route+'"]').click()
            expect(self.page.locator('#page-content h1')).to_have_text(title)
            self.page.get_by_role('link', name='返回工作台首页', exact=True).click()
        self.page.get_by_role('button', name='录入新需求', exact=True).click()
        self.page.locator('[name="name"]').fill('从首页保存的实际需求')
        self.page.locator('[name="system_id"]').select_option('sys-location')
        self.page.locator('[name="module"]').fill('首页操作')
        self.page.locator('[name="content"]').fill('查询设备名称，显示符合关键词的设备。')
        self.page.get_by_role('button', name='保存', exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()
        self.page.reload()
        expect(self.page.locator('#page-content h1')).to_have_text('测试工作台')
        self.page.locator('[data-workspace-page="requirements"]').click()
        expect(self.page.locator('tr').filter(has_text='从首页保存的实际需求')).to_have_count(1)
        self.assertEqual(len(self.request('/api/requirements')), len(before)+1)
        self.page.get_by_role('link', name='返回工作台首页', exact=True).click()
        self.page.get_by_role('button', name='导入已有用例', exact=True).click()
        expect(self.page.locator('#page-content h1')).to_have_text('导入用例')

    def test_workspace_plan_entry_restores_project_and_guide_navigation(self):
        from playwright.sync_api import expect
        first_project, first_release, _, first_cases = self.fixture()
        first_plan = self.plan(first_release, first_cases)
        second_project, second_release, _, second_cases = self.fixture()
        second_plan = self.plan(second_release, second_cases)
        self.open_plan(first_project, first_release, first_plan)
        self.page.get_by_role('link', name='返回工作台首页', exact=True).click()
        self.page.locator('[data-version="open-plan"][data-id="'+second_plan['id']+'"]').click()
        expect(self.page.locator('#page-content h1')).to_have_text(second_plan['name'])
        self.page.get_by_role('button', name='返回版本', exact=True).click()
        expect(self.page.locator('[data-version="new-plan"]')).to_have_attribute('data-id', second_release['id'])
        self.page.get_by_role('button', name='返回项目', exact=True).click()
        expect(self.page.locator('#version-project')).to_have_value(second_project['id'])
        self.page.get_by_role('link', name='返回工作台首页', exact=True).click()
        self.page.get_by_role('button', name='操作指引', exact=True).click()
        expect(self.page.locator('#detail-dialog')).to_be_visible()
        self.page.get_by_role('button', name='进入系统管理', exact=True).click()
        expect(self.page.locator('#detail-dialog')).not_to_be_visible()
        expect(self.page.locator('#page-content h1')).to_have_text('系统管理')
        self.page.get_by_role('link', name='返回工作台首页', exact=True).click()
        self.page.set_viewport_size({'width': 390, 'height': 844})
        self.assertLessEqual(self.page.evaluate('document.documentElement.scrollWidth'), 390)
        expect(self.page.locator('[data-workspace-page="systems"]')).to_be_visible()


if __name__ == '__main__':
    unittest.main()
