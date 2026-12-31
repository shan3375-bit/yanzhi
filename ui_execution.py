"""独立浏览器执行功能用例；执行结果不修改人工审核结论。"""
import copy
import importlib.util
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlparse

from review_workflow import ValidationError, identity, text, timestamp
from test_addresses import http_url, page_entry, resolve_entry

ACTIONS = {"open", "fill", "click", "select", "check", "assert_text", "assert_visible", "assert_count", "assert_url"}
ASSERTIONS = {"assert_text", "assert_visible", "assert_count", "assert_url"}


def browser_channel():
    return os.environ.get("YANZHI_BROWSER_CHANNEL", "msedge")


def demo_steps():
    return [
        {"name": "输入演示用户名", "action": "fill", "selector": "#username", "value": "demo"},
        {"name": "输入演示密码", "action": "fill", "selector": "#password", "value": "demo123", "secret": True},
        {"name": "登录", "action": "click", "selector": "#login-button"},
        {"name": "校验登录后设备页", "action": "assert_visible", "selector": "#app-panel"},
        {"name": "输入关键词", "action": "fill", "selector": "#search-input", "value": "定位"},
        {"name": "查询设备", "action": "click", "selector": "#search-button"},
        {"name": "校验匹配设备数量", "action": "assert_count", "selector": "#device-list .device", "value": "2"},
        {"name": "校验设备名称", "action": "assert_text", "selector": "#device-list", "value": "定位标签 A-01"},
        {"name": "关注首台设备", "action": "click", "selector": '[data-device-id="device-001"]'},
        {"name": "校验关注数量", "action": "assert_text", "selector": "#watch-count", "value": "1"},
    ]


def scrub_script(script):
    result = copy.deepcopy(script)
    for step in result.get("steps", []):
        if step.get("secret") or "password" in step.get("selector", "").lower():
            step["value"] = "••••••"
    return result


