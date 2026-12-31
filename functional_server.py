"""功能用例工作台：需求审核、项目版本与功能测试执行。"""
from __future__ import annotations

import argparse
import json
import mimetypes
import sqlite3
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import urlopen

from review_workflow import ReviewWorkflow, ValidationError, identity, text, timestamp
from ui_execution import UIExecution
from case_import import CaseImport, template_bytes
from version_management import VersionManagement
from test_addresses import http_url
from record_management import RecordManagement

ROOT = Path(__file__).resolve().parent
COLLECTIONS = {"systems", "requirements", "functional_cases", "ui_scripts", "functional_runs", "projects", "releases", "test_plans", "test_rounds"}
STATIC_FILES = {"index.html", "app.js", "review.js", "review-workspace.js", "automation.js", "case-import.js", "versions.js", "functional-demo.html", "styles.css", "refinements.css"}
MAX_BODY = 2 * 1024 * 1024
API_VERSION = "plan-workflow-5"


class Platform(ReviewWorkflow, UIExecution, CaseImport, VersionManagement, RecordManagement):
    def __init__(self, db_path, origin, seed_demo=False):
        self.db_path = str(db_path)
        self.origin = origin
        self.lock = threading.RLock()
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE IF NOT EXISTS records (collection TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(collection,id))")
            db.execute("CREATE TABLE IF NOT EXISTS record_counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
        if seed_demo and not self.list("systems"):
            for value in [
                {"id": "sys-location", "name": "定位管理系统", "code": "LOCATION", "owner": "测试团队", "description": "设备定位、查询与关注功能"},
                {"id": "sys-ops", "name": "运维管理系统", "code": "OPS", "owner": "运维团队", "description": "告警处理与设备巡检功能"},
            ]:
                self.save("systems", {**value, "created_at": timestamp()})
        if seed_demo:
            self.initialize_requirements()
        self.initialize_execution()
        self.initialize_versions()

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
        self.save_many([(collection, value)])
        return value

    def write_record(self, collection, data, record_id=None):
        if collection in {"projects", "releases"}:
            return self.write_version_record(collection, data, record_id)
        if collection not in {"systems", "requirements", "functional_cases"}:
            raise ValidationError("不支持的数据类型")
        with self.lock:
            if collection != "systems":
                return self.write_review_record(collection, data, record_id)
            previous = self.get("systems", record_id) if record_id else {}
            value = {"id": record_id or identity("sys"), "name": text(data, "name", 160),
                     "code": text(data, "code", 80, required=False), "owner": text(data, "owner", 80, required=False),
                     "description": text(data, "description", 4000, required=False),
                     "created_at": previous.get("created_at", timestamp()), "updated_at": timestamp()}
            value['default_test_url'] = http_url(data.get('default_test_url', previous.get('default_test_url', '')), '系统默认测试地址')
            return self.save("systems", value)


def build_server(host="127.0.0.1", port=8765, db_path=None, seed_demo=False):
    class FunctionalServer(ThreadingHTTPServer):
        # Windows 下 SO_REUSEADDR 会允许另一进程绑定同一地址，不能用它判断旧服务是否仍在运行。
        allow_reuse_address = False

        def server_close(self):
            if hasattr(self, 'platform'):
                self.platform.shutdown_versions()
                self.platform.shutdown_execution()
            super().server_close()

    class Handler(BaseHTTPRequestHandler):
        server_version = "YanZhiDemo/2.0"

        def log_message(self, fmt, *args):
            pass

        def send_json(self, value, status=200):
            self.send_bytes(json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

        def send_bytes(self, raw, mime, status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Yanzhi-API-Version", API_VERSION)
            self.end_headers()
            self.wfile.write(raw)

        def read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                raise ValidationError("请求长度不正确")
            if not 0 <= length <= MAX_BODY:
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

        def do_DELETE(self):
            self.dispatch("DELETE")

        def dispatch(self, method):
            try:
                path = urlparse(self.path).path.rstrip("/") or "/"
                if path.startswith("/api/"):
                    self.api(method, path)
                elif method == "GET":
                    filename = "index.html" if path == "/" else "functional-demo.html" if path == "/functional-demo" else path.removeprefix("/")
                    if filename not in STATIC_FILES:
                        self.send_json({"error": "未找到页面"}, 404)
                        return
                    target = ROOT / "web" / filename
                    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
                    self.send_bytes(target.read_bytes(), mime + "; charset=utf-8")
                else:
                    self.send_json({"error": "未找到路由"}, 404)
            except ValidationError as exc:
                self.send_json({"error": str(exc)}, 400)
            except Exception as exc:
                self.log_error("request error: %s", exc)
                self.send_json({"error": "服务处理异常，请查看服务日志"}, 500)

        def api(self, method, path):
            platform = self.server.platform
            parts = path.strip("/").split("/")
            if method == "GET" and path == "/api/bootstrap":
                self.send_json({key: platform.list(key) for key in sorted(COLLECTIONS)})
            elif len(parts) == 4 and parts[3] == "deletion-preview" and method == "GET":
                self.send_json(platform.preview_deletion(parts[1], parts[2]))
            elif path == "/api/functional_cases/batch-deletion-preview" and method == "POST":
                self.send_json(platform.preview_batch_deletion(self.read_json()))
            elif path == "/api/functional_cases/batch-delete" and method == "POST":
                self.send_json(platform.delete_case_batch(self.read_json()))
            elif method == "POST" and len(parts) == 4 and parts[1] == "requirements" and parts[3] == "analysis":
                self.send_json(platform.analyze_functional_cases(parts[2], self.read_json()))
            elif path == "/api/test_plans" and method == "POST":
                self.send_json(platform.create_test_plan(self.read_json()), 201)
            elif len(parts) == 4 and parts[1] == "test_plans" and parts[3] == "rounds" and method == "POST":
                self.send_json(platform.create_test_round(parts[2], self.read_json()), 201)
            elif len(parts) == 4 and parts[1] == 'test_plans' and parts[3] == 'execution-preview' and method == 'POST':
                self.send_json(platform.preview_test_round(parts[2], self.read_json()))
            elif len(parts) == 5 and parts[1] == "test_rounds" and parts[3] == "results" and method == "PUT":
                self.send_json(platform.record_manual_result(parts[2], parts[4], self.read_json()))
            elif len(parts) == 4 and parts[1] == "test_rounds" and parts[3] == "cancel" and method == "POST":
                self.send_json(platform.cancel_test_round(parts[2]))
            elif method == "GET" and path in {"/api/functional_cases/import/template.xlsx", "/api/functional_cases/import/template.csv"}:
                extension = path.rsplit(".", 1)[1]
                mime = "text/csv; charset=utf-8" if extension == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                self.send_bytes(template_bytes(extension), mime)
            elif method == "POST" and path in {"/api/functional_cases/import/preview", "/api/functional_cases/import"}:
                commit = path.endswith("/import")
                self.send_json(platform.import_functional_cases(self.read_json(), commit), 201 if commit else 200)
            elif method == "POST" and path == "/api/functional_cases/import/parse":
                self.send_json(platform.parse_import_file(self.read_json()))
            elif len(parts) == 4 and parts[1] == "functional_cases" and parts[3] == "review" and method == "POST":
                self.send_json(platform.save_and_review(parts[2], self.read_json()))
            elif method == "GET" and path == "/api/automation-status":
                self.send_json(platform.automation_status())
            elif len(parts) == 4 and parts[1] == "functional_cases" and parts[3] == "automation" and method == "PUT":
                self.send_json(platform.save_automation(parts[2], self.read_json()))
            elif len(parts) == 4 and parts[1] == "functional_cases" and parts[3] == "execute" and method == "POST":
                self.read_json()
                raise ValidationError("请在测试计划中选择用例后自动执行，用例库不提供独立执行")
            elif len(parts) == 4 and parts[1] == "functional_runs" and parts[3] == "cancel" and method == "POST":
                self.send_json(platform.cancel_functional_run(parts[2]))
            elif len(parts) == 4 and parts[1] == "functional_runs" and parts[3] == "screenshot" and method == "GET":
                run = platform.get("functional_runs", parts[2])
                target = platform.evidence_root / (run["id"] + ".png")
                if not run.get("screenshot") or not target.is_file():
                    self.send_json({"error": "该执行没有截图"}, 404)
                else:
                    self.send_bytes(target.read_bytes(), "image/png")
            elif method == "POST" and path == "/api/reviews":
                self.send_json(platform.review_cases(self.read_json()))
            elif method == "POST" and len(parts) == 4 and parts[1] == "requirements" and parts[3] == "generate":
                self.send_json(platform.generate_functional_cases(parts[2], self.read_json()), 201)
            elif len(parts) in {2, 3} and parts[1] in COLLECTIONS:
                collection = parts[1]
                if method == "GET":
                    self.send_json(platform.get(collection, parts[2]) if len(parts) == 3 else platform.list(collection))
                elif method == "POST" and len(parts) == 2:
                    self.send_json(platform.write_record(collection, self.read_json()), 201)
                elif method == "PUT" and len(parts) == 3:
                    data = self.read_json()
                    self.send_json(platform.update_test_plan(parts[2], data) if collection == "test_plans"
                                   else platform.write_record(collection, data, parts[2]))
                elif method == "DELETE" and len(parts) == 3:
                    self.send_json(platform.delete_record(collection, parts[2], self.read_json()))
                else:
                    self.send_json({"error": "未找到路由"}, 404)
            else:
                self.send_json({"error": "未找到路由"}, 404)

    server = FunctionalServer((host, port), Handler)
    server.platform = Platform(db_path or ROOT / "data" / "platform.db", f"http://127.0.0.1:{server.server_address[1]}", seed_demo=seed_demo)
    return server


def main():
    parser = argparse.ArgumentParser(description="启动功能用例工作台 Demo")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    origin = f"http://127.0.0.1:{args.port}"
    try:
        server = build_server(port=args.port)
    except OSError as exc:
        if args.open:
            try:
                with urlopen(origin + "/api/bootstrap", timeout=2) as response:
                    if response.headers.get("Server", "").startswith("YanZhiDemo/"):
                        if response.headers.get("X-Yanzhi-API-Version") != API_VERSION:
                            parser.exit(1, "启动失败：当前端口仍在运行旧版服务。请关闭旧服务窗口，再运行 start-demo.cmd；原数据会继续保留。\n")
                        import webbrowser
                        webbrowser.open(origin)
                        return
            except (OSError, URLError):
                pass
        parser.exit(1, f"启动失败：端口可能已被占用。详情：{exc}\n")
    print(f"验知 · 功能用例工作台已启动：{origin}", flush=True)
    print("仅监听本机。按 Ctrl+C 停止服务。", flush=True)
    if args.open:
        import webbrowser
        webbrowser.open(origin)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
