"""Stand-in for the ALO API on port 8000 during the sitespeed.io comparison. Logs every request the extensions make
(one JSON line each, to api_log.jsonl), so each run can be checked for a report from the extension under test."""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOG = Path(sys.argv[1] if len(sys.argv) > 1 else 'api_log.jsonl')


class Api(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _reply(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header('content-type', 'application/json')
        self.send_header('access-control-allow-origin', '*')
        self.end_headers()
        self.wfile.write(b)

    def _log(self, body):
        with LOG.open('a', encoding='utf8') as f:
            f.write(json.dumps({'t': time.time(), 'method': self.command, 'path': self.path, 'body': body}) + '\n')

    def do_GET(self):
        self._log(None)
        if self.path == '/api/prefetch/status':
            self._reply({'enabled': False, 'allowed_hosts': []})  # link prefetch off, as in the extensions' defaults
        elif self.path == '/api/health':
            self._reply({'model': {'r2_log': 0.755}})
        else:
            self._reply({})

    def do_POST(self):
        n = int(self.headers.get('content-length', 0))
        try:
            body = json.loads(self.rfile.read(n) or b'{}')
        except ValueError:
            body = None
        self._log(body)
        self._reply({'saved': 0, 'baseline': 0, 'optimized': 0} if self.path == '/api/report' else {'ok': True})


ThreadingHTTPServer(('127.0.0.1', 8000), Api).serve_forever()
