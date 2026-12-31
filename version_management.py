"""项目版本、冻结的测试计划与分轮执行；复用正式用例和浏览器执行器。"""
import copy
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from review_workflow import ValidationError, identity, text, timestamp
from test_addresses import http_url, release_targets


class VersionManagement:
    def initialize_versions(self):
        self.plan_stop = threading.Event()
        self.plan_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="version-tests")
        for run in self.list("test_rounds"):
            if run["mode"] == "automated" and run["status"] == "running":
                for item in run["items"]:
                    if item["status"] in {"pending", "running"}:
                        item.update(status="blocked", note="服务重启，本轮自动化已中断；请新建一轮执行")
                self.save("test_rounds", self.summarize_round(run))

    def ids_field(self, data, key, required=False, limit=200):
        values = data.get(key, [])
        if (not isinstance(values, list) or len(values) > limit or
                any(not isinstance(v, str) or not v for v in values) or
                len(set(values)) != len(values) or (required and not values)):
            raise ValidationError(f"{key} 请选择有效且不重复的记录（最多 {limit} 条）")
        return values

    def write_version_record(self, collection, data, record_id=None):
        with self.lock:
            old = self.get(collection, record_id) if record_id else {}
            if old and data.get("revision") != old["revision"]:
                raise ValidationError("项目或版本已被修改，请刷新后重试")
            value = {"id": record_id or identity("project" if collection == "projects" else "release"),
                     "name": text(data, "name", 160), "description": text(data, "description", 4000, False),
                     "created_at": old.get("created_at", timestamp()), "updated_at": timestamp(),
                     "revision": old.get("revision", 0) + 1}
            if collection == "projects":
                systems = self.ids_field(data, "system_ids", required=True)
                for system_id in systems:
                    self.get("systems", system_id)
                if old and systems != old["system_ids"] and any(r["project_id"] == record_id for r in self.list("releases")):
                    raise ValidationError("已有版本的项目不能更换系统范围，请新建项目")
                value.update(system_ids=systems, owner=text(data, "owner", 80, False))
            else:
                project_id = text(data, "project_id", 160)
                project = self.get("projects", project_id)
                if old and project_id != old["project_id"]:
                    raise ValidationError("版本不能更换所属项目")
                if any(r["project_id"] == project_id and r["name"] == value["name"] and r["id"] != record_id for r in self.list("releases")):
                    raise ValidationError("该项目已存在同名版本")
                req_ids = self.ids_field(data, "requirement_ids")
                for req_id in req_ids:
                    if self.get("requirements", req_id)["system_id"] not in project["system_ids"]:
                        raise ValidationError("版本需求必须属于项目中的系统")
                target_date = text(data, "target_date", 10, False)
                if target_date:
                    try:
                        date.fromisoformat(target_date)
                    except ValueError:
                        raise ValidationError("计划日期请使用 YYYY-MM-DD")
                if 'target_urls' in data:
                    targets = data['target_urls']
                    if not isinstance(targets, dict) or any(sid not in project['system_ids'] for sid in targets):
                        raise ValidationError('版本测试地址必须按项目涉及的系统配置，不能包含其他系统')
                elif 'target_url' in data:
                    legacy = http_url(data['target_url'], '旧版测试地址')
                    if legacy and len(project['system_ids']) != 1:
                        raise ValidationError('多系统版本请按系统分别配置测试地址，不能共用一个版本地址')
                    targets = {sid: legacy for sid in project['system_ids']}
                elif old:
                    targets = release_targets(old, project['system_ids'])
                else:
                    targets = {sid: self.get('systems', sid).get('default_test_url', '') for sid in project['system_ids']}
                targets = {sid: http_url(targets.get(sid, ''), self.get('systems', sid)['name']+'测试地址') for sid in project['system_ids']}
                value.update(project_id=project_id, requirement_ids=req_ids, target_date=target_date, target_urls=targets)
            return self.save(collection, value)

    def check_plan_case(self, case):
        if case["review_status"] != "approved" or case["source_stale"]:
            raise ValidationError("只有审核通过且需求有效的功能用例可以进入测试计划")
        if case.get("requirement_id"):
            req = self.get("requirements", case["requirement_id"])
            if req["version"] != case["requirement_version"]:
                raise ValidationError("用例需求版本已过期，请重新审核")

    def create_test_plan(self, data):
        with self.lock:
            release = self.get("releases", text(data, "release_id", 160))
            project = self.get("projects", release["project_id"])
            items = self.prepare_plan_items(data.get("items"), project, release)
            plan = {"id": identity("plan"), "name": text(data, "name", 160), "release_id": release["id"],
                    "project_id": project["id"], "release_snapshot": copy.deepcopy(release),
                    "owner": text(data, "owner", 80, False), "items": items, "created_at": timestamp(),
                    "updated_at": timestamp(), "revision": 1}
            urls = release_targets(release, project['system_ids'])
            plan['system_targets'] = {sid: {'name': self.get('systems', sid)['name'], 'url': urls[sid]} for sid in project['system_ids']}
            return self.save("test_plans", plan)

    def prepare_plan_items(self, selections, project, release):
        if not isinstance(selections, list) or not 1 <= len(selections) <= 200:
            raise ValidationError("请选择1至200条功能用例")
        items, seen = [], set()
        for selected in selections:
            if not isinstance(selected, dict) or not isinstance(selected.get("test_type"), str) or selected["test_type"] not in {"new", "regression"}:
                raise ValidationError("请指定用例为新需求测试或回归测试")
            case = self.get("functional_cases", selected.get("case_id"))
            if case["id"] in seen:
                raise ValidationError("同一计划中不能重复添加用例")
            seen.add(case["id"])
            self.check_plan_case(case)
            if type(selected.get("case_revision")) is not int or selected["case_revision"] != case["revision"]:
                raise ValidationError("用例已修订，请刷新后重新选择")
            if case["system_id"] not in project["system_ids"]:
                raise ValidationError("用例不属于项目中的系统")
            if selected["test_type"] == "new" and case.get("requirement_id") not in release["requirement_ids"]:
                raise ValidationError("新需求测试用例必须关联本版本需求；历史功能请选择回归测试")
            items.append({"case_id": case["id"], "test_type": selected["test_type"], "case_snapshot": copy.deepcopy(case)})
        return items

    def update_test_plan(self, plan_id, data):
        with self.lock:
            plan = self.get("test_plans", plan_id)
            if data.get("revision") != plan.get("revision", 1):
                raise ValidationError("测试计划已被修改，请刷新后重试")
            forbidden = set(data) - {"name", "owner", "revision", "items"}
            if forbidden:
                raise ValidationError("只能编辑计划名称、负责人及尚未执行的选例范围；地址与版本快照不可改写")
            rounds = [r for r in self.list("test_rounds") if r["plan_id"] == plan_id]
            if any(r["mode"] == "automated" and r["status"] == "running" for r in rounds):
                raise ValidationError("此计划正在自动执行，请等待完成或停止后再编辑")
            if "items" in data:
                if rounds:
                    raise ValidationError("已有执行轮次的计划不能改写用例范围，请创建新计划")
                project = self.get("projects", plan["project_id"])
                plan["items"] = self.prepare_plan_items(data["items"], project, plan["release_snapshot"])
            plan.update(name=text(data, "name", 160), owner=text(data, "owner", 80, False),
                        revision=plan.get("revision", 1) + 1, updated_at=timestamp())
            return self.save("test_plans", plan)

    def plan_system_target(self, plan, system_id):
        if 'system_targets' in plan:
            return plan['system_targets'].get(system_id, {})
        project = self.get('projects', plan['project_id'])
        urls = release_targets(plan['release_snapshot'], project['system_ids'])
        return {'name': self.get('systems', system_id)['name'], 'url': urls.get(system_id, '')}

    def plan_execution_context(self, plan, item, round_id=''):
        system_id = item['case_snapshot']['system_id']
        target = self.plan_system_target(plan, system_id)
        if not target.get('url'):
            raise ValidationError(f"{target.get('name', system_id)}未配置测试地址，请在版本中补充该系统地址后新建测试计划；本轮不沿用其他系统或用例中的地址")
        return {'project_id': plan['project_id'], 'release_id': plan['release_id'], 'plan_id': plan['id'],
                'round_id': round_id, 'test_type': item['test_type'], 'version_name': plan['release_snapshot']['name'],
                'system_id': system_id, 'system_name': target['name'], 'target_url': http_url(target['url'], required=True)}

    def preview_test_round(self, plan_id, data):
        with self.lock:
            plan = self.get('test_plans', plan_id)
            ids = self.ids_field(data, 'case_ids', required=True)
            if any(cid not in {i['case_id'] for i in plan['items']} for cid in ids):
                raise ValidationError('所选用例不在当前测试计划中')
            result = []
            for item in plan['items']:
                if item['case_id'] not in ids:
                    continue
                target = self.plan_system_target(plan, item['case_snapshot']['system_id'])
                script = next((s for s in self.list('ui_scripts') if s['case_id'] == item['case_id']), None)
                row = {'case_id': item['case_id'], 'system_id': item['case_snapshot']['system_id'],
                       'system_name': target.get('name', item['case_snapshot']['system_id']), 'system_url': target.get('url', ''),
                       'script_version': script['version'] if script else None, 'entry_url': '', 'error': ''}
                try:
                    if not script:
                        raise ValidationError('尚未配置页面操作')
                    _, prepared = self.prepared_functional_script(item['case_id'], {
                        'case_revision': item['case_snapshot']['revision'], 'script_version': script['version']},
                        context=self.plan_execution_context(plan, item))
                    row['entry_url'] = prepared['base_url']
                except ValidationError as exc:
                    row['error'] = str(exc)
                result.append(row)
            return {'items': result}

    def summarize_round(self, run):
        statuses = [item["status"] for item in run["items"]]
        if any(s in {"pending", "running"} for s in statuses):
            run["status"] = "running" if run["mode"] == "automated" else "pending"
        else:
            run["status"] = "passed" if all(s == "passed" for s in statuses) else "failed" if "failed" in statuses else "blocked"
            run["finished_at"] = timestamp()
        run["updated_at"] = timestamp()
        return run

    def create_test_round(self, plan_id, data):
        with self.lock:
            plan = self.get("test_plans", plan_id)
            mode, scope = data.get("mode"), data.get("scope", "all")
            if not isinstance(mode, str) or not isinstance(scope, str) or mode not in {"manual", "automated"} or scope not in {"all", "new", "regression"}:
                raise ValidationError("请选择执行方式和测试范围")
            case_ids = self.ids_field(data, "case_ids", required=True) if "case_ids" in data else None
            if case_ids is not None:
                planned = {item["case_id"]: item for item in plan["items"]}
                if any(case_id not in planned for case_id in case_ids):
                    raise ValidationError("所选用例不在当前测试计划中，请重新选择")
                if scope != "all" and any(planned[case_id]["test_type"] != scope for case_id in case_ids):
                    raise ValidationError("所选用例与本轮测试类型不一致，请重新选择")
            if any(r["plan_id"] == plan_id and r["mode"] == "automated" and r["status"] == "running" for r in self.list("test_rounds")):
                raise ValidationError("此计划正在自动执行，请等待完成或停止后再创建新一轮")
            items = []
            for planned in plan["items"]:
                if scope != "all" and planned["test_type"] != scope:
                    continue
                if case_ids is not None and planned["case_id"] not in case_ids:
                    continue
                case = self.get("functional_cases", planned["case_id"])
                self.check_plan_case(case)
                if case["revision"] != planned["case_snapshot"]["revision"]:
                    raise ValidationError("计划用例已修订，请基于新修订创建测试计划；历史计划仍保留")
                script = next((s for s in self.list("ui_scripts") if s["case_id"] == case["id"]), None)
                if mode == 'automated' and 'script_versions' in data:
                    expected = data['script_versions']
                    if not isinstance(expected, dict) or case['id'] not in expected or expected[case['id']] != (script['version'] if script else None):
                        raise ValidationError('页面操作配置在确认后发生变化，请重新核对执行名单与地址')
                items.append({**copy.deepcopy(planned), "status": "pending", "note": "", "revision": 0,
                              "script_version": script["version"] if script else None, "history": []})
            if not items:
                raise ValidationError("所选测试范围内没有用例")
            run = {"id": identity("round"), "plan_id": plan_id, "release_id": plan["release_id"],
                   "project_id": plan["project_id"], "mode": mode, "scope": scope,
                   "executor": text(data, "executor", 80), "items": items,
                   "case_ids": [item["case_id"] for item in items],
                   "created_at": timestamp(), "status": "running" if mode == "automated" else "pending"}
            self.save("test_rounds", run)
            if mode == "automated":
                self.plan_executor.submit(self.execute_test_round, run["id"])
            return run

    def record_manual_result(self, round_id, case_id, data):
        with self.lock:
            run = self.get("test_rounds", round_id)
            if run["mode"] != "manual":
                raise ValidationError("自动化轮次结果由执行器记录，不能人工改写")
            item = next((i for i in run["items"] if i["case_id"] == case_id), None)
            if not item:
                raise ValidationError("该用例不在本轮测试范围")
            if data.get("revision") != item["revision"]:
                raise ValidationError("执行结果已被修改，请刷新后核对")
            status = data.get("status")
            if not isinstance(status, str) or status not in {"passed", "failed", "blocked", "skipped"}:
                raise ValidationError("请选择通过、失败、阻塞或跳过")
            note = text(data, "note", 4000, required=status != "passed")
            executor = text(data, "executor", 80)
            result = {"status": status, "note": note, "executor": executor, "at": timestamp()}
            item.update(result, revision=item["revision"] + 1)
            item["history"].append(result)
            return self.save("test_rounds", self.summarize_round(run))

    def update_round_item(self, round_id, case_id, **changes):
        with self.lock:
            run = self.get("test_rounds", round_id)
            item = next(i for i in run["items"] if i["case_id"] == case_id)
            item.update(changes)
            self.save("test_rounds", self.summarize_round(run))

    def execute_test_round(self, round_id):
        try:
            run = self.get("test_rounds", round_id)
            plan = self.get("test_plans", run["plan_id"])
            for item in run["items"]:
                try:
                    current = self.get("test_rounds", round_id)
                    if self.plan_stop.is_set() or current.get("cancel_requested"):
                        self.update_round_item(round_id, item["case_id"], status="blocked", note="本轮执行已停止")
                        continue
                    if item["script_version"] is None:
                        raise ValidationError("尚未配置页面操作，请配置后新建一轮自动化执行；也可新建手工轮次")
                    context = self.plan_execution_context(plan, item, round_id)
                    execution = self.create_functional_run(item["case_id"], {
                        "case_revision": item["case_snapshot"]["revision"], "script_version": item["script_version"]}, context=context)
                    self.update_round_item(round_id, item["case_id"], status="running", functional_run_id=execution["id"])
                    while execution["status"] in {"queued", "running"}:
                        current = self.get("test_rounds", round_id)
                        if self.plan_stop.is_set() or current.get("cancel_requested"):
                            self.cancel_functional_run(execution["id"])
                        time.sleep(0.2)
                        execution = self.get("functional_runs", execution["id"])
                    status = execution["status"] if execution["status"] in {"passed", "failed"} else "blocked"
                    self.update_round_item(round_id, item["case_id"], status=status,
                                           note=execution.get("error", "") or ("查看浏览器报告中的步骤结果" if status != "passed" else ""))
                except Exception as exc:
                    self.update_round_item(round_id, item["case_id"], status="blocked", note=str(exc)[:2000])
        except Exception:
            with self.lock:
                run = self.get("test_rounds", round_id)
                for item in run["items"]:
                    if item["status"] in {"pending", "running"}:
                        item.update(status="blocked", note="执行器异常，请重新创建一轮执行")
                self.save("test_rounds", self.summarize_round(run))

    def cancel_test_round(self, round_id):
        with self.lock:
            run = self.get("test_rounds", round_id)
            if run["mode"] == "automated" and run["status"] == "running":
                run["cancel_requested"] = True
                self.save("test_rounds", run)
            return run

    def shutdown_versions(self):
        self.plan_stop.set()
        self.plan_executor.shutdown(wait=True)
