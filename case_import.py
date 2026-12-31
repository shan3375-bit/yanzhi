"""功能用例文件导入：预览不写入，提交整批待审，复用功能用例字段校验。"""
import base64
import binascii
import csv
import io
import json
import re
from pathlib import Path
from zipfile import ZipFile

from review_workflow import ValidationError, identity, text, timestamp

HEADERS = ["用例标题", "测试模块", "优先级", "前置条件", "测试数据", "需求依据", "操作步骤", "预期结果"]
SAMPLE = ["设备名称关键词查询（导入示例）", "设备管理", "P1", "已登录设备管理页面", "关键词：定位", "按设备名称关键词查询，只显示匹配设备",
          "输入关键词“定位”\n点击查询", "查询框显示“定位”\n列表只显示名称包含“定位”的设备"]
MAX_FILE = 1024 * 1024
MAX_CASES = 200


def template_bytes(extension):
    if extension == "csv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerows([HEADERS, SAMPLE])
        return stream.getvalue().encode("utf-8-sig")
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    book = Workbook()
    sheet = book.active
    sheet.title = "功能用例"
    sheet.append(HEADERS)
    sheet.append(SAMPLE)
    sheet.freeze_panes = "A2"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="7160B8")
    for col in "ABCDEFGH":
        sheet.column_dimensions[col].width = 32 if col in "AGH" else 24
    for cell in sheet[2]:
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.row_dimensions[2].height = 60
    stream = io.BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


def read_table(data, flexible=False):
    filename = text(data, "filename", 200)
    encoded = data.get("file_base64")
    if not isinstance(encoded, str) or len(encoded) > (MAX_FILE + 2) // 3 * 4:
        raise ValidationError("请选择不超过1MB的 Excel（.xlsx）或 CSV 文件")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise ValidationError("文件内容不正确，请重新选择文件")
    if not raw or len(raw) > MAX_FILE:
        raise ValidationError("文件不能为空且不得超过1MB")
    extension = Path(filename).suffix.lower()
    if extension == ".csv":
        try:
            source = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                source = raw.decode("gb18030")
            except UnicodeDecodeError:
                raise ValidationError("CSV 编码无法识别，请另存为 UTF-8 CSV")
        try:
            rows = list(csv.reader(io.StringIO(source, newline=""), strict=True))
        except csv.Error:
            raise ValidationError("CSV 格式不正确，请使用模板并保留多行单元格的引号")
    elif extension == ".xlsx":
        book = None
        try:
            with ZipFile(io.BytesIO(raw)) as archive:
                if len(archive.infolist()) > 1000 or sum(i.file_size for i in archive.infolist()) > 8 * MAX_FILE:
                    raise ValidationError("Excel 解压内容过大，请使用精简后的导入模板")
            from openpyxl import load_workbook
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            rows = []
            for row_number, cells in enumerate(sheet.iter_rows(max_row=MAX_CASES + 2, max_col=32), 1):
                if any(c.data_type == "f" for c in cells):
                    raise ValidationError(f"第{row_number}行包含公式，请粘贴为文本后导入")
                rows.append([c.value for c in cells])
            if len(rows) > MAX_CASES + 1:
                raise ValidationError("一次最多导入200条用例，请拆分文件")
        except ValidationError:
            raise
        except Exception:
            raise ValidationError("Excel 文件无法读取，请使用未加密的 .xlsx 模板，保留首个工作表")
        finally:
            if book:
                book.close()
    else:
        raise ValidationError("仅支持 .xlsx 和 .csv 文件，请使用导入模板")
    if not rows:
        raise ValidationError("文件没有内容")
    headers = [str(v or "").strip() for v in rows[0]]
    while headers and not headers[-1]:
        headers.pop()
    if flexible:
        headers = [h or f"未命名列{i + 1}" for i, h in enumerate(headers)]
        if not 1 <= len(headers) <= 32:
            raise ValidationError("请使用1至32列表格，首行填写列名")
    else:
        if len(headers) != len(set(headers)) or any(not h or h not in HEADERS for h in headers):
            raise ValidationError("表头包含重复、空白或未知列，请按模板填写，不能包含审核状态、执行结论等列")
        if not {"用例标题", "操作步骤", "预期结果"}.issubset(headers):
            raise ValidationError("缺少必填表头：用例标题、操作步骤、预期结果")
    entries = []
    for number, row in enumerate(rows[1:], 2):
        if not any(v is not None and str(v).strip() for v in row):
            continue
        if len(row) > len(headers) and any(v is not None and str(v).strip() for v in row[len(headers):]):
            raise ValidationError(f"第{number}行超出表头列数，请检查 CSV 引号或多余数据列")
        values = [str(v).strip() if v is not None else "" for v in row[:len(headers)]]
        values += [""] * (len(headers) - len(values))
        entries.append((number, values if flexible else dict(zip(headers, values))))
    if not 1 <= len(entries) <= MAX_CASES:
        raise ValidationError("文件需包含1至200条用例，每行一条用例")
    return (filename, headers, entries) if flexible else (filename, entries)


def case_fingerprint(case):
    return json.dumps({k: case[k] for k in ("name", "module", "priority", "preconditions", "test_data", "source_excerpt", "steps")},
                      ensure_ascii=False, sort_keys=True)


