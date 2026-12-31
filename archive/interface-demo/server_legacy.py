"""统一测试平台 Demo：仅依赖 Python 标准库。"""
from __future__ import annotations

import argparse
import copy
import json
import mimetypes
import re
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.request import Request, urlopen
from review_workflow import ReviewWorkflow, ValidationError

ROOT = Path(__file__).resolve().parent
COLLECTIONS = {"systems", "features", "environments", "endpoints", "cases", "plans", "workflows", "runs", "requirements", "functional_cases", "case_links"}
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
MAX_BODY = 2 * 1024 * 1024


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def uid(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def lookup(value, path):
    for part in str(path).removeprefix("$.").split("."):
        if isinstance(value, dict):
            value = value[part]
        elif isinstance(value, list) and part.isdigit():
            value = value[int(part)]
        else:
            raise KeyError(path)
    return value


def substitute(value, variables):
    if isinstance(value, dict):
        return {key: substitute(item, variables) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item, variables) for item in value]
    if not isinstance(value, str):
        return value
    def replace(match):
        key = (match.group(1) or match.group(2)).strip()
        if key not in variables:
            raise ValidationError(f"变量未定义：{key}")
        item = variables[key]
        return json.dumps(item, ensure_ascii=False) if isinstance(item, (dict, list)) else str(item)
    return re.sub(r"\$\{([^{}]+)\}|\{\{([^{}]+)\}\}", replace, value)


def masked_headers(headers):
    return {key: "••••••" if key.lower() in {"authorization", "cookie", "set-cookie", "x-api-key"} else value
            for key, value in headers.items()}


