"""功能点预览、真实表格需求和批量删除的回归验证，全部使用隔离数据库。"""
import unittest
from pathlib import Path

import test_review_workflow as helpers
import test_versions as versions


class FeatureGenerationTests(unittest.TestCase):
    setUpClass = classmethod(helpers.ReviewWorkflowTests.setUpClass.__func__)
    tearDownClass = classmethod(helpers.ReviewWorkflowTests.tearDownClass.__func__)
    request = helpers.ReviewWorkflowTests.request
    draft = helpers.ReviewWorkflowTests.draft
    review = helpers.ReviewWorkflowTests.review
    edit = helpers.ReviewWorkflowTests.edit
    fixture = versions.VersionTests.fixture
    plan = versions.VersionTests.plan

    def analysis(self, req):
        return self.request(f'/api/requirements/{req["id"]}/analysis', {'version': req['version']})

    def batch_preview(self, cases):
        return self.request('/api/functional_cases/batch-deletion-preview', {'ids': [c['id'] for c in cases]})

    def batch_delete(self, cases, preview, expected=200):
        return self.request('/api/functional_cases/batch-delete', {'ids': [c['id'] for c in cases],
                            'confirmation_token': preview['confirmation_token']}, expected=expected)

    def test_real_requirement_extracts_features_not_headers(self):
        req = self.request('/api/requirements', {'name': '人脸机在线升级', 'system_id': 'sys-location', 'module': '升级',
            'content': (Path(__file__).parent / 'fixtures' / 'face-upgrade.txt').read_text(encoding='utf-8')}, expected=201)
        before = self.request('/api/functional_cases')
        analysis = self.analysis(req)
        self.assertEqual(before, self.request('/api/functional_cases'))
        candidates = analysis['candidates']
        titles = [c['name'] for c in candidates]
        self.assertEqual(len(titles), len(set(titles)))
        self.assertTrue(all(c['feature_point'] and '｜' in c['name'] for c in candidates))
        self.assertTrue(any('按人脸机IP模糊查询' in t for t in titles))
        self.assertTrue(any('文件名不符合要求' in t for t in titles))
        self.assertTrue(any('程序版本留空' in t for t in titles))
        self.assertTrue(any('备注留空' in t and '选填' in t for t in titles))
        self.assertTrue(any('禁止删除' in t and '正在被升级任务使用' in t for t in titles))
        self.assertTrue(any(c['scenario'] == '查看已发布列表' for c in candidates))
        self.assertTrue(any('1.7.0' in c['test_data'] for c in candidates))
        self.assertTrue(any('FaceUI' in c['test_data'] for c in candidates))
        self.assertFalse(any(t.startswith('规则') or '\t' in t for t in titles))
        self.assertFalse(any(c['source_excerpt'].strip() in {'筛选项\t功能描述', '字段\t功能描述', '字段\t是否必填\t功能描述'} for c in candidates))
        self.assertTrue(any('读取版本' == c['feature_point'] and c['needs_confirmation'] for c in candidates))
        self.assertTrue(any(c['scenario'] == '查看列表字段' and '设备回执' in c['steps'][0]['expected'] for c in candidates))

    def test_preview_selection_edits_version_guard_and_legacy_case_edit(self):
        req, old = self.draft()
        candidate = self.analysis(req)['candidates'][0]
        body = {'version': req['version'], 'items': [{'candidate_id': candidate['candidate_id'], 'feature_point': '设备检索', 'name': '设备检索｜有效关键词｜显示匹配设备'}]}
        generated = self.request(f'/api/requirements/{req["id"]}/generate', body, expected=201)['cases']
        self.assertEqual(len(generated), 1)
        c = generated[0]
        self.assertEqual(c['feature_point'], '设备检索')
        self.assertEqual(c['source_excerpt'], candidate['source_excerpt'])
        self.assertEqual(c['actual_result'], '')
        self.assertEqual(c['review_status'], 'pending')
        self.assertEqual(self.request('/api/functional_cases/'+old[0]['id']), old[0])
        approved = self.review([c])['cases'][0]
        edited = self.request('/api/functional_cases/'+c['id'], self.edit(approved, feature_point='关键词查询'), 'PUT')
        self.assertEqual(edited['feature_point'], '关键词查询')
        self.assertEqual(edited['review_status'], 'pending')
        self.request('/api/requirements/'+req['id'], {**req, 'content': req['content']+'\n查询失败时，显示异常信息。'}, 'PUT')
        self.request(f'/api/requirements/{req["id"]}/generate', body, expected=400)

    def test_generation_rejects_invalid_selections_without_writes(self):
        req, _ = self.draft()
        c = self.analysis(req)['candidates'][0]
        item = {k: c[k] for k in ('candidate_id', 'feature_point', 'name')}
        before = self.request('/api/functional_cases')
        for items in ([], [item, item], [{**item, 'candidate_id': 'missing'}], [{**item, 'name': ''}], [{**item, 'feature_point': []}]):
            self.request(f'/api/requirements/{req["id"]}/generate', {'version': req['version'], 'items': items}, expected=400)
            self.assertEqual(before, self.request('/api/functional_cases'))

    def test_batch_delete_mixed_review_states_and_preserve_unselected(self):
        _, cases = self.draft()
        self.review(cases[:1])
        self.review(cases[1:], 'rejected', '待修改')
        _, unselected = self.draft()
        preview = self.batch_preview(cases)
        self.assertTrue(preview['can_delete'])
        self.assertEqual(preview['counts']['functional_cases'], 2)
        self.batch_delete(cases, preview)
        for c in cases:
            self.request('/api/functional_cases/'+c['id'], expected=400)
        self.assertEqual(self.request('/api/functional_cases/'+unselected[0]['id']), unselected[0])

    def test_batch_delete_atomic_blocker_and_stale_confirmation(self):
        _, release, _, cases = self.fixture()
        self.plan(release, cases[:1])
        preview = self.batch_preview(cases)
        self.assertFalse(preview['can_delete'])
        before = self.request('/api/bootstrap')
        self.batch_delete(cases, preview, expected=400)
        self.assertEqual(before, self.request('/api/bootstrap'))
        _, free = self.draft()
        preview = self.batch_preview(free)
        self.request('/api/functional_cases/'+free[1]['id'], self.edit(free[1], name='内容已更新'), 'PUT')
        self.batch_delete(free, preview, expected=400)
        self.assertEqual(self.request('/api/functional_cases/'+free[0]['id']), free[0])

    def test_batch_delete_invalid_ids_and_new_association(self):
        _, release, _, cases = self.fixture()
        before = self.request('/api/bootstrap')
        for ids in ([], [cases[0]['id']]*2, [None], [['bad']], ['not-found'], 'bad'):
            self.request('/api/functional_cases/batch-deletion-preview', {'ids': ids}, expected=400)
        self.assertEqual(before, self.request('/api/bootstrap'))
        preview = self.batch_preview(cases)
        self.plan(release, cases[:1])
        self.batch_delete(cases, preview, expected=400)
        self.assertEqual(self.request('/api/functional_cases/'+cases[1]['id']), cases[1])

    def test_batch_delete_checks_execution_and_removes_owned_evidence_only(self):
        import threading
        _, cases = self.draft()
        platform = self.server.platform
        platform.evidence_root.mkdir(exist_ok=True)
        run_id = 'run-' + cases[0]['id']
        other_id = 'run-' + cases[1]['id']
        for c, rid in zip(cases, [run_id, other_id]):
            platform.save('functional_runs', {'id': rid, 'case_id': c['id'], 'status': 'passed', 'system_id': c['system_id']})
            (platform.evidence_root / (rid+'.png')).write_bytes(b'owned evidence')
        platform.save('ui_scripts', {'id': 'script-'+cases[0]['id'], 'case_id': cases[0]['id']})
        preview = self.batch_preview(cases[:1])
        self.assertEqual(preview['counts'], {'functional_cases': 1, 'ui_scripts': 1, 'functional_runs': 1})
        platform.ui_cancellations[run_id] = threading.Event()
        try:
            self.assertFalse(self.batch_preview(cases[:1])['can_delete'])
            self.batch_delete(cases[:1], preview, expected=400)
            self.assertTrue((platform.evidence_root / (run_id+'.png')).exists())
        finally:
            platform.ui_cancellations.pop(run_id)
        self.batch_delete(cases[:1], self.batch_preview(cases[:1]))
        self.assertFalse((platform.evidence_root / (run_id+'.png')).exists())
        self.assertTrue((platform.evidence_root / (other_id+'.png')).exists())
        self.assertEqual(platform.list('ui_scripts'), [])
        self.batch_delete(cases[1:], self.batch_preview(cases[1:]))