ALIASES = {
    "用例标题": ["用例名称", "测试用例", "标题", "名称", "case name", "test case", "title", "name"],
    "测试模块": ["模块", "所属模块", "功能模块", "module"],
    "优先级": ["级别", "priority"],
    "前置条件": ["前提条件", "前置", "preconditions", "precondition"],
    "测试数据": ["输入数据", "数据", "test data", "test_data"],
    "需求依据": ["需求说明", "需求描述", "来源", "source", "source_excerpt"],
    "操作步骤": ["测试步骤", "执行步骤", "步骤", "操作", "steps", "action", "actions"],
    "预期结果": ["预期", "期望结果", "预期输出", "expected", "expected result", "expected_result"],
}


def normalize_header(value):
    return re.sub(r"[\s_\-（）()：:*]+", "", value).lower()


class CaseImport:
    def parse_import_file(self, data):
        filename, headers, entries = read_table(data, flexible=True)
        mapping, used = {}, set()
        for field in HEADERS:
            aliases = {normalize_header(v) for v in [field, *ALIASES[field]]}
            matched = [str(i) for i, header in enumerate(headers) if normalize_header(header) in aliases and i not in used]
            mapping[field] = matched[0] if len(matched) == 1 else ""
            if mapping[field]:
                used.add(int(mapping[field]))
        return {"filename": filename, "columns": [{"id": str(i), "name": header} for i, header in enumerate(headers)],
                "mapping": mapping, "rows": [{"row": number, "values": values} for number, values in entries]}

    def import_functional_cases(self, data, commit=False):
        with self.lock:
            requirement_id = data.get("requirement_id")
            requirement = self.get("requirements", requirement_id) if requirement_id else None
            if requirement and (type(data.get("requirement_version")) is not int or data["requirement_version"] != requirement["version"]):
                raise ValidationError("需求版本已变化，请刷新并重新核对所选需求")
            system_id = requirement["system_id"] if requirement else text(data, "system_id", 160)
            self.get("systems", system_id)
            if requirement and data.get("system_id", system_id) != system_id:
                raise ValidationError("需求与所选系统不一致")
            if "rows" in data:
                filename = text(data, "filename", 200)
                rows = data["rows"]
                if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_CASES:
                    raise ValidationError("请选择1至200条用例")
                entries, seen = [], set()
                for item in rows:
                    if not isinstance(item, dict) or type(item.get("row")) is not int or not 2 <= item["row"] <= 10000:
                        raise ValidationError("导入行号不正确，请重新读取文件")
                    fields = item.get("fields")
                    if item["row"] in seen or not isinstance(fields, dict) or any(k not in HEADERS for k in fields):
                        raise ValidationError("导入数据包含重复行号或非用例字段，请重新检查")
                    if any(not isinstance(v, str) or len(v) > 20000 for v in fields.values()):
                        raise ValidationError("单元格应为不超过20000字的文本")
                    seen.add(item["row"])
                    entries.append((item["row"], fields))
            else:
                filename, entries = read_table(data)
            fingerprints = {case_fingerprint(c) for c in self.list("functional_cases")
                            if c["system_id"] == system_id and (c.get("requirement_id") or "") == (requirement_id or "")}
            cases, errors, preview = [], [], []
            for number, row in entries:
                fields = {h: row.get(h, "").strip() for h in HEADERS}
                row_errors = []
                if not fields["用例标题"]:
                    row_errors.append("请填写用例标题")
                actions = fields["操作步骤"].splitlines()
                expected = fields["预期结果"].splitlines()
                if not actions or not expected or len(actions) != len(expected) or any(not v.strip() for v in actions + expected):
                    row_errors.append("操作步骤与预期结果需逐行对应，行数相同且不能为空")
                if fields["优先级"] and fields["优先级"] not in {"P0", "P1", "P2"}:
                    row_errors.append("优先级请选择 P0、P1 或 P2")
                value = None
                if not row_errors:
                    try:
                        value = self.prepare_functional_case({
                            "requirement_id": requirement_id or "", "system_id": system_id, "name": fields["用例标题"],
                            "module": fields["测试模块"] or (requirement["module"] if requirement else "未分类"),
                            "priority": fields["优先级"] or "P1", "preconditions": fields["前置条件"], "test_data": fields["测试数据"],
                            "source_excerpt": fields["需求依据"] or (requirement["content"] if requirement else ""),
                            "steps": [{"action": a, "expected": e} for a, e in zip(actions, expected)]}, allow_unlinked=True)
                        fingerprint = case_fingerprint(value)
                        if fingerprint in fingerprints:
                            raise ValidationError("与文件内或当前归属下已有用例内容完全重复，可修改或移除此行")
                        fingerprints.add(fingerprint)
                        value.update(source_type="file_import", import_filename=filename, import_row=number)
                        cases.append(value)
                    except ValidationError as exc:
                        row_errors.append(str(exc))
                if row_errors:
                    errors.append({"row": number, "message": "；".join(row_errors)})
                preview.append({"row": number, "fields": fields, "name": fields["用例标题"],
                                "module": value["module"] if value else fields["测试模块"], "priority": fields["优先级"] or "P1",
                                "steps": value["steps"] if value else [], "errors": row_errors})
            if commit:
                if errors:
                    raise ValidationError("导入失败，未写入任何用例；" + "；".join(f"第{e['row']}行：{e['message']}" for e in errors)[:3500])
                batch_id = identity("import")
                for value in cases:
                    value.update(import_batch_id=batch_id, imported_at=timestamp())
                self.save_many([("functional_cases", c) for c in cases])
                return {"batch_id": batch_id, "count": len(cases), "cases": cases, "notice": "导入成功，全部待审核；审核通过后才进入功能用例库"}
            return {"filename": filename, "total": len(entries), "valid_count": len(cases), "errors": errors,
                    "can_import": not errors, "preview": preview, "requirement_version": requirement["version"] if requirement else None}
