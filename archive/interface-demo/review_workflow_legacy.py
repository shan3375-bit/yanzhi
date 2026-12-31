"""需求、功能用例审核与接口关联；本地规则生成，不调用模型。"""
import json
import re
import uuid
from datetime import datetime, timezone


class ValidationError(Exception):
    pass


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def identity(prefix):
    return prefix + "-" + uuid.uuid4().hex[:12]


def text(data, key, limit=20000, required=True):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValidationError(f"{key} 必须为非空文本，最多 {limit} 字（选填字段允许空白）")
    return value.strip()


class ReviewWorkflow:
    def save_many(self, entries):
        with self.connect() as db:
            for collection, value in entries:
                db.execute("INSERT INTO records VALUES (?,?,?) ON CONFLICT(collection,id) DO UPDATE SET payload=excluded.payload",
                           (collection, value["id"], json.dumps(value, ensure_ascii=False)))

    def initialize_requirements(self):
        # 固定 ID 保证已有数据库升级及重启时不重复插入，也不自动审核。
        if not self.list("requirements") and any(s["id"] == "sys-location" for s in self.list("systems")):
            self.write_review_record("requirements", {
                "name": "设备查询与关注需求（示例）", "system_id": "sys-location", "module": "设备管理",
                "content": "已登录用户可以按设备名称关键词查询设备，列表只显示名称包含关键词的设备。\n关键词无匹配设备时，列表显示空结果。\n用户可以将查询到的设备加入关注清单，清单显示该设备。\n同一设备重复加入关注时，清单中仅保留一条该设备记录。"})

    def write_review_record(self, collection, data, record_id=None):
        with self.lock:
            if collection == "case_links":
                raise ValidationError("请通过功能用例的关联管理入口修改关联")
            previous = self.get(collection, record_id) if record_id else {}
            if collection == "requirements":
                value = {"name": text(data, "name", 160), "system_id": text(data, "system_id", 160),
                         "module": text(data, "module", 160), "content": text(data, "content")}
                self.get("systems", value["system_id"])
                related = [c for c in self.list("functional_cases") if c["requirement_id"] == record_id]
                if related and value["system_id"] != previous["system_id"]:
                    raise ValidationError("已有功能用例的需求不能更换系统，请新建需求")
                changed = bool(previous) and any(value[k] != previous[k] for k in value)
                value.update(id=record_id or identity("req"), version=previous.get("version", 0) + (1 if changed or not previous else 0),
                             created_at=previous.get("created_at", timestamp()), updated_at=timestamp())
                entries = [(collection, value)]
                if changed:
                    for case in related:
                        case.update(review_status="pending", source_stale=True, revision=case["revision"] + 1, updated_at=timestamp())
                        entries.append(("functional_cases", case))
                self.save_many(entries)
                return value
            if collection != "functional_cases":
                raise ValidationError("不支持的数据类型")
            forbidden = {"review_status", "review_history", "source_stale", "revision", "requirement_version", "code", "generation_batch_id", "actual_result", "conclusion"}
            if forbidden.intersection(data):
                raise ValidationError("审核状态、来源版本、审核历史与执行结论由服务管理，不可直接填写")
            requirement = self.get("requirements", previous.get("requirement_id") or data.get("requirement_id"))
            if previous.get("source_stale") and data.get("confirm_source") is not True:
                raise ValidationError("需求已变更，请确认用例已适配当前需求版本")
            if previous and data.get("requirement_id", previous["requirement_id"]) != previous["requirement_id"]:
                raise ValidationError("请在原需求下编辑用例，其他需求请新建用例")
            value = {**previous, "name": text(data, "name", 160), "module": text(data, "module", 160),
                     "preconditions": text(data, "preconditions", required=False), "test_data": text(data, "test_data", required=False),
                     "source_excerpt": text(data, "source_excerpt"), "priority": data.get("priority", "P1")}
            if value["priority"] not in {"P0", "P1", "P2"}:
                raise ValidationError("优先级必须为 P0、P1 或 P2")
            steps = data.get("steps")
            if not isinstance(steps, list) or not 1 <= len(steps) <= 100 or any(not isinstance(s, dict) for s in steps):
                raise ValidationError("请填写1至100条操作步骤及预期结果")
            value["steps"] = [{"action": text(s, "action"), "expected": text(s, "expected")} for s in steps]
            case_id = record_id or identity("fc")
            value.update(id=case_id, code=previous.get("code", "FC-" + case_id.split("-")[-1].upper()),
                         requirement_id=requirement["id"], requirement_version=requirement["version"], system_id=requirement["system_id"],
                         revision=previous.get("revision", 0) + 1, review_status="pending", review_history=previous.get("review_history", []),
                         source_stale=False, actual_result="", conclusion="", created_at=previous.get("created_at", timestamp()), updated_at=timestamp())
            return self.save(collection, value)

    def generate_functional_cases(self, requirement_id, data):
        with self.lock:
            requirement = self.get("requirements", requirement_id)
            if data.get("version") != requirement["version"]:
                raise ValidationError("需求版本已变化，请刷新后重新生成")
            fragments = [s.strip(" -•\t") for s in re.split(r"[\n。；;]+", requirement["content"]) if s.strip(" -•\t")]
            if not fragments:
                raise ValidationError("未识别到需求正文，请填写具体业务规则")
            if len(fragments) > 60:
                raise ValidationError("Demo 一次最多拆分60条规则，请按模块拆分需求")
            batch = identity("batch")
            cases = []
            for index, fragment in enumerate(fragments, 1):
                case_id = identity("fc")
                # 仅拆分明确的“操作/条件，结果”结构，不推测缺失的业务规则。
                parts = re.split(r"[，,]", fragment, maxsplit=1)
                action = "准备满足需求条件的数据，并执行：" + parts[0]
                expected = parts[1] if len(parts) == 2 else "待确认具体可观察结果；依据：" + fragment
                case = {"id": case_id, "code": "FC-" + case_id[3:].upper(), "name": f"规则{index}：{fragment}"[:160],
                        "system_id": requirement["system_id"], "module": requirement["module"], "priority": "P1",
                        "preconditions": "进入对应功能页面；按需求准备所需角色及业务数据（具体账号待确认）",
                        "test_data": "根据本条需求准备可验证的数据；未明确的数据取值待确认",
                        "steps": [{"action": action, "expected": expected + "。未明确的提示文案和规则待确认。"}],
                        "source_excerpt": fragment, "requirement_id": requirement_id, "requirement_version": requirement["version"],
                        "generation_batch_id": batch, "generator": "local-rules-demo", "revision": 1, "review_status": "pending",
                        "review_history": [], "source_stale": False, "actual_result": "", "conclusion": "",
                        "created_at": timestamp(), "updated_at": timestamp()}
                cases.append(case)
            self.save_many([("functional_cases", c) for c in cases])
            return {"batch_id": batch, "cases": cases, "generator": "本地规则生成（Demo）", "notice": "按需求分句生成初稿；请补全测试数据、可执行步骤及边界后审核。"}

    def review_cases(self, data):
        with self.lock:
            items = data.get("items")
            if not isinstance(items, list) or not 1 <= len(items) <= 100 or any(not isinstance(i, dict) for i in items):
                raise ValidationError("请选择1至100条用例及其修订版本")
            ids = [i.get("id") for i in items]
            if any(not isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
                raise ValidationError("审核用例 ID 不正确或重复")
            decision = data.get("decision")
            if decision not in {"approved", "rejected"}:
                raise ValidationError("审核决定必须为通过或驳回")
            reviewer = text(data, "reviewer", 80)
            comment = text(data, "comment", 4000, required=decision == "rejected")
            cases = [self.get("functional_cases", item["id"]) for item in items]
            for item, case in zip(items, cases):
                requirement = self.get("requirements", case["requirement_id"])
                if case["review_status"] != "pending" or item.get("revision") != case["revision"]:
                    raise ValidationError("用例已被编辑或审核，请刷新后核对")
                if decision == "approved" and (case["source_stale"] or case["requirement_version"] != requirement["version"]):
                    raise ValidationError("用例来源已过期，请编辑确认适配当前需求或重新生成后再审核")
            for case in cases:
                case["review_status"] = decision
                case["updated_at"] = timestamp()
                case["review_history"].append({"decision": decision, "reviewer": reviewer, "comment": comment,
                                               "revision": case["revision"], "requirement_version": case["requirement_version"], "at": timestamp()})
            self.save_many([("functional_cases", c) for c in cases])
            return {"cases": cases}

    def replace_case_links(self, case_id, data):
        with self.lock:
            case = self.get("functional_cases", case_id)
            if case["review_status"] != "approved" or case["source_stale"]:
                raise ValidationError("仅审核通过且来源有效的功能用例可以管理接口关联")
            ids = data.get("interface_case_ids")
            if not isinstance(ids, list) or len(ids) > 100 or any(not isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
                raise ValidationError("接口用例 ID 必须为不重复的数组，最多100条")
            for interface_id in ids:
                interface = self.get("cases", interface_id)
                if interface["type"] != "api" or interface["system_id"] != case["system_id"]:
                    raise ValidationError("只能关联同系统的接口用例")
            links = [{"id": case_id + "__" + i, "functional_case_id": case_id, "interface_case_id": i} for i in ids]
            with self.connect() as db:
                for old in self.list("case_links"):
                    if old["functional_case_id"] == case_id:
                        db.execute("DELETE FROM records WHERE collection='case_links' AND id=?", (old["id"],))
                for link in links:
                    db.execute("INSERT INTO records VALUES (?,?,?)", ("case_links", link["id"], json.dumps(link)))
            return {"links": links}