class UIExecution:
    def initialize_execution(self):
        self.ui_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="functional-ui")
        self.ui_cancellations = {}
        self.evidence_root = Path(self.db_path).parent / "ui-evidence"
        for run in self.list("functional_runs"):
            if run["status"] in {"queued", "running"}:
                run.update(status="error", error="服务重启，执行已中断", finished_at=timestamp())
                self.save("functional_runs", run)

    def automation_status(self):
        return {"available": importlib.util.find_spec("playwright") is not None, "browser_channel": browser_channel(),
                "demo_url": self.origin + "/functional-demo", "demo_steps": demo_steps()}

    def save_automation(self, case_id, data):
        with self.lock:
            case = self.get("functional_cases", case_id)
            if type(data.get("case_revision")) is not int or data["case_revision"] != case["revision"]:
                raise ValidationError("用例版本已变化，请刷新后核对操作和预期")
            url = page_entry(data.get('base_url', ''))
            steps = data.get("steps")
            if not isinstance(steps, list) or not 1 <= len(steps) <= 40 or any(not isinstance(s, dict) for s in steps):
                raise ValidationError("请配置1至40个页面操作，至少包含一个结果校验")
            clean = []
            for step in steps:
                action = step.get("action")
                if not isinstance(action, str) or action not in ACTIONS:
                    raise ValidationError("不支持的页面操作")
                value = {"name": text(step, "name", 160), "action": action, "secret": step.get("secret") is True,
                         "selector": text(step, "selector", 1000, required=action not in {"open", "assert_url"}),
                         "value": text(step, "value", 8000, required=action in {"open", "assert_text", "assert_url", "assert_count"})}
                if action == "assert_count" and (not value["value"].isdigit() or int(value["value"]) > 10000):
                    raise ValidationError("元素数量必须为0至10000的整数")
                if action == "open":
                    http_url(urljoin('https://relative.invalid/', value['value']), '打开页面步骤', required=True)
                clean.append(value)
            if not any(s["action"] in ASSERTIONS for s in clean):
                raise ValidationError("至少配置一个结果校验，不能只执行点击和输入就判定通过")
            timeout = data.get("timeout_ms", 5000)
            if type(timeout) is not int or not 1000 <= timeout <= 15000:
                raise ValidationError("单步等待时间需为1000至15000毫秒")
            old = next((s for s in self.list("ui_scripts") if s["case_id"] == case_id), {})
            if data.get("script_version", 0) != old.get("version", 0):
                raise ValidationError("自动化配置已变化，请刷新后重新打开配置")
            # 删除后重建也保持版本递增，避免旧的执行确认匹配到不同的新配置。
            with self.connect() as db:
                key = 'script:' + case_id
                row = db.execute("SELECT value FROM record_counters WHERE name=?", (key,)).fetchone()
                version = max(old.get("version", 0), row[0] if row else 0) + 1
                db.execute("INSERT INTO record_counters VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (key, version))
            script = {"id": case_id, "case_id": case_id, "case_revision": case["revision"], "version": version,
                      "base_url": url, "steps": clean, "timeout_ms": timeout, "updated_at": timestamp()}
            return self.save("ui_scripts", script)

    def prepared_functional_script(self, case_id, data, context=None):
        with self.lock:
            case = self.get("functional_cases", case_id)
            requirement = self.get("requirements", case["requirement_id"]) if case.get("requirement_id") else None
            if case["review_status"] != "approved" or case["source_stale"] or (requirement and case["requirement_version"] != requirement["version"]):
                raise ValidationError("只有审核通过且需求版本有效的功能用例可以执行")
            script = self.get("ui_scripts", case_id)
            if context:
                if context.get('system_id', case['system_id']) != case['system_id']:
                    raise ValidationError('执行地址所属系统与用例不一致')
                script = copy.deepcopy(script)
                script['entry_path'] = script.get('base_url', '')
                script['base_url'] = resolve_entry(context.get('target_url', ''), script.get('base_url', ''))
                for step in script['steps']:
                    if step['action'] != 'open':
                        continue
                    destination = http_url(urljoin(script['base_url'], step['value']), '打开页面步骤', required=True)
                    def origin(url):
                        parsed = urlparse(url)
                        return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == 'https' else 80)
                    if origin(destination) != origin(script['base_url']):
                        raise ValidationError('打开页面步骤指向其他系统地址，请改为本系统的相对路径后重新执行')
            else:
                http_url(script.get('base_url', ''), '独立执行的起始地址', required=True)
            if script["case_revision"] != case["revision"]:
                raise ValidationError("用例已修订，请核对并保存当前版本的页面操作配置")
            if data.get("case_revision") != case["revision"] or data.get("script_version") != script["version"]:
                raise ValidationError("用例或自动化配置已变化，请刷新后重试")
            return case, script

    def create_functional_run(self, case_id, data, context=None):
        with self.lock:
            if not self.automation_status()["available"]:
                raise ValidationError("浏览器执行器尚未安装，请按 README 安装依赖后重启工作台")
            case, script = self.prepared_functional_script(case_id, data, context)
            active = [r for r in self.list("functional_runs") if r["status"] in {"queued", "running"}]
            if any(r["case_id"] == case_id for r in active):
                raise ValidationError("该用例正在执行，请等待完成或停止当前执行")
            if len(active) >= 4:
                raise ValidationError("当前执行任务较多，请稍后再试")
            run = {"id": identity("frun"), "case_id": case_id, "name": case["name"], "system_id": case["system_id"],
                   "status": "queued", "created_at": timestamp(), "case_revision": case["revision"], "script_version": script["version"],
                   "case_snapshot": copy.deepcopy(case), "script_snapshot": scrub_script(script), "steps": [], "duration_ms": 0}
            if context:
                run["test_context"] = copy.deepcopy(context)
            self.save("functional_runs", run)
            cancel = threading.Event()
            self.ui_cancellations[run["id"]] = cancel
            self.ui_executor.submit(self.execute_functional_run, copy.deepcopy(run), copy.deepcopy(script), cancel)
            return run

    def cancel_functional_run(self, run_id):
        with self.lock:
            run = self.get("functional_runs", run_id)
            if run["status"] in {"queued", "running"}:
                event = self.ui_cancellations.get(run_id)
                if event:
                    event.set()
            return {"requested": run["status"] in {"queued", "running"}, "run_id": run_id}

    def execute_functional_run(self, run, script, cancel):
        start = time.monotonic()
        browser = None
        # 所有输入值都从错误日志中剔除；口令在配置快照中隐藏。
        sensitive = [s["value"] for s in script["steps"] if s["action"] == "fill" and s["value"]]

        def message(error):
            result = str(error)
            for value in sorted(sensitive, key=len, reverse=True):
                result = result.replace(value, "••••••")
            return result[:2000]

        def persist():
            run["duration_ms"] = round((time.monotonic() - start) * 1000)
            self.save("functional_runs", run)

        try:
            if cancel.is_set():
                run["status"] = "cancelled"
                return
            from playwright.sync_api import sync_playwright, expect
            run.update(status="running", started_at=timestamp())
            persist()
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True, channel=browser_channel())
                context = browser.new_context(viewport={"width": 1280, "height": 800}, locale="zh-CN", accept_downloads=False)
                page = context.new_page()
                page.set_default_timeout(script["timeout_ms"])
                page.set_default_navigation_timeout(15000)
                expect.set_options(timeout=script["timeout_ms"])
                all_steps = [{"name": "打开目标页面", "action": "open", "value": script["base_url"]}] + script["steps"]
                for step in all_steps:
                    if cancel.is_set():
                        run["status"] = "cancelled"
                    if time.monotonic() - start > 180 and run["status"] == "running":
                        run.update(status="error", error="本次执行超过3分钟，已结束")
                    if run["status"] != "running":
                        run["steps"].append({"name": step["name"], "action": step["action"], "status": "skipped"})
                        continue
                    item = {"name": step["name"], "action": step["action"], "status": "running", "selector": step.get("selector", "")}
                    run["steps"].append(item)
                    persist()
                    step_start = time.monotonic()
                    try:
                        locator = page.locator(step["selector"]) if step.get("selector") else None
                        action, value = step["action"], step.get("value", "")
                        if action == "open":
                            destination = urljoin(script["base_url"], value)
                            response = page.goto(destination, wait_until="domcontentloaded")
                            if response and response.status >= 400:
                                raise RuntimeError(f"页面返回 HTTP {response.status}")
                            item["actual"] = "页面已打开：" + page.url
                        elif action == "fill":
                            if locator.get_attribute("type") == "password":
                                for snapshot_step in run["script_snapshot"]["steps"]:
                                    if snapshot_step["selector"] == step["selector"]:
                                        snapshot_step.update(secret=True, value="••••••")
                            locator.fill(value)
                            item["actual"] = "已输入配置内容"
                        elif action == "click":
                            locator.click()
                            item["actual"] = "已点击目标元素"
                        elif action == "select":
                            locator.select_option(value)
                            item["actual"] = "已选择配置选项"
                        elif action == "check":
                            locator.check()
                            item["actual"] = "已勾选目标元素"
                        elif action == "assert_text":
                            item["expected"] = "包含文本：" + value
                            expect(locator).to_contain_text(value)
                            item["actual"] = locator.inner_text()[:3000]
                        elif action == "assert_visible":
                            item["expected"] = "目标元素可见"
                            expect(locator).to_be_visible()
                            item["actual"] = "目标元素可见"
                        elif action == "assert_count":
                            item["expected"] = "元素数量：" + value
                            expect(locator).to_have_count(int(value))
                            item["actual"] = "元素数量：" + str(locator.count())
                        elif action == "assert_url":
                            item["expected"] = "页面地址：" + urljoin(script["base_url"], value)
                            expect(page).to_have_url(urljoin(script["base_url"], value))
                            item["actual"] = page.url
                        item["status"] = "passed"
                    except Exception as exc:
                        item.update(status="failed", error=message(exc))
                        try:
                            if step["action"] == "assert_count":
                                item["actual"] = "元素数量：" + str(locator.count())
                            elif step["action"] == "assert_text":
                                item["actual"] = locator.inner_text(timeout=500)[:3000]
                        except Exception:
                            pass
                        run["status"] = "failed"
                    item["duration_ms"] = round((time.monotonic() - step_start) * 1000)
                    persist()
                if cancel.is_set():
                    run["status"] = "cancelled"
                elif run["status"] == "running":
                    run["status"] = "passed"
                try:
                    self.evidence_root.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(self.evidence_root / (run["id"] + ".png")), full_page=True, timeout=5000)
                    run["screenshot"] = True
                except Exception:
                    run["evidence_warning"] = "截图未保存，步骤结果已记录"
                browser.close()
                browser = None
        except Exception as exc:
            run.update(status="cancelled" if cancel.is_set() else "error", error=message(exc))
        finally:
            run["finished_at"] = timestamp()
            persist()
            with self.lock:
                self.ui_cancellations.pop(run["id"], None)

    def shutdown_execution(self):
        for event in list(self.ui_cancellations.values()):
            event.set()
        self.ui_executor.shutdown(wait=True)
