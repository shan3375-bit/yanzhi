"""防止占用端口被重复绑定，以及启动器误打开不兼容的旧服务。"""
import io
import tempfile
import unittest
from contextlib import redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch

from functional_server import API_VERSION, build_server, main


class ServiceStartupTests(unittest.TestCase):
    def test_occupied_reusable_port_is_not_rebound_or_database_opened(self):
        # 模拟旧服务启用地址复用时的监听状态。
        original = ThreadingHTTPServer(('127.0.0.1', 0), BaseHTTPRequestHandler)
        try:
            with tempfile.TemporaryDirectory() as folder:
                database = Path(folder)/'must-not-open.db'
                with self.assertRaises(OSError):
                    build_server(port=original.server_port, db_path=database)
                self.assertFalse(database.exists())
                self.assertGreater(original.fileno(), -1)
        finally:
            original.server_close()

    def test_open_refuses_existing_service_without_matching_api_version(self):
        for version in [None, 'older-api']:
            with self.subTest(version=version):
                response = MagicMock()
                response.__enter__.return_value.headers = {'Server': 'YanZhiDemo/2.0'}
                if version:
                    response.__enter__.return_value.headers['X-Yanzhi-API-Version'] = version
                error = io.StringIO()
                with patch('sys.argv', ['server.py', '--open']), \
                     patch('functional_server.build_server', side_effect=OSError('occupied')), \
                     patch('functional_server.urlopen', return_value=response), \
                     patch('webbrowser.open') as browser_open, redirect_stderr(error):
                    with self.assertRaises(SystemExit) as raised:
                        main()
                    self.assertEqual(raised.exception.code, 1)
                    browser_open.assert_not_called()
                self.assertIn('仍在运行旧版服务', error.getvalue())

    def test_open_reuses_matching_service(self):
        response = MagicMock()
        response.__enter__.return_value.headers = {
            'Server': 'YanZhiDemo/2.0', 'X-Yanzhi-API-Version': API_VERSION}
        with patch('sys.argv', ['server.py', '--open']), \
             patch('functional_server.build_server', side_effect=OSError('occupied')), \
             patch('functional_server.urlopen', return_value=response), \
             patch('webbrowser.open') as browser_open:
            main()
            browser_open.assert_called_once_with('http://127.0.0.1:8765')


if __name__ == '__main__':
    unittest.main()
