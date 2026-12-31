"""从空库实际新增、编辑、删除的浏览器操作；不写入原库。"""
import importlib.util
import tempfile
import threading
import unittest
from pathlib import Path

import test_review_workflow as helpers
from server import build_server


@unittest.skipUnless(importlib.util.find_spec('playwright'), '需要 Playwright')
class RecordManagementUITests(unittest.TestCase):
    request = helpers.ReviewWorkflowTests.request

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(channel='msedge', headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = build_server(port=0, db_path=Path(self.temp.name) / 'empty.db')
        self.origin = self.server.platform.origin
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.context = self.browser.new_context(viewport={'width': 1440, 'height': 1080}, locale='zh-CN')
        self.page = self.context.new_page()
        self.errors = []
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.page.goto(self.origin)
        self.page.locator('[data-workspace-page="systems"]').wait_for()

    def tearDown(self):
        self.context.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()
        self.assertEqual(self.errors, [])

    def save(self, label='保存'):
        from playwright.sync_api import expect
        self.page.locator('#workflow-dialog').get_by_role('button', name=label, exact=True).click()
        expect(self.page.locator('#workflow-dialog')).not_to_be_visible()

    def remove(self, collection, record_id):
        self.page.locator(f'[data-delete="{collection}"][data-id="{record_id}"]').click()
        self.save('确认删除')

    def test_full_create_edit_delete_workflow_from_empty_database(self):
        from playwright.sync_api import expect
        page = self.page
        page.get_by_role('link', name='先新增系统', exact=True).click()
        page.get_by_role('button', name='新增系统', exact=True).click()
        page.locator('[name="name"]').fill('业务系统')
        self.save()
        system = self.request('/api/systems')[0]
        page.locator('[data-wf="edit-system"]').click()
        page.locator('[name="name"]').fill('业务系统新版')
        self.save()
        page.get_by_role('link', name='返回工作台首页', exact=True).click()
        page.get_by_role('button', name='录入新需求', exact=True).click()
        page.locator('[name="name"]').fill('查询需求')
        page.locator('[name="module"]').fill('列表查询')
        page.locator('[name="content"]').fill('按名称查询，显示匹配结果。')
        self.save()
        req = self.request('/api/requirements')[0]
        page.locator('[data-workspace-page="requirements"]').click()
        page.locator('[data-wf="edit-requirement"]').click()
        page.locator('[name="name"]').fill('查询需求新版')
        self.save()
        page.locator('[data-wf="generate"]').click()
        self.save('生成待审核用例')
        expect(page.locator('#page-content h1')).to_have_text('用例审核')
        expect(page.locator('[data-delete="functional_cases"]')).to_have_count(1)
        page.locator('[data-rw="approve"]').click()
        expect(page.locator('.review-finished')).to_be_visible()
        case = self.request('/api/functional_cases')[0]
        page.locator('#navigation a[href="#functional"]').click()
        page.locator('[data-wf="edit-functional"]').click()
        page.locator('[name="name"]').fill('已修改的用例')
        self.save('保存并提交待审')
        page.locator('#navigation a[href="#reviews"]').click()
        page.locator('[data-rw="approve"]').click()
        expect(page.locator('.review-finished')).to_be_visible()
        page.locator('#navigation a[href="#versions"]').click()
        page.get_by_role('button', name='新建项目', exact=True).click()
        page.locator('[name="name"]').fill('项目A')
        page.locator('[name="system_ids"]').check()
        self.save()
        project = self.request('/api/projects')[0]
        page.locator('[data-version="edit-project"]').click()
        page.locator('[name="name"]').fill('项目A新版')
        self.save()
        page.locator('[data-version="new-release"]').click()
        page.locator('[name="name"]').fill('V1')
        page.locator('[name="requirement_ids"]').check()
        self.save()
        release = self.request('/api/releases')[0]
        page.get_by_role('button', name='编辑版本', exact=True).click()
        page.locator('[name="name"]').fill('V1.1')
        self.save()
        page.locator('[data-version="new-plan"]').click()
        page.locator('[name="case_ids"]').check()
        self.save('保存测试计划')
        plan = self.request('/api/test_plans')[0]
        page.locator('[data-version="edit-plan"]').click()
        expect(page.locator('[name="case_ids"]')).to_be_checked()
        page.locator('[name="name"]').fill('修改后的计划')
        self.save('保存测试计划')
        expect(page.locator('#page-content h1')).to_have_text('修改后的计划')
        page.locator('#plan-execution-all').check()
        page.locator('[data-version="manual-selected"]').click()
        self.save('开始手工测试')
        page.locator('[data-version="manual-result"]').click()
        page.locator('[name="note"]').fill('手工验证通过')
        self.save()
        page.locator('[data-version="edit-plan"]').click()
        expect(page.locator('[name="case_ids"]')).to_have_count(0)
        page.locator('[name="owner"]').fill('负责人B')
        self.save()
        page.locator('[data-delete="test_plans"]').click()
        expect(page.locator('#workflow-dialog')).to_contain_text('1 条执行轮次')
        page.get_by_role('button', name='取消', exact=True).click()
        self.assertEqual(len(self.request('/api/test_plans')), 1)
        self.remove('test_plans', plan['id'])
        expect(page.locator('#page-content h1')).to_have_text('V1.1')
        self.assertEqual(self.request('/api/test_rounds'), [])
        self.remove('releases', release['id'])
        expect(page.locator('#page-content h1')).to_have_text('项目与版本')
        self.remove('projects', project['id'])
        page.locator('#navigation a[href="#functional"]').click()
        self.remove('functional_cases', case['id'])
        page.locator('#navigation a[href="#requirements"]').click()
        self.remove('requirements', req['id'])
        page.locator('#navigation a[href="#systems"]').click()
        self.remove('systems', system['id'])
        page.reload()
        self.assertTrue(all(not records for records in self.request('/api/bootstrap').values()))

    def test_blocked_delete_and_changed_confirmation_keep_data(self):
        from playwright.sync_api import expect
        system = self.request('/api/systems', {'name': '关联系统'}, expected=201)
        req = self.request('/api/requirements', {'name': '关联需求', 'system_id': system['id'], 'module': '列表', 'content': '打开，显示'}, expected=201)
        page = self.page
        page.goto(self.origin + '/#systems')
        page.reload()
        page.locator('[data-delete="systems"]').click()
        expect(page.locator('#detail-dialog')).to_be_visible()
        expect(page.locator('#detail-dialog')).to_contain_text('关联需求')
        expect(page.locator('#detail-dialog')).to_contain_text('请先删除关联需求')
        expect(page.get_by_role('button', name='确认删除', exact=True)).to_have_count(0)
        page.get_by_role('button', name='关闭详情', exact=True).click()
        preview = self.request('/api/requirements/' + req['id'] + '/deletion-preview')
        self.request('/api/requirements/' + req['id'], {'confirmation_token': preview['confirmation_token']}, 'DELETE')
        page.reload()
        page.locator('[data-delete="systems"]').click()
        self.request('/api/systems/' + system['id'], {'name': '确认时已改名'}, 'PUT')
        page.get_by_role('button', name='确认删除', exact=True).click()
        expect(page.locator('#workflow-error')).to_contain_text('删除范围或内容已变化')
        self.assertEqual(self.request('/api/systems/' + system['id'])['name'], '确认时已改名')

    def test_generation_preview_cancel_selection_and_feature_edit(self):
        from playwright.sync_api import expect
        page = self.page
        system = self.request('/api/systems', {'name': '预览系统'}, expected=201)
        req = self.request('/api/requirements', {'name': '设备查询', 'system_id': system['id'], 'module': '列表',
            'content': '按名称查询，显示匹配设备。\n无匹配设备时，列表显示空结果。'}, expected=201)
        page.goto(self.origin+'/#requirements')
        page.reload()
        page.locator('[data-wf="generate"]').click()
        expect(page.locator('.generation-candidate')).to_have_count(2)
        page.locator('#workflow-dialog').get_by_role('button', name='取消', exact=True).click()
        self.assertEqual(self.request('/api/functional_cases'), [])
        page.locator('[data-wf="generate"]').click()
        page.locator('[name="generation-feature-0"]').fill('设备检索')
        page.locator('[name="generation-name-0"]').fill('设备检索｜名称匹配｜显示目标设备')
        page.locator('[name="generation-selected"]').nth(1).uncheck()
        self.save('生成待审核用例')
        expect(page.locator('#page-content h1')).to_have_text('用例审核')
        expect(page.locator('[data-review-field="feature_point"]')).to_have_value('设备检索')
        self.assertEqual(len(self.request('/api/functional_cases')), 1)
        page.locator('[data-review-field="feature_point"]').fill('设备查询功能')
        page.locator('[data-rw="save"]').click()
        expect(page.locator('#review-dirty-state')).to_have_text('内容已保存')
        self.assertEqual(self.request('/api/functional_cases')[0]['feature_point'], '设备查询功能')

    def test_batch_delete_filter_cancel_dirty_guard_and_all_statuses(self):
        from playwright.sync_api import expect
        page = self.page
        system = self.request('/api/systems', {'name': '批量系统'}, expected=201)
        req = self.request('/api/requirements', {'name': '批量需求', 'system_id': system['id'], 'module': '列表',
            'content': '查询甲，显示甲结果。\n查询乙，显示乙结果。\n查询丙，显示丙结果。'}, expected=201)
        cases = self.request('/api/requirements/'+req['id']+'/generate', {'version': 1}, expected=201)['cases']
        self.request('/api/reviews', {'items': [{'id': cases[2]['id'], 'revision': 1}], 'decision': 'approved', 'reviewer': 'boss', 'comment': ''})
        page.goto(self.origin+'/#reviews')
        page.reload()
        expect(page.locator('[name="review-selected"]')).to_have_count(2)
        page.locator('#review-select-all').check()
        page.locator('[data-rw="select"]').nth(1).click()
        expect(page.locator('[name="review-selected"]:checked')).to_have_count(2)
        page.locator('[data-review-field="name"]').fill('未保存的标题')
        page.locator('[data-wf="batch-delete"]').click()
        expect(page.locator('#workflow-dialog')).to_have_count(0)
        expect(page.locator('#toast-region')).to_contain_text('请先保存当前修改')
        page.locator('[data-rw="save"]').click()
        expect(page.locator('#review-dirty-state')).to_have_text('内容已保存')
        page.locator('[data-wf="batch-delete"]').click()
        expect(page.locator('#workflow-dialog h2')).to_have_text('批量删除 2 条用例')
        page.locator('#workflow-dialog').get_by_role('button', name='取消', exact=True).click()
        self.assertEqual(len(self.request('/api/functional_cases')), 3)
        page.locator('[data-wf="filter"][data-id="approved"]').click()
        expect(page.locator('[name="review-selected"]:checked')).to_have_count(0)
        page.locator('#review-select-all').check()
        page.locator('[data-wf="batch-delete"]').click()
        self.save('确认批量删除')
        self.assertEqual(len(self.request('/api/functional_cases')), 2)
        page.locator('[data-wf="filter"][data-id="pending"]').click()
        page.locator('#search').fill('查询甲')
        expect(page.locator('[name="review-selected"]')).to_have_count(1)
        page.locator('#review-select-all').check()
        page.locator('[data-wf="batch-delete"]').click()
        self.save('确认批量删除')
        remaining = self.request('/api/functional_cases')
        self.assertEqual([c['id'] for c in remaining], [cases[1]['id']])

    def test_empty_pages_offer_system_setup(self):
        from playwright.sync_api import expect
        page = self.page
        page.get_by_role('button', name='录入新需求', exact=True).click()
        expect(page.locator('#detail-dialog')).to_contain_text('请先新增系统')
        page.get_by_role('button', name='进入系统管理', exact=True).click()
        expect(page.locator('#page-content h1')).to_have_text('系统管理')
        page.get_by_role('link', name='返回工作台首页', exact=True).click()
        page.get_by_role('button', name='导入已有用例', exact=True).click()
        expect(page.locator('#page-content')).to_contain_text('先准备所属系统')
        page.locator('#navigation a[href="#versions"]').click()
        page.get_by_role('button', name='新建项目', exact=True).click()
        expect(page.locator('#detail-dialog')).to_contain_text('请先新增系统')
        page.get_by_role('button', name='关闭详情', exact=True).click()
        page.set_viewport_size({'width': 390, 'height': 844})
        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'), 390)


if __name__ == '__main__':
    unittest.main()