class Platform(ReviewWorkflow):
    def __init__(self, db_path, origin):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.origin = origin
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="test-run")
        self.lock = threading.RLock()
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS records (collection TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(collection,id))")
        if not self.list("systems"):
            self.seed()
        self.initialize_requirements()
        for env in self.list("environments"):
            parsed = urlparse(env.get("base_url", ""))
            if env["id"] in {"env-demo", "env-ops"} and parsed.hostname in {"127.0.0.1", "localhost"} and parsed.path in {"", "/"}:
                self.save("environments", {**env, "base_url": self.origin})
        for run in self.list("runs"):
            if run["status"] == "running":
                run.update(status="error", error="服务已重启，本次执行中断", finished_at=now())
                self.save("runs", run)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def list(self, collection):
        with self.connect() as db:
            rows = db.execute("SELECT payload FROM records WHERE collection=? ORDER BY rowid", (collection,)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def get(self, collection, record_id):
        if not isinstance(record_id, str) or not record_id:
            raise ValidationError("记录 ID 必须为非空字符串")
        with self.connect() as db:
            row = db.execute("SELECT payload FROM records WHERE collection=? AND id=?", (collection, record_id)).fetchone()
        if not row:
            raise ValidationError(f"未找到记录：{record_id}")
        return json.loads(row[0])

    def save(self, collection, value):
        with self.connect() as db:
            db.execute("INSERT INTO records VALUES (?,?,?) ON CONFLICT(collection,id) DO UPDATE SET payload=excluded.payload",
                       (collection, value["id"], json.dumps(value, ensure_ascii=False)))
        return value

    def seed(self):
        fixtures = {
            "systems": [
                {"id": "sys-location", "name": "定位管理系统", "code": "LOCATION", "description": "设备定位、在线状态与地图业务", "owner": "测试团队", "status": "active"},
                {"id": "sys-ops", "name": "运维管理系统", "code": "OPS", "description": "告警处理与设备巡检", "owner": "运维团队", "status": "active"}],
            "features": [
                {"id": "feature-login", "system_id": "sys-location", "module": "账号与权限", "name": "用户登录", "priority": "P0", "description": "验证账号登录与身份认证"},
                {"id": "feature-device", "system_id": "sys-location", "module": "设备管理", "name": "设备查询", "priority": "P0", "description": "按关键词查询定位设备"},
                {"id": "feature-ui", "system_id": "sys-location", "module": "设备管理", "name": "设备关注清单", "priority": "P1", "description": "页面登录、搜索并添加关注设备"},
                {"id": "feature-alarm", "system_id": "sys-ops", "module": "告警中心", "name": "告警列表", "priority": "P1", "description": "查询设备告警记录"}],
            "environments": [
                {"id": "env-demo", "system_id": "sys-location", "name": "本地演示环境", "base_url": self.origin, "variables": {"username": "demo", "password": "demo123"}},
                {"id": "env-ops", "system_id": "sys-ops", "name": "运维演示环境", "base_url": self.origin, "variables": {}}],
            "endpoints": [
                {"id": "endpoint-login", "system_id": "sys-location", "name": "账号登录", "method": "POST", "path": "/mock/login", "headers": {}, "body": {"username": "${username}", "password": "${password}"}},
                {"id": "endpoint-devices", "system_id": "sys-location", "name": "查询定位设备", "method": "GET", "path": "/mock/devices?keyword=定位", "headers": {"Authorization": "Bearer ${token}"}, "body": {}},
                {"id": "endpoint-alarms", "system_id": "sys-ops", "name": "查询告警列表", "method": "GET", "path": "/mock/alarms", "headers": {}, "body": {}}],
            "cases": [
                {"id": "case-login-query", "system_id": "sys-location", "feature_id": "feature-device", "name": "登录后查询定位设备", "type": "api", "priority": "P0", "description": "提取登录令牌，携带令牌查询设备并校验响应", "steps": [
                    {"name": "登录并提取令牌", "method": "POST", "path": "/mock/login", "body": {"username": "${username}", "password": "${password}"}, "extract": {"token": "data.token"}, "assertions": [{"type": "status", "expected": 200}, {"type": "json", "path": "code", "expected": 0}]},
                    {"name": "查询定位设备", "method": "GET", "path": "/mock/devices?keyword=定位", "headers": {"Authorization": "Bearer ${token}"}, "assertions": [{"type": "status", "expected": 200}, {"type": "json", "path": "data.items.0.name", "expected": "定位标签 A-01"}]}]},
                {"id": "case-invalid-login", "system_id": "sys-location", "feature_id": "feature-login", "name": "错误密码应被拒绝", "type": "api", "priority": "P0", "description": "验证错误密码返回401，预期拒绝也属于通过", "steps": [
                    {"name": "提交错误密码", "method": "POST", "path": "/mock/login", "body": {"username": "demo", "password": "wrong-password"}, "assertions": [{"type": "status", "expected": 401}, {"type": "json", "path": "code", "expected": 401}]}]},
                {"id": "case-intentional-failure", "system_id": "sys-location", "feature_id": "feature-device", "name": "断言失败示例", "type": "api", "priority": "P2", "description": "故意设置错误预期值，用于体验失败定位", "steps": [
                    {"name": "校验错误的健康状态预期", "method": "GET", "path": "/mock/health", "assertions": [{"type": "status", "expected": 200}, {"type": "json", "path": "data.status", "expected": "offline"}]}]},
                {"id": "case-ui", "system_id": "sys-location", "feature_id": "feature-ui", "name": "页面登录与设备关注", "type": "ui", "priority": "P1", "description": "真实打开内置网页，输入账号、搜索定位设备并加入关注清单", "steps": [{"name": "打开演示页面"}, {"name": "输入账号并登录"}, {"name": "搜索定位设备"}, {"name": "加入关注并校验数量"}]},
                {"id": "case-alarms", "system_id": "sys-ops", "feature_id": "feature-alarm", "name": "查询设备告警", "type": "api", "priority": "P1", "description": "读取运维演示告警并检查业务码", "steps": [
                    {"name": "查询告警列表", "method": "GET", "path": "/mock/alarms", "assertions": [{"type": "status", "expected": 200}, {"type": "json", "path": "code", "expected": 0}]}]}],
            "workflows": [
                {"id": "workflow-watch", "system_id": "sys-location", "name": "定位设备自动关注", "description": "登录系统，查询定位设备，并将首台设备加入关注清单。真实修改本地演示数据。", "environment_id": "env-demo", "steps": [
                    {"name": "登录获取令牌", "method": "POST", "path": "/mock/login", "body": {"username": "${username}", "password": "${password}"}, "extract": {"token": "data.token"}, "assertions": [{"type": "status", "expected": 200}]},
                    {"name": "查询并选取定位设备", "method": "GET", "path": "/mock/devices?keyword=定位", "headers": {"Authorization": "Bearer ${token}"}, "extract": {"device_id": "data.items.0.id"}, "assertions": [{"type": "status", "expected": 200}]},
                    {"name": "添加到关注清单", "method": "POST", "path": "/mock/watchlist", "headers": {"Authorization": "Bearer ${token}"}, "body": {"device_id": "${device_id}"}, "assertions": [{"type": "status", "expected": 200}, {"type": "json", "path": "code", "expected": 0}]}]}],
            "plans": [
                {"id": "plan-smoke", "name": "定位系统 · 冒烟测试", "description": "登录与设备查询的核心接口回归", "case_ids": ["case-login-query", "case-invalid-login"], "environment_id": "env-demo"},
                {"id": "plan-regression", "name": "定位系统 · 报告演示", "description": "包含一个故意失败的用例，演示断言问题定位", "case_ids": ["case-login-query", "case-invalid-login", "case-intentional-failure"], "environment_id": "env-demo"}]
        }
        for collection, values in fixtures.items():
            for value in values:
                self.save(collection, {**value, "created_at": now()})

    def validate(self, collection, value):
        if not isinstance(value.get("name"), str) or not value["name"].strip() or len(value["name"]) > 160:
            raise ValidationError("名称不能为空，且不能超过160个字符")
        value["name"] = value["name"].strip()
        if collection in {"features", "environments", "endpoints", "cases", "workflows"}:
            self.get("systems", value.get("system_id", ""))
        if collection == "environments":
            if not isinstance(value.get("base_url"), str):
                raise ValidationError("环境地址必须是字符串")
            parsed = urlparse(value.get("base_url", ""))
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValidationError("环境地址必须为完整的 HTTP 或 HTTPS 地址")
            if not isinstance(value.get("variables", {}), dict):
                raise ValidationError("环境变量必须是 JSON 对象")
        if collection == "endpoints":
            self.validate_step(value)
        if collection in {"cases", "workflows"}:
            if collection == "cases" and value.get("type") not in {"api", "ui"}:
                raise ValidationError("用例类型必须为 api 或 ui")
            if value.get("feature_id"):
                feature = self.get("features", value["feature_id"])
                if feature["system_id"] != value["system_id"]:
                    raise ValidationError("功能点与用例必须属于同一系统")
            steps = value.get("steps")
            if not isinstance(steps, list) or not steps or len(steps) > 50:
                raise ValidationError("用例必须包含1至50个步骤")
            if collection == "workflows" or value["type"] == "api":
                for step in steps:
                    self.validate_step(step)
            if collection == "workflows":
                env = self.get("environments", value.get("environment_id", ""))
                if env["system_id"] != value["system_id"]:
                    raise ValidationError("业务流程与环境必须属于同一系统")
        if collection == "plans":
            env = self.get("environments", value.get("environment_id", ""))
            ids = value.get("case_ids")
            if not isinstance(ids, list) or not ids or len(ids) > 100:
                raise ValidationError("测试计划必须选择1至100条用例")
            if any(not isinstance(item, str) for item in ids) or len(set(ids)) != len(ids):
                raise ValidationError("测试计划不能包含重复或无效的用例 ID")
            for case_id in ids:
                case = self.get("cases", case_id)
                if case["system_id"] != env["system_id"]:
                    raise ValidationError("计划中的用例与执行环境必须属于同一系统")
                if case["type"] != "api":
                    raise ValidationError("Demo 的批量计划支持接口用例；页面用例请单独运行")

    def validate_step(self, step):
        if not isinstance(step, dict):
            raise ValidationError("步骤必须为 JSON 对象")
        if not isinstance(step.get("method", "GET"), str) or step.get("method", "GET").upper() not in METHODS:
            raise ValidationError("请求方法不受支持")
        if not isinstance(step.get("path"), str) or not step["path"].startswith("/") or step["path"].startswith("//"):
            raise ValidationError("接口路径必须以单个 / 开头")
        if not isinstance(step.get("headers", {}), dict):
            raise ValidationError("请求头必须为 JSON 对象")
        if not isinstance(step.get("extract", {}), dict):
            raise ValidationError("提取变量必须为 JSON 对象")
        assertions = step.get("assertions", [])
        if not isinstance(assertions, list):
            raise ValidationError("断言必须为数组")
        for assertion in assertions:
            if not isinstance(assertion, dict) or assertion.get("type") not in {"status", "json", "contains"}:
                raise ValidationError("断言类型支持 status、json 和 contains")
            if "expected" not in assertion:
                raise ValidationError("断言必须包含 expected")
            if assertion["type"] == "json" and not isinstance(assertion.get("path"), str):
                raise ValidationError("JSON断言必须包含字段路径 path")

    def write_record(self, collection, data, record_id=None):
        with self.lock:
            return self._write_record(collection, data, record_id)

    def _write_record(self, collection, data, record_id=None):
        if collection in {"requirements", "functional_cases", "case_links"}:
            return self.write_review_record(collection, data, record_id)
        if collection not in COLLECTIONS - {"runs"}:
            raise ValidationError("该数据类型不可编辑")
        previous = self.get(collection, record_id) if record_id else {}
        value = {**previous, **data, "id": record_id or uid(collection[:-1]), "updated_at": now()}
        value.setdefault("created_at", now())
        self.validate(collection, value)
        if collection == "cases" and any(link["interface_case_id"] == record_id for link in self.list("case_links")):
            if value.get("system_id") != previous.get("system_id") or value.get("type") != "api":
                raise ValidationError("已有功能关联的接口用例不能更换系统或改成页面用例")
        return self.save(collection, value)

    def create_run(self, data, ui=False):
        with self.lock:
            self.expire_ui_runs()
            if sum(run["status"] == "running" for run in self.list("runs")) >= 8:
                raise ValidationError("当前运行任务较多，请稍后再试")
            workflow = self.get("workflows", data["workflow_id"]) if data.get("workflow_id") else None
            plan = self.get("plans", data["plan_id"]) if data.get("plan_id") else None
            ids = [workflow["id"]] if workflow else [data.get("case_id")] if ui else data.get("case_ids", plan.get("case_ids") if plan else None)
            if not isinstance(ids, list) or not ids or len(ids) > 100 or any(not isinstance(item, str) for item in ids) or len(set(ids)) != len(ids):
                raise ValidationError("请选择1至100条不重复的用例")
            cases = [{**workflow, "type": "api"}] if workflow else [self.get("cases", case_id) for case_id in ids]
            env_id = data.get("environment_id") or (workflow.get("environment_id") if workflow else plan.get("environment_id") if plan else "env-demo")
            env = self.get("environments", env_id)
            for case in cases:
                if case["system_id"] != env["system_id"]:
                    raise ValidationError("用例与执行环境必须属于同一系统")
                if case["type"] != ("ui" if ui else "api"):
                    raise ValidationError("页面用例请通过页面自动化入口运行")
            if ui and cases[0]["id"] != "case-ui":
                raise ValidationError("Demo 暂仅支持预置的内置页面流程；自定义页面流程待接执行器")
            if ui and env["base_url"].rstrip("/") != self.origin:
                raise ValidationError("内置页面演示请使用本地演示环境")
            run = {"id": uid("run"), "kind": "business" if workflow else "test", "workflow_id": workflow["id"] if workflow else None, "name": plan["name"] if plan else cases[0]["name"] if len(cases) == 1 else f"批量执行 · {len(cases)} 条用例",
                   "status": "running", "created_at": now(), "environment_id": env_id, "environment_name": env["name"], "plan_id": plan["id"] if plan else None,
                   "case_ids": ids, "results": [], "duration_ms": 0, "total": len(cases), "passed": 0, "failed": 0,
                   "case_snapshots": copy.deepcopy(cases), "environment_snapshot": {**env, "variables": {key: "••••••" for key in env.get("variables", {})}}}
            if ui:
                run["expires_at"] = time.time() + 120
            self.save("runs", run)
            if plan:
                self.save("plans", {**plan, "last_run_id": run["id"]})
            if not ui:
                self.executor.submit(self.execute_run, copy.deepcopy(run), cases, env)
            return run

    def expire_ui_runs(self):
        with self.lock:
            for run in self.list("runs"):
                if run["status"] == "running" and run.get("expires_at", float("inf")) <= time.time():
                    case = run["case_snapshots"][0]
                    error = "页面任务超过2分钟未回传结果，已结束。请重新运行页面用例。"
                    run.update(status="error", failed=1, duration_ms=120000, finished_at=now(), error=error,
                               results=[{"case_id": case["id"], "name": case["name"], "type": "ui", "status": "error", "duration_ms": 120000,
                                         "steps": [{"name": "等待页面执行结果", "status": "error", "error": error, "duration_ms": 120000}]}])
                    self.save("runs", run)

    def execute_run(self, run, cases, env):
        start = time.monotonic()
        try:
            for case in cases:
                result = self.execute_case(case, env)
                run["results"].append(result)
                run["passed"] += result["status"] == "passed"
                run["failed"] += result["status"] != "passed"
                run["duration_ms"] = round((time.monotonic() - start) * 1000)
                self.save("runs", run)
            statuses = [item["status"] for item in run["results"]]
            run["status"] = "error" if "error" in statuses else "failed" if run["failed"] else "passed"
        except Exception as exc:
            run.update(status="error", error=str(exc))
        finally:
            run.update(duration_ms=round((time.monotonic() - start) * 1000), finished_at=now())
            self.save("runs", run)

    def execute_case(self, case, env):
        start = time.monotonic()
        result = {"case_id": case["id"], "name": case["name"], "type": "api", "status": "passed", "steps": []}
        variables = copy.deepcopy(env.get("variables", {}))
        blocked = False
        for step in case["steps"]:
            if blocked:
                result["steps"].append({"name": step.get("name", step["path"]), "status": "skipped", "duration_ms": 0, "error": "前置步骤未通过"})
                continue
            detail = self.execute_step(step, env, variables)
            result["steps"].append(detail)
            if detail["status"] != "passed":
                result["status"] = detail["status"]
                blocked = True
        result["duration_ms"] = round((time.monotonic() - start) * 1000)
        return result

    def execute_step(self, step, env, variables):
        start = time.monotonic()
        detail = {"name": step.get("name", step["path"]), "status": "passed", "assertions": []}
        try:
            resolved = substitute(step, variables)
            method = resolved.get("method", "GET").upper()
            url = quote(env["base_url"].rstrip("/") + resolved["path"], safe=":/?&=%+#@!$'()*+,;~-._")
            headers = {str(key): str(value) for key, value in resolved.get("headers", {}).items()}
            payload = None
            if method not in {"GET", "HEAD"} and "body" in resolved:
                payload = json.dumps(resolved["body"], ensure_ascii=False).encode("utf-8")
                headers.setdefault("Content-Type", "application/json")
            detail["request"] = {"method": method, "url": url, "headers": masked_headers(headers), "body": resolved.get("body")}
            request = Request(url, data=payload, headers=headers, method=method)
            try:
                response = urlopen(request, timeout=8)
            except HTTPError as exc:
                response = exc
            with response:
                raw = response.read(MAX_BODY + 1)
                if len(raw) > MAX_BODY:
                    raise ValidationError("响应超过2MB，Demo已停止读取")
                body_text = raw.decode("utf-8", errors="replace")
                try:
                    body = json.loads(body_text)
                except json.JSONDecodeError:
                    body = body_text
                status = response.status if hasattr(response, "status") else response.code
                detail["response"] = {"status": status, "headers": masked_headers(dict(response.headers)), "body": body}
            for assertion in resolved.get("assertions", []):
                actual = None
                error = ""
                try:
                    actual = status if assertion["type"] == "status" else lookup(body, assertion["path"]) if assertion["type"] == "json" else body_text
                    passed = str(assertion["expected"]) in actual if assertion["type"] == "contains" else type(actual) is type(assertion["expected"]) and actual == assertion["expected"]
                except (KeyError, IndexError, TypeError) as exc:
                    passed, error = False, f"响应字段不存在：{assertion.get('path', '')}"
                detail["assertions"].append({**assertion, "actual": actual, "status": "passed" if passed else "failed", "error": error})
                if not passed:
                    detail["status"] = "failed"
            if detail["status"] == "passed":
                extracted = {}
                for key, path in resolved.get("extract", {}).items():
                    try:
                        extracted[key] = lookup(body, path)
                    except (KeyError, IndexError, TypeError):
                        raise ValidationError(f"变量提取失败：{key}，响应路径：{path}")
                variables.update(extracted)
                detail["extracted"] = {key: "已提取" for key in extracted}
        except (URLError, TimeoutError, OSError, ValidationError, ValueError, TypeError) as exc:
            detail.update(status="error", error=str(exc))
        detail["duration_ms"] = round((time.monotonic() - start) * 1000)
        return detail

    def complete_ui(self, run_id, data):
        with self.lock:
            run = self.get("runs", run_id)
            if run["status"] != "running" or len(run["case_snapshots"]) != 1 or run["case_snapshots"][0]["type"] != "ui":
                raise ValidationError("该页面任务不可重复提交，或任务类型不匹配")
            if data.get("status") not in {"passed", "failed", "error"}:
                raise ValidationError("执行结果状态不正确")
            steps = data.get("steps")
            if not isinstance(steps, list) or not steps or len(steps) > 50 or any(not isinstance(step, dict) for step in steps):
                raise ValidationError("请提交实际执行步骤")
            if data["status"] == "passed" and (len(steps) < 4 or any(step.get("status") != "passed" for step in steps)):
                raise ValidationError("通过报告需要包含全部通过的四个页面步骤")
            duration = data.get("duration_ms", 0)
            if not isinstance(duration, (int, float)) or duration < 0:
                raise ValidationError("执行耗时不正确")
            case = run["case_snapshots"][0]
            result = {"case_id": case["id"], "name": case["name"], "type": "ui", "status": data["status"], "steps": steps, "duration_ms": duration}
            if data.get("error"):
                result["error"] = str(data["error"])
            run.update(status=data["status"], results=[result], duration_ms=duration, passed=int(data["status"] == "passed"), failed=int(data["status"] != "passed"), finished_at=now())
            return self.save("runs", run)


class DemoServer(ThreadingHTTPServer):
    daemon_threads = True


def build_server(host="127.0.0.1", port=8765, db_path=None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "YanZhiDemo/1.0"

        def log_message(self, fmt, *args):
            if len(args) > 1 and str(args[1]).startswith("5"):
                super().log_message(fmt, *args)

        @property
        def platform(self):
            return self.server.platform

        def send_json(self, value, status=200):
            encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(encoded)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ValidationError("请求长度不正确")
            if length < 0 or length > MAX_BODY:
                raise ValidationError("请求体不得超过2MB")
            try:
                value = json.loads(self.rfile.read(length)) if length else {}
            except (json.JSONDecodeError, UnicodeDecodeError):
                raise ValidationError("请求体不是合法的 JSON")
            if not isinstance(value, dict):
                raise ValidationError("请求体必须为 JSON 对象")
            return value

        def do_GET(self):
            self.dispatch("GET")

        def do_POST(self):
            self.dispatch("POST")

        def do_PUT(self):
            self.dispatch("PUT")

        def dispatch(self, method):
            try:
                parsed = urlparse(self.path)
                path = parsed.path.rstrip("/") or "/"
                if path.startswith("/mock/"):
                    self.mock(method, path, parsed.query)
                elif path.startswith("/api/"):
                    self.api(method, path)
                elif method == "GET":
                    self.static(path)
                else:
                    self.send_json({"error": "未找到路由"}, 404)
            except ValidationError as exc:
                self.send_json({"error": str(exc)}, 400)
            except Exception as exc:
                self.log_error("request error: %s", exc)
                self.send_json({"error": "服务处理异常，请查看服务日志"}, 500)

        def api(self, method, path):
            self.platform.expire_ui_runs()
            parts = path.strip("/").split("/")
            if method == "POST" and path == "/api/reviews":
                self.send_json(self.platform.review_cases(self.read_json()))
                return
            if method == "POST" and len(parts) == 4 and parts[1] == "requirements" and parts[3] == "generate":
                self.send_json(self.platform.generate_functional_cases(parts[2], self.read_json()), 201)
                return
            if method == "PUT" and len(parts) == 4 and parts[1] == "functional_cases" and parts[3] == "links":
                self.send_json(self.platform.replace_case_links(parts[2], self.read_json()))
                return
            if method == "GET" and path == "/api/bootstrap":
                self.send_json({key: self.platform.list(key) for key in sorted(COLLECTIONS)})
                return
            if method == "POST" and path in {"/api/runs", "/api/ui-runs"}:
                self.send_json(self.platform.create_run(self.read_json(), ui=path == "/api/ui-runs"), 201)
                return
            if method == "POST" and len(parts) == 4 and parts[1] == "ui-runs" and parts[3] == "complete":
                self.send_json(self.platform.complete_ui(parts[2], self.read_json()))
                return
            collection = parts[1] if len(parts) >= 2 else ""
            if collection not in COLLECTIONS:
                self.send_json({"error": "未找到路由"}, 404)
                return
            if method == "GET" and len(parts) in {2, 3}:
                self.send_json(self.platform.get(collection, parts[2]) if len(parts) == 3 else self.platform.list(collection))
            elif method == "POST" and len(parts) == 2:
                self.send_json(self.platform.write_record(collection, self.read_json()), 201)
            elif method == "PUT" and len(parts) == 3:
                self.send_json(self.platform.write_record(collection, self.read_json(), parts[2]))
            else:
                self.send_json({"error": "未找到路由"}, 404)

        def mock(self, method, path, query):
            if path == "/mock/login" and method == "POST":
                data = self.read_json()
                if data.get("username") == "demo" and data.get("password") == "demo123":
                    self.send_json({"code": 0, "message": "登录成功", "data": {"token": "demo-token", "user": {"name": "演示用户"}}})
                else:
                    self.send_json({"code": 401, "message": "用户名或密码错误", "data": None}, 401)
            elif path == "/mock/devices" and method == "GET":
                if self.headers.get("Authorization") != "Bearer demo-token":
                    self.send_json({"code": 401, "message": "请先登录", "data": None}, 401)
                    return
                keyword = parse_qs(query).get("keyword", [""])[0]
                items = [{"id": "device-001", "name": "定位标签 A-01", "status": "online"}, {"id": "device-002", "name": "定位基站 B-02", "status": "online"}, {"id": "device-003", "name": "巡检终端 C-03", "status": "offline"}]
                items = [item for item in items if keyword.lower() in item["name"].lower()]
                self.send_json({"code": 0, "data": {"items": items, "total": len(items)}})
            elif path == "/mock/health" and method == "GET":
                self.send_json({"code": 0, "data": {"status": "online"}})
            elif path == "/mock/watchlist" and method in {"GET", "POST"}:
                if self.headers.get("Authorization") != "Bearer demo-token":
                    self.send_json({"code": 401, "message": "请先登录"}, 401)
                    return
                if method == "POST":
                    data = self.read_json()
                    if data.get("device_id") not in {"device-001", "device-002", "device-003"}:
                        self.send_json({"code": 400, "message": "设备不存在"}, 400)
                        return
                    self.platform.save("watchlist", {"id": data["device_id"], "device_id": data["device_id"], "name": {"device-001": "定位标签 A-01", "device-002": "定位基站 B-02", "device-003": "巡检终端 C-03"}[data["device_id"]], "created_at": now()})
                items = self.platform.list("watchlist")
                self.send_json({"code": 0, "data": {"items": items, "total": len(items)}})
            elif path == "/mock/alarms" and method == "GET":
                self.send_json({"code": 0, "data": {"items": [{"id": "alarm-001", "name": "设备离线", "level": "warning"}], "total": 1}})
            else:
                self.send_json({"error": "未找到演示接口"}, 404)

        def static(self, path):
            relative = "index.html" if path == "/" else "demo.html" if path == "/demo" else unquote(path).lstrip("/")
            web_root = (ROOT / "web").resolve()
            target = (web_root / relative).resolve()
            if not target.is_relative_to(web_root) or not target.is_file():
                self.send_json({"error": "文件不存在"}, 404)
                return
            raw = target.read_bytes()
            mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") or mime in {"application/javascript"} else ""))
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

    server = DemoServer((host, port), Handler)
    actual_port = server.server_address[1]
    server.platform = Platform(db_path or ROOT / "data" / "platform.db", f"http://127.0.0.1:{actual_port}")
    return server


def main():
    parser = argparse.ArgumentParser(description="启动统一测试平台 Demo")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="启动后打开浏览器")
    args = parser.parse_args()
    try:
        server = build_server(port=args.port)
    except OSError as exc:
        if args.open:
            try:
                with urlopen(f"http://127.0.0.1:{args.port}/api/bootstrap", timeout=2) as response:
                    if response.headers.get("Server", "").startswith("YanZhiDemo/"):
                        import webbrowser
                        print(f"Demo 已在运行，正在打开：http://127.0.0.1:{args.port}", flush=True)
                        webbrowser.open(f"http://127.0.0.1:{args.port}")
                        return
            except (OSError, URLError):
                pass
        parser.exit(1, f"启动失败：端口 {args.port} 可能已被占用。可使用 --port 指定其他端口。详情：{exc}\n")
    print(f"验知 · 测试工作台已启动：http://127.0.0.1:{server.server_address[1]}", flush=True)
    print("仅监听本机。按 Ctrl+C 停止服务。", flush=True)
    if args.open:
        import webbrowser
        webbrowser.open(f"http://127.0.0.1:{server.server_address[1]}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.platform.executor.shutdown(wait=True)


if __name__ == "__main__":
    main()
