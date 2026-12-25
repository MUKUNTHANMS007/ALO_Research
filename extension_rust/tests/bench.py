"""CPU-cost benchmark: no extension vs the JS extension vs the Rust/WebAssembly build.
The test page inserts 3,000 links and 1,500 images in batches after load, so both builds see and process exactly the
same nodes. Main-thread script and task time come from the Chrome DevTools Protocol (Performance.getMetrics).

Run with the project venv:  ..\\.venv\\Scripts\\python.exe tests\\bench.py [runs]"""
import shutil
import statistics as st
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EXTS = {'none': None, 'js': ROOT.parent / 'extension', 'rust': ROOT / 'ext'}
RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
PAGE = b"""<!doctype html><html><head><meta charset="utf-8"><title>bench</title></head><body><main id="m"></main>
<script>
addEventListener('load', () => {
  let batch = 0;
  const add = () => {
    const f = document.createDocumentFragment();
    for (let i = 0; i < 300; i++) {
      const n = batch * 300 + i;
      const li = document.createElement('li');
      li.innerHTML = `<a href="/story/${n}?ref=home">Story number ${n} with a reasonably long headline</a>` +
                     (n % 2 ? `<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" width="1" height="1">` : '');
      f.appendChild(li);
    }
    document.getElementById('m').appendChild(f);
    if (++batch < 10) setTimeout(add, 100); else document.title = 'done';
  };
  add();
});
</script></body></html>"""


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header('content-type', 'text/html')
        self.end_headers()
        self.wfile.write(PAGE)


def measure(kind):
    ext = EXTS[kind]
    profile = tempfile.mkdtemp(prefix=f'alo-bench-{kind}-')
    args = [f'--disable-extensions-except={ext}', f'--load-extension={ext}'] if ext else []
    samples = []
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(profile, channel='chromium', headless=True, args=args)
            if ext:
                sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event('serviceworker', timeout=15000)
                sw.evaluate('() => chrome.storage.local.set({link_prefetch: false})')
            for i in range(RUNS + 1):  # first run warms up the browser and the extension
                page = ctx.new_page()
                cdp = ctx.new_cdp_session(page)
                cdp.send('Performance.enable')
                page.goto('http://127.0.0.1:8766/', wait_until='load')
                page.wait_for_function("document.title === 'done'", timeout=20000)
                page.wait_for_timeout(1200)  # let the last batches' mutation callbacks and rAF scans finish
                m = {x['name']: x['value'] for x in cdp.send('Performance.getMetrics')['metrics']}
                if i:
                    samples.append((m['ScriptDuration'] * 1000, m['TaskDuration'] * 1000))
                page.close()
            ctx.close()
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    return samples


def main():
    srv = ThreadingHTTPServer(('127.0.0.1', 8766), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    res = {k: measure(k) for k in ('none', 'js', 'rust')}
    srv.shutdown()
    base_script = st.median(s for s, _ in res['none'])
    base_task = st.median(t for _, t in res['none'])
    print(f'{RUNS} runs each; medians in ms (extension cost = value minus the no-extension baseline)')
    print(f"{'build':6} {'script':>8} {'task':>8} {'ext script':>11} {'ext task':>9}")
    for k, v in res.items():
        s = st.median(x for x, _ in v); t = st.median(y for _, y in v)
        print(f'{k:6} {s:8.1f} {t:8.1f} {s - base_script:11.1f} {t - base_task:9.1f}')
        print('       script samples:', ' '.join(f'{x:.0f}' for x, _ in v))


if __name__ == '__main__':
    main()
