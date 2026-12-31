"""可追溯的本地需求结构分析；不把标题、表头当成测试规则。"""
import re


def analyze_requirement(requirement):
    drafts = []
    section = requirement['name']
    table_kind = ''
    table_rows = []
    table_source = []

    def add(feature, scenario, expected, source, action=None, data='按需求准备对应数据；未明确取值待确认'):
        feature = feature.strip(' ：:，,。')[:80] or requirement['module']
        scenario = scenario.strip(' ：:，,。')[:65]
        outcome = '字段齐全，含义符合需求' if '列表展示：' in expected or '列表字段包括' in expected else expected.strip('。')
        title = f'{feature}｜{scenario}｜{outcome}'[:160]
        if any(d['name'] == title for d in drafts):
            return
        drafts.append({'candidate_id': f'candidate-{len(drafts)+1}', 'feature_point': feature,
                       'name': title, 'scenario': scenario, 'source_excerpt': source,
                       'preconditions': '进入对应功能页面；准备符合本条场景的角色和业务数据（账号及权限待确认）',
                       'test_data': data, 'steps': [{'action': action or scenario, 'expected': expected}],
                       'needs_confirmation': '待确认' in expected})

    def flush_table():
        nonlocal table_rows, table_source
        if table_rows:
            fields = '、'.join(row[0] for row in table_rows)
            source = '\n'.join(table_source)
            add(section, '查看列表字段', f'列表展示：{fields}；各字段含义以需求原文为准', source,
                '进入对应列表，准备已有记录，逐项核对字段及对应数据')
            for row in table_rows:
                if row[0] == '操作':
                    for operation in re.split('[、，,]', row[-1]):
                        add(operation, '操作入口及业务流程', '待确认：需求仅列出入口，需补充操作流程及成功、失败结果', '\t'.join(row),
                            f'在列表查看“{operation}”入口；业务流程补充后再执行')
        table_rows, table_source = [], []

    # 句号不会拆开 1.7.0；保留 Word/Markdown 表格的行结构。
    fragments = re.split(r'[\n。；;]+', requirement['content'])
    for raw in fragments:
        line = re.sub(r'^\s*(?:[-*•●]+\s*|#{1,6}\s*)', '', raw).strip()
        line = re.sub(r'^\s*(?:\(\d+\)|（\d+）|\d+[.、](?!\d))\s*', '', line)
        if not line:
            continue
        cells = [c.strip() for c in re.split(r'\t+|\s*\|\s*', line.strip('|')) if c.strip()]
        if cells and cells[0] in {'字段', '筛选项', '字段名称'}:
            flush_table()
            table_kind = 'filter' if cells[0] == '筛选项' else 'input' if '是否必填' in cells else 'list'
            continue
        if len(cells) > 1 and all(re.fullmatch(r':?-+:?', c) for c in cells):
            continue
        if len(cells) > 1 and table_kind:
            field, description = cells[0], cells[-1]
            if table_kind == 'list':
                table_rows.append(cells)
                table_source.append(raw.strip())
            elif table_kind == 'filter':
                feature = field + '筛选'
                match = re.search(r'输入(.+?)进行模糊查询', description)
                if match:
                    for key in re.split('[、，,]', match[1]):
                        add(field+'查询', f'按{key}模糊查询', f'返回符合{key}模糊匹配条件的记录', raw.strip(),
                            f'在{field}筛选框输入已知{key}的部分内容，点击查询并核对结果', '准备可匹配和不匹配该输入的记录')
                else:
                    values = re.search(r'支持(?:全部、)?(.+)', description)
                    choices = re.split('[、，,]', values[1]) if values and '根据' not in values[1] else []
                    if '全部' in description:
                        choices.insert(0, '全部')
                    for choice in choices or ['最近一次升级状态' if '最近一次' in description else '筛选条件']:
                        add(feature, f'选择{choice}', '按最近一次升级状态筛选记录；可选状态值待确认' if '最近一次' in description else f'结果符合所选{field}条件', raw.strip(),
                            f'打开{field}下拉框，选择“{choice}”对应条件后查询，核对结果；控件要求：{description}')
            else:
                add(section, f'填写{field}', f'{field}按需求接受输入；具体取值限制未明确部分待确认', raw.strip(),
                    f'在{section}中填写或选择{field}；要求：{description}', description)
                if len(cells) >= 3 and cells[1] == '是':
                    add(section, f'{field}留空', '必填校验不通过，不允许提交；提示文案待确认', raw.strip(),
                        f'其余必填项填写有效值，将{field}留空后提交')
                elif len(cells) >= 3 and cells[1] == '否':
                    add(section, f'{field}留空', '该选填项留空不阻止提交；其他校验项须满足需求', raw.strip(),
                        f'其余必填项填写有效值，将{field}留空后提交')
                filename = re.search(r'文件名必须为\s*([\w.-]+)', description)
                if filename:
                    add(section, '文件名不符合要求', '文件名校验不通过，不允许发布；提示文案待确认', raw.strip(),
                        f'选择文件名不是 {filename[1]} 的非空文件，填写有效版本后提交', f'正确文件名：{filename[1]}；准备不同名称的文件')
            continue
        flush_table()
        # 短标题只建立上下文，不生成“规则1：xxx”用例。
        if len(line) <= 40 and not re.search(r'支持|点击|校验|禁止|需|可以|显示|包括|[，,]|时[，,]|打开[，,]', line) and (
                re.match(r'^\s*(?:#{1,6}|\(\d+\)|（\d+）|\d+[.、](?!\d))', raw) or
                re.search(r'列表|字段|条件|管理|发布|筛选|说明|功能$', line)):
            section = line
            table_kind = ''
            continue
        table_kind = ''
        if '支持查询、重置及分页' in line:
            add('查询', '按当前筛选条件查询', '显示符合筛选条件的记录', raw.strip(), '设置筛选条件，点击查询，核对返回列表')
            add('重置', '修改筛选条件后重置', '待确认：重置后的默认值及是否自动刷新列表', raw.strip(), '修改筛选条件，点击重置并核对恢复情况')
            add('分页', '切换列表页码', '待确认：每页条数、排序及跨页数据规则', raw.strip(), '准备多页记录，切换页码并核对列表')
        elif '二次确认' in line:
            feature = re.split('前|需', line)[0]
            add(feature, '点击删除', '展示二次确认，确认前不执行删除', raw.strip(), '选择可删除记录，点击删除，检查确认窗口')
            add(feature, '取消二次确认', '不删除所选记录', raw.strip(), '点击删除后取消确认，刷新列表检查原记录仍存在')
            add(feature, '确认删除', '删除符合条件的记录', raw.strip(), '选择不受禁止删除规则限制的记录，点击删除并确认，刷新列表核对')
        elif '禁止删除' in line:
            add('删除'+re.sub(r'^(?:正在|已).*?的', '', line.split('禁止')[0]), line.split('禁止')[0], '禁止删除，原记录保留；提示文案待确认', raw.strip(),
                '准备符合禁止删除条件的记录，尝试删除并刷新核对；条件：'+line)
        elif re.search(r'备注编辑及删除', line):
            add('备注编辑', '修改已发布记录的备注', '备注更新并在重新查看时保留', raw.strip(), '选择已发布记录，编辑备注并保存，重新查看')
            add('删除已发布记录', '删除操作入口', '支持删除；具体限制以需求相关规则为准', raw.strip(), '选择已发布记录，查看删除入口及适用限制')
        elif '校验并发布' in line:
            add(section, '校验通过后发布', '升级包添加至已发布列表', raw.strip(), '选择文件名符合要求的非空文件，填写程序版本，点击【校验并发布】后核对已发布列表')
            if '文件是否为空' in line:
                add(section, '选择空文件发布', '文件校验不通过，不允许发布；提示文案待确认', raw.strip(), '选择名称符合要求但内容为空的文件，填写版本后点击【校验并发布】')
        elif '列表字段包括' in line:
            add(section, '查看已发布列表', line, raw.strip(), '打开已发布列表，逐项核对字段和对应记录')
        else:
            parts = re.split('[，,]', line, maxsplit=1)
            action = parts[0]
            expected = parts[1] if len(parts) == 2 else '待确认具体可观察结果；依据：'+line
            button = re.search(r'点击【([^】]+)】', action)
            feature = button[1] if button else (action if len(action) <= 24 and '时' not in action else section)
            add(feature, action, expected, raw.strip(), action)
    flush_table()
    return drafts
