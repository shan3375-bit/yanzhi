"""带关联检查和确认快照的数据删除；不允许执行中的记录被移除。"""
import hashlib
import json

from review_workflow import ValidationError


RECORD_LABELS = {"systems": "系统", "requirements": "需求", "functional_cases": "功能用例",
                 "projects": "项目", "releases": "版本", "test_plans": "测试计划", "ui_scripts": "页面操作配置"}


class RecordManagement:
    def deletion_state(self, collection, record_id):
        if collection not in RECORD_LABELS:
            raise ValidationError("此类记录不提供独立删除，请从所属测试计划处理历史结果")
        record = self.get(collection, record_id)
        groups = {key: self.list(key) for key in RECORD_LABELS}
        rounds, runs = self.list("test_rounds"), self.list("functional_runs")
        removed = [(collection, record)]
        blockers = []

        def block(kind, values, reason):
            blockers.extend({"collection": kind, "id": value["id"], "name": value.get("name", value["id"]),
                             "reason": reason} for value in values)

        if collection == "systems":
            block("requirements", [r for r in groups["requirements"] if r["system_id"] == record_id], "请先删除关联需求")
            block("functional_cases", [c for c in groups["functional_cases"] if c["system_id"] == record_id], "请先删除关联用例")
            block("projects", [p for p in groups["projects"] if record_id in p["system_ids"]], "请先调整或删除关联项目")
            block("functional_runs", [r for r in runs if r["system_id"] == record_id], "请先处理所属计划及历史报告")
        elif collection == "requirements":
            block("functional_cases", [c for c in groups["functional_cases"] if c.get("requirement_id") == record_id], "请先删除关联用例")
            block("releases", [r for r in groups["releases"] if record_id in r["requirement_ids"]], "请先编辑版本解除需求关联")
        elif collection == "projects":
            block("releases", [r for r in groups["releases"] if r["project_id"] == record_id], "请先删除项目下的版本")
            block("test_plans", [p for p in groups["test_plans"] if p["project_id"] == record_id], "请先删除关联测试计划")
        elif collection == "releases":
            block("test_plans", [p for p in groups["test_plans"] if p["release_id"] == record_id], "请先删除版本下的测试计划")
        elif collection == "functional_cases":
            block("test_plans", [p for p in groups["test_plans"] if any(i["case_id"] == record_id for i in p["items"])],
                  "请先从未执行的计划移除此用例，或删除关联计划")
            removed += [("ui_scripts", s) for s in groups["ui_scripts"] if s["case_id"] == record_id]
            removed += [("functional_runs", r) for r in runs if r["case_id"] == record_id]
        elif collection == "test_plans":
            owned_rounds = [r for r in rounds if r["plan_id"] == record_id]
            round_ids = {r["id"] for r in owned_rounds}
            report_ids = {i.get("functional_run_id") for r in owned_rounds for i in r["items"]}
            removed += [("test_rounds", r) for r in owned_rounds]
            removed += [("functional_runs", r) for r in runs if r["id"] in report_ids or
                        r.get("test_context", {}).get("plan_id") == record_id or
                        r.get("test_context", {}).get("round_id") in round_ids]
        elif collection == "ui_scripts":
            block("test_rounds", [r for r in rounds if r["mode"] == "automated" and r["status"] == "running" and
                  any(i["case_id"] == record["case_id"] for i in r["items"])], "请等待自动化轮次完成或停止后再删除配置")
            block("functional_runs", [r for r in runs if r["case_id"] == record["case_id"] and (r["status"] in {"queued", "running"} or r["id"] in self.ui_cancellations)],
                  "请等待浏览器执行完成或停止")

        for kind, value in removed:
            if (kind == "functional_runs" and (value["status"] in {"queued", "running"} or value["id"] in self.ui_cancellations)) or (
                    kind == "test_rounds" and value["mode"] == "automated" and value["status"] == "running"):
                block(kind, [value], "正在执行，请先停止并等待执行结束")
        # 确认后目标、关联范围或状态变化时，要求重新查看删除范围。
        token = hashlib.sha256(json.dumps([removed, blockers], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        counts = {}
        for kind, _ in removed:
            counts[kind] = counts.get(kind, 0) + 1
        preview = {"collection": collection, "id": record_id, "name": record.get("name", RECORD_LABELS[collection]),
                   "label": RECORD_LABELS[collection], "can_delete": not blockers, "blockers": blockers,
                   "counts": counts, "confirmation_token": token,
                   "preserves_history": collection == "ui_scripts"}
        return preview, removed

    def preview_deletion(self, collection, record_id):
        with self.lock:
            return self.deletion_state(collection, record_id)[0]

    def delete_record(self, collection, record_id, data):
        with self.lock:
            preview, removed = self.deletion_state(collection, record_id)
            if not preview["can_delete"]:
                raise ValidationError("暂不能删除：" + "；".join(dict.fromkeys(b["reason"] for b in preview["blockers"])))
            if data.get("confirmation_token") != preview["confirmation_token"]:
                raise ValidationError("删除范围或内容已变化，请重新打开删除确认后重试")
            return self.commit_deletion(preview, removed)

    def commit_deletion(self, preview, removed):
        with self.connect() as db:
            db.executemany("DELETE FROM records WHERE collection=? AND id=?", [(kind, value["id"]) for kind, value in removed])
        warnings = []
        evidence = self.evidence_root.resolve()
        for kind, value in removed:
            if kind == "functional_runs":
                target = (evidence / (value["id"] + ".png")).resolve()
                if target.parent != evidence:
                    warnings.append("报告已删除，截图路径异常，请手工核对本地文件")
                    continue
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    warnings.append("报告已删除，部分截图被占用，请稍后清理本地文件")
        return {"deleted": preview["counts"], "warnings": warnings}

    def batch_deletion_state(self, data):
        ids = data.get("ids")
        if not isinstance(ids, list) or not 1 <= len(ids) <= 200 or any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
            raise ValidationError("请选择1至200条不重复的用例")
        previews, removed = [], {}
        for record_id in ids:
            preview, records = self.deletion_state("functional_cases", record_id)
            previews.append(preview)
            for kind, value in records:
                removed[(kind, value["id"])] = (kind, value)
        blockers = [{**b, "case_name": p["name"]} for p in previews for b in p["blockers"]]
        counts = {}
        for kind, _ in removed:
            counts[kind] = counts.get(kind, 0) + 1
        token = hashlib.sha256(json.dumps(previews, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        return {"items": [{"id": p["id"], "name": p["name"]} for p in previews], "counts": counts,
                "can_delete": not blockers, "blockers": blockers, "confirmation_token": token}, list(removed.values())

    def preview_batch_deletion(self, data):
        with self.lock:
            return self.batch_deletion_state(data)[0]

    def delete_case_batch(self, data):
        with self.lock:
            preview, removed = self.batch_deletion_state(data)
            if not preview["can_delete"]:
                raise ValidationError("整批未删除：所选用例有关联计划或正在执行，请先处理关联")
            if data.get("confirmation_token") != preview["confirmation_token"]:
                raise ValidationError("所选用例或关联已变化，请重新打开批量删除确认")
            return self.commit_deletion(preview, removed)
