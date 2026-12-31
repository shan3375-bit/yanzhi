"""需求与功能用例审核；本地规则生成，不调用模型。"""
import json
from requirement_analysis import analyze_requirement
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
            return self.save(collection, self.prepare_functional_case(data, previous, record_id))

    def prepare_functional_case(self, data, previous=None, record_id=None, allow_unlinked=False):
        previous = previous or {}
        forbidden = {"review_status", "review_history", "source_stale", "revision", "requirement_version", "code", "generation_batch_id", "actual_result", "conclusion", "automation", "last_run_id"}
        if forbidden.intersection(data):
            raise ValidationError("审核状态、来源版本、审核历史与执行结论由服务管理，不可直接填写")
        if previous and "revision_token" in data and data["revision_token"] != previous["revision"]:
            raise ValidationError("用例已被其他操作修改，请刷新后重新核对；当前修改未提交")
        requirement_id = previous.get("requirement_id") or data.get("requirement_id")
        requirement = self.get("requirements", requirement_id) if requirement_id else None
        if not requirement and not (allow_unlinked or previous.get("source_type") == "file_import"):
            raise ValidationError("请关联所属需求")
        system_id = requirement["system_id"] if requirement else previous.get("system_id") or text(data, "system_id", 160)
        self.get("systems", system_id)
        if previous and system_id != previous["system_id"]:
            raise ValidationError("关联需求须与用例属于同一系统")
        if previous.get("source_stale") and data.get("confirm_source") is not True:
            raise ValidationError("需求已变更，请确认用例已适配当前需求版本")
        if previous.get("requirement_id") and data.get("requirement_id", previous["requirement_id"]) != previous["requirement_id"]:
            raise ValidationError("请在原需求下编辑用例，其他需求请新建用例")
        value = {**previous, "name": text(data, "name", 160), "module": text(data, "module", 160),
                 "feature_point": text(data, "feature_point", 80, required=False) if "feature_point" in data else previous.get("feature_point", ""),
                 "preconditions": text(data, "preconditions", required=False), "test_data": text(data, "test_data", required=False),
                 "source_excerpt": text(data, "source_excerpt", required=bool(requirement)), "priority": data.get("priority", "P1")}
        if value["priority"] not in {"P0", "P1", "P2"}:
            raise ValidationError("优先级必须为 P0、P1 或 P2")
        steps = data.get("steps")
        if not isinstance(steps, list) or not 1 <= len(steps) <= 100 or any(not isinstance(s, dict) for s in steps):
            raise ValidationError("请填写1至100条操作步骤及预期结果")
        value["steps"] = [{"action": text(s, "action"), "expected": text(s, "expected")} for s in steps]
        case_id = record_id or identity("fc")
        value.update(id=case_id, code=previous.get("code", "FC-" + case_id.split("-")[-1].upper()),
                     requirement_id=requirement["id"] if requirement else "", requirement_version=requirement["version"] if requirement else None, system_id=system_id,
                     revision=previous.get("revision", 0) + 1, review_status="pending", review_history=previous.get("review_history", []),
                     source_stale=False, actual_result="", conclusion="", created_at=previous.get("created_at", timestamp()), updated_at=timestamp())
        return value

    def analyze_functional_cases(self, requirement_id, data):
        with self.lock:
            requirement = self.get("requirements", requirement_id)
            if data.get("version") != requirement["version"]:
                raise ValidationError("需求版本已变化，请刷新后重新提取功能点")
            drafts = analyze_requirement(requirement)
            if not drafts:
                raise ValidationError("未识别到可执行规则，请补充具体操作和预期结果")
            if len(drafts) > 200:
                raise ValidationError("一次最多生成200条候选用例，请按模块拆分需求")
            return {"version": requirement["version"], "candidates": drafts,
                    "generator": "本地结构化规则", "notice": "自动识别标题、表格与操作规则；请核对功能点和需求覆盖，待确认项补全后再审核。"}

    def generate_functional_cases(self, requirement_id, data):
        with self.lock:
            analysis = self.analyze_functional_cases(requirement_id, data)
            requirement = self.get("requirements", requirement_id)
            drafts = analysis["candidates"]
            if "items" in data:
                items = data["items"]
                if not isinstance(items, list) or not 1 <= len(items) <= 200 or any(not isinstance(i, dict) for i in items):
                    raise ValidationError("请选择1至200条候选用例")
                ids = [i.get("candidate_id") for i in items]
                if any(not isinstance(i, str) for i in ids) or len(ids) != len(set(ids)):
                    raise ValidationError("候选用例 ID 不正确或重复")
                lookup = {d["candidate_id"]: d for d in drafts}
                selected = []
                for item in items:
                    if item["candidate_id"] not in lookup:
                        raise ValidationError("功能点提取结果已变化，请重新提取")
                    selected.append({**lookup[item["candidate_id"]], "feature_point": text(item, "feature_point", 80),
                                     "name": text(item, "name", 160)})
                drafts = selected
            batch = identity("batch")
            cases = []
            for draft in drafts:
                case_id = identity("fc")
                case = {k: v for k, v in draft.items() if k != "candidate_id"}
                case.update(id=case_id, code="FC-" + case_id[3:].upper(), system_id=requirement["system_id"],
                            module=requirement["module"], priority="P1", requirement_id=requirement_id,
                            requirement_version=requirement["version"], generation_batch_id=batch,
                            generator="local-structured-rules-v2", revision=1, review_status="pending",
                            review_history=[], source_stale=False, actual_result="", conclusion="",
                            created_at=timestamp(), updated_at=timestamp())
                cases.append(case)
            self.save_many([("functional_cases", c) for c in cases])
            return {"batch_id": batch, "cases": cases, "generator": analysis["generator"], "notice": analysis["notice"]}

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
                requirement = self.get("requirements", case["requirement_id"]) if case.get("requirement_id") else None
                if case["review_status"] != "pending" or item.get("revision") != case["revision"]:
                    raise ValidationError("用例已被编辑或审核，请刷新后核对")
                if decision == "approved" and (case["source_stale"] or (requirement and case["requirement_version"] != requirement["version"])):
                    raise ValidationError("用例来源已过期，请编辑确认适配当前需求或重新生成后再审核")
            for case in cases:
                case["review_status"] = decision
                case["updated_at"] = timestamp()
                case["review_history"].append({"decision": decision, "reviewer": reviewer, "comment": comment,
                                               "revision": case["revision"], "requirement_version": case["requirement_version"], "at": timestamp()})
            self.save_many([("functional_cases", c) for c in cases])
            return {"cases": cases}

    def save_and_review(self, case_id, data):
        """在同一事务里保存内容和审核，避免先保存、再审核之间的版本竞态。"""
        with self.lock:
            previous = self.get("functional_cases", case_id)
            if previous["review_status"] != "pending" or data.get("revision") != previous["revision"]:
                raise ValidationError("用例已被编辑或审核，请刷新后核对；当前修改未提交")
            decision = data.get("decision")
            if decision not in {"approved", "rejected"}:
                raise ValidationError("审核决定必须为通过或驳回")
            reviewer = text(data, "reviewer", 80)
            comment = text(data, "comment", 4000, required=decision == "rejected")
            changes = data.get("case_data")
            if changes is not None and not isinstance(changes, dict):
                raise ValidationError("用例内容必须为对象")
            value = self.prepare_functional_case(changes, previous, case_id) if changes is not None else previous
            requirement = self.get("requirements", value["requirement_id"]) if value.get("requirement_id") else None
            if decision == "approved" and (value["source_stale"] or (requirement and value["requirement_version"] != requirement["version"])):
                raise ValidationError("需求已变化，请核对当前需求并勾选适配确认")
            value["review_status"] = decision
            value["updated_at"] = timestamp()
            value["review_history"].append({"decision": decision, "reviewer": reviewer, "comment": comment,
                "revision": value["revision"], "requirement_version": value["requirement_version"], "at": timestamp()})
            return self.save("functional_cases", value)
