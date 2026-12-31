"""验证导入预览、事务、文件解析和必须人工审核的业务边界。"""
import base64
import csv
import io
import unittest
from urllib.request import urlopen

import test_review_workflow as helpers
from case_import import HEADERS, SAMPLE, template_bytes


class CaseImportTests(unittest.TestCase):
    setUpClass = classmethod(helpers.ReviewWorkflowTests.setUpClass.__func__)
    tearDownClass = classmethod(helpers.ReviewWorkflowTests.tearDownClass.__func__)
    request = helpers.ReviewWorkflowTests.request
    draft = helpers.ReviewWorkflowTests.draft
    review = helpers.ReviewWorkflowTests.review
    edit = helpers.ReviewWorkflowTests.edit

    def payload(self, rows=None, headers=None, encoding='utf-8-sig'):
        requirement, _ = self.draft()
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerows([headers or HEADERS, *(rows if rows is not None else [SAMPLE])])
        return {'requirement_id': requirement['id'], 'requirement_version': requirement['version'],
                'filename': '功能用例.csv', 'file_base64': base64.b64encode(stream.getvalue().encode(encoding)).decode()}

    def imported(self, payload, commit=False, expected=200):
        return self.request('/api/functional_cases/import' + ('' if commit else '/preview'), payload, expected=expected)

    def test_preview_does_not_save_and_csv_import_needs_review(self):
        payload = self.payload()
        before = len(self.request('/api/functional_cases'))
        preview = self.imported(payload)
        self.assertTrue(preview['can_import'])
        self.assertEqual(preview['valid_count'], 1)
        self.assertEqual(len(self.request('/api/functional_cases')), before)
        result = self.imported(payload, True, 201)
        case = result['cases'][0]
        self.assertEqual(case['review_status'], 'pending')
        self.assertEqual(case['system_id'], 'sys-location')
        self.assertEqual(case['requirement_id'], payload['requirement_id'])
        self.assertEqual(case['review_history'], [])
        self.assertEqual(case['steps'][1]['expected'], SAMPLE[-1].splitlines()[1])
        self.assertEqual(case['actual_result'], '')
        self.assertEqual(case['import_filename'], '功能用例.csv')
        self.assertEqual(case['import_row'], 2)
        self.assertEqual(case['import_batch_id'], result['batch_id'])
        self.assertFalse(any(c['id'] == case['id'] for c in self.request('/api/functional_cases') if c['review_status'] == 'approved'))
        self.request('/api/functional_cases/' + case['id'] + '/execute', {'case_revision': 1, 'script_version': 1}, expected=400)
        approved = self.review([case])['cases'][0]
        self.assertEqual(approved['review_status'], 'approved')
        edited = self.request('/api/functional_cases/' + case['id'], self.edit(approved, name='导入后修订'), 'PUT')
        self.assertEqual(edited['review_status'], 'pending')
        self.assertEqual(edited['import_batch_id'], result['batch_id'])

    def test_rejected_import_can_edit_then_review(self):
        case = self.imported(self.payload(), True, 201)['cases'][0]
        rejected = self.review([case], 'rejected', '补充数据')['cases'][0]
        self.assertEqual(rejected['review_status'], 'rejected')
        edited = self.request('/api/functional_cases/' + case['id'], self.edit(rejected, test_data='具体数据'), 'PUT')
        self.assertEqual(edited['review_status'], 'pending')
        self.assertEqual(self.review([edited])['cases'][0]['review_status'], 'approved')

    def test_invalid_row_prevents_entire_batch_and_reports_row_number(self):
        bad = list(SAMPLE)
        bad[2] = 'P9'
        payload = self.payload([SAMPLE, bad])
        before = len(self.request('/api/functional_cases'))
        preview = self.imported(payload)
        self.assertFalse(preview['can_import'])
        self.assertEqual(preview['valid_count'], 1)
        self.assertEqual(preview['errors'][0]['row'], 3)
        self.imported(payload, True, 400)
        self.assertEqual(len(self.request('/api/functional_cases')), before)

    def test_duplicate_in_file_and_repeated_submission_cannot_create_extra_cases(self):
        duplicate = self.payload([SAMPLE, SAMPLE])
        self.assertIn('重复', self.imported(duplicate)['errors'][0]['message'])
        self.imported(duplicate, True, 400)
        payload = self.payload()
        self.imported(payload, True, 201)
        count = len(self.request('/api/functional_cases'))
        self.imported(payload, True, 400)
        self.assertEqual(len(self.request('/api/functional_cases')), count)

    def test_requirement_change_between_preview_and_submit_requires_new_preview(self):
        payload = self.payload()
        self.assertTrue(self.imported(payload)['can_import'])
        requirement = self.request('/api/requirements/' + payload['requirement_id'])
        self.request('/api/requirements/' + requirement['id'], {k: requirement[k] for k in ('name', 'system_id', 'module')} | {'content': '变更后的业务规则'}, 'PUT')
        self.imported(payload, True, 400)

    def test_xlsx_template_download_import_and_formula_rejection(self):
        payload = self.payload()
        for extension in ('xlsx', 'csv'):
            with urlopen(self.origin + '/api/functional_cases/import/template.' + extension) as response:
                raw = response.read()
                self.assertEqual(response.status, 200)
            preview_data = {**payload, 'filename': '模板.' + extension, 'file_base64': base64.b64encode(raw).decode()}
            self.assertTrue(self.imported(preview_data)['can_import'])
        preview_data['filename'] = '模板.xlsx'
        preview_data['file_base64'] = base64.b64encode(template_bytes('xlsx')).decode()
        self.assertEqual(self.imported(preview_data, True, 201)['count'], 1)
        from openpyxl import Workbook
        book = Workbook()
        book.active.append(HEADERS)
        row = list(SAMPLE)
        row[0] = '=1+1'
        book.active.append(row)
        stream = io.BytesIO()
        book.save(stream)
        book.close()
        self.imported({**payload, 'filename': '公式.xlsx', 'file_base64': base64.b64encode(stream.getvalue()).decode()}, expected=400)

    def test_minimal_columns_defaults_encoding_and_multistep_validation(self):
        payload = self.payload([['中文用例', '第一步\n第二步', '第一个结果\n第二个结果']], ['用例标题', '操作步骤', '预期结果'], 'gb18030')
        case = self.imported(payload, True, 201)['cases'][0]
        self.assertEqual(case['name'], '中文用例')
        self.assertEqual(case['priority'], 'P1')
        self.assertEqual(case['module'], '设备管理')
        self.assertEqual(len(case['steps']), 2)
        bad = self.payload([['错误用例', '第一步\n第二步', '单个结果']], ['用例标题', '操作步骤', '预期结果'])
        self.assertIn('逐行对应', self.imported(bad)['errors'][0]['message'])
        self.imported(bad, True, 400)

    def test_untrusted_columns_bad_files_and_size_limits(self):
        data = self.payload([SAMPLE + ['approved']], HEADERS + ['审核状态'])
        self.imported(data, True, 400)
        payload = self.payload()
        for extra in ({'filename': '旧格式.xls'}, {'file_base64': '%%%'}, {'file_base64': ''},
                      {'file_base64': base64.b64encode(b'x' * (1024 * 1024 + 1)).decode()},
                      {'filename': '损坏.xlsx', 'file_base64': base64.b64encode(b'bad zip').decode()}):
            self.imported({**payload, **extra}, expected=400)
        excessive = self.payload([[f'用例{i}', '操作', '预期'] for i in range(201)], ['用例标题', '操作步骤', '预期结果'])
        self.imported(excessive, True, 400)
        # 请求中的审核/执行字段不参与导入，服务始终生成待审记录。
        result = self.imported({**payload, 'review_status': 'approved', 'conclusion': '通过'}, True, 201)
        self.assertEqual(result['cases'][0]['review_status'], 'pending')
        self.assertEqual(result['cases'][0]['conclusion'], '')

    def editable_payload(self, **extra):
        return {'system_id': 'sys-location', 'filename': '已有用例.xlsx',
                'rows': [{'row': 2, 'fields': dict(zip(HEADERS, SAMPLE))}], **extra}

    def test_unlinked_import_review_and_later_link_revokes_approval(self):
        payload = self.editable_payload()
        case = self.imported(payload, True, 201)['cases'][0]
        self.assertEqual(case['requirement_id'], '')
        self.assertIsNone(case['requirement_version'])
        approved = self.review([case])['cases'][0]
        requirement, _ = self.draft()
        edited = self.request('/api/functional_cases/' + case['id'], self.edit(approved, requirement_id=requirement['id']), 'PUT')
        self.assertEqual(edited['requirement_id'], requirement['id'])
        self.assertEqual(edited['review_status'], 'pending')
        self.assertEqual(edited['revision'], 2)
        self.assertEqual(len(edited['review_history']), 1)
        self.review([edited])

    def test_parse_aliases_and_preserve_unrecognized_columns_for_manual_mapping(self):
        payload = self.payload([['现有用例', '打开页面', '显示列表', 'approved', '备注']], ['用例名称', '测试步骤', '期望结果', '审核状态', '任意备注'])
        result = self.request('/api/functional_cases/import/parse', payload)
        self.assertEqual(result['mapping']['用例标题'], '0')
        self.assertEqual(result['mapping']['操作步骤'], '1')
        self.assertEqual(result['mapping']['预期结果'], '2')
        self.assertNotIn('3', result['mapping'].values())
        self.assertEqual(result['rows'][0]['values'][-1], '备注')
        self.assertEqual(len(result['columns']), 5)

    def test_table_edit_correction_and_empty_optional_fields(self):
        payload = self.editable_payload()
        payload['rows'][0]['fields'].update({'操作步骤': '打开页面\n点击查询', '预期结果': '只有一个预期'})
        preview = self.imported(payload)
        self.assertFalse(preview['can_import'])
        self.assertEqual(preview['preview'][0]['fields']['操作步骤'], '打开页面\n点击查询')
        payload['rows'][0]['fields'] = {'用例标题': '表格修正后的用例', '操作步骤': '打开页面\n点击查询', '预期结果': '页面出现\n结果出现'}
        self.assertTrue(self.imported(payload)['can_import'])
        case = self.imported(payload, True, 201)['cases'][0]
        self.assertEqual(case['module'], '未分类')
        self.assertEqual(case['source_excerpt'], '')
        self.assertEqual(case['priority'], 'P1')

    def test_table_rows_cannot_override_audit_and_cross_system_link_rejected(self):
        payload = self.editable_payload()
        payload['rows'][0]['fields']['review_status'] = 'approved'
        self.imported(payload, True, 400)
        requirement, _ = self.draft()
        self.imported(self.editable_payload(system_id='sys-ops', requirement_id=requirement['id'], requirement_version=1), True, 400)

    def test_save_and_review_is_atomic_with_revision_conflict_protection(self):
        case = self.imported(self.editable_payload(filename='原子审核.xlsx'), True, 201)['cases'][0]
        path = '/api/functional_cases/' + case['id'] + '/review'
        changed = self.edit(case, name='右侧修改后审核', revision_token=case['revision'])
        data = {'revision': case['revision'], 'case_data': changed, 'decision': 'rejected', 'reviewer': '测试审核人', 'comment': ''}
        self.request(path, data, expected=400)
        self.assertEqual(self.request('/api/functional_cases/' + case['id']), case)
        invalid = {**data, 'decision': 'approved', 'case_data': {**changed, 'steps': []}}
        self.request(path, invalid, expected=400)
        self.assertEqual(self.request('/api/functional_cases/' + case['id']), case)
        approved = self.request(path, {**data, 'decision': 'approved'})
        self.assertEqual(approved['name'], '右侧修改后审核')
        self.assertEqual(approved['revision'], 2)
        self.assertEqual(approved['review_status'], 'approved')
        self.assertEqual(approved['review_history'][-1]['revision'], 2)
        self.request(path, {**data, 'decision': 'approved'}, expected=400)
        self.request('/api/functional_cases/' + case['id'], changed, 'PUT', expected=400)
        self.assertEqual(self.request('/api/functional_cases/' + case['id']), approved)

    def test_linked_stale_source_must_be_confirmed_before_save_and_approve(self):
        requirement, cases = self.draft()
        case = cases[0]
        self.request('/api/requirements/' + requirement['id'], {k: requirement[k] for k in ('name','system_id','module')} | {'content': '新规则'}, 'PUT')
        case = self.request('/api/functional_cases/' + case['id'])
        data = {'revision': case['revision'], 'decision': 'approved', 'reviewer': '测试审核人', 'comment': ''}
        path = '/api/functional_cases/' + case['id'] + '/review'
        self.request(path, data, expected=400)
        self.request(path, {**data, 'case_data': self.edit(case)}, expected=400)
        approved = self.request(path, {**data, 'case_data': self.edit(case, confirm_source=True)})
        self.assertEqual(approved['review_status'], 'approved')
        self.assertEqual(approved['requirement_version'], 2)
