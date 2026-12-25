"""End-to-end parity test: loads the original JS extension (../extension) and the Rust build (ext/) into Chromium,
runs both on the same local test site against a mock ALO API, and compares what they do.

Run with the project venv:  ..\\.venv\\Scripts\\python.exe tests\\e2e.py
Needs ports 8000 (mock API; the real ALO API must not be running) and 8765 (test site)."""
import json
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
EXTS = {'js': ROOT.parent / 'extension', 'rust': ROOT / 'ext'}
SITE = 'http://127.0.0.1:8765'
LOG = {'api': [], 'site': []}
PREFETCH = {'enabled': False}
PNG = bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010806000000'
                    '1f15c4890000000d49444154789c63000100000500010d0a2db40000000049454e44ae426082')

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>ALO test</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto">
<style>.spacer{height:3000px}</style></head><body>
<h1>ALO test page</h1>
<img id="hero" src="/img/hero.png" fetchpriority="high" width="10" height="10">
<img id="explicit" src="/img/explicit.png" loading="eager">
<a id="la" href="/article/a?x=1">Article A</a>
<a id="lb" href="/article/b">Article B</a>
<a id="lout" href="/logout/now">Log out</a>
<a id="ldl" href="/file.zip" download>Download</a>
<div class="sponsored"><a id="lad" href="/promo/1">Promo</a></div>
<li><a id="lcard" href="/article/sp">Story</a> Sponsored</li>
<a id="lrel" rel="nofollow sponsored" href="/article/rel">Rel sponsored</a>
<a id="lext" href="https://example.com/x">External</a>
<a id="lself" href="/">Home</a>
<div id="host"></div>
<div class="spacer"></div>
IMAGES
<iframe id="frame" src="/frame.html" width="100" height="50"></iframe>
<video id="vid" src="/media/v.mp4" preload="auto"></video>
<video id="vidauto" src="/media/w.mp4" autoplay muted></video>
<script>
  document.getElementById('host').attachShadow({mode: 'open'}).innerHTML = '<a id="lshadow" href="/article/shadow">Shadow</a>';
  setTimeout(() => { const s = document.createElement('script'); s.src = 'https://www.google-analytics.com/analytics.js';
                     document.head.appendChild(s); }, 10);
  setTimeout(() => { const i = document.createElement('img'); i.src = '/img/late.png'; i.id = 'late';
                     document.body.appendChild(i); }, 300);
</script></body></html>"""
PAGE = PAGE.replace('IMAGES', ''.join(f'<img class="below" src="/img/b{i}.png" width="10" height="10">' for i in range(40)))


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        LOG['site'].append(self.path)
        if self.path.startswith('/img/') or self.path.startswith('/media/'):
            time.sleep(0.15)  # slow enough that below-the-fold images are still loading when the extension acts
            body, ctype = PNG, 'image/png'
        elif self.path == '/frame.html':
            body, ctype = b'<p>frame</p>', 'text/html'
        elif self.path in ('/', '/index.html') or self.path.startswith('/article') or self.path.startswith('/promo'):
            body, ctype = PAGE.encode(), 'text/html'
        else:
            self.send_response(404); self.end_headers(); return
        self.send_response(200)
        self.send_header('content-type', ctype)
        self.send_header('cache-control', 'max-age=60')
        self.end_headers()
        self.wfile.write(body)


class Api(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header('content-type', 'application/json')
        self.send_header('access-control-allow-origin', '*')
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        LOG['api'].append(('GET', self.path, None))
        if self.path == '/api/health':
            self._json({'model': {'r2_log': 0.7551}})
        elif self.path == '/api/prefetch/status':
            self._json({'enabled': PREFETCH['enabled'], 'allowed_hosts': ['127.0.0.1']})
        else:
            self._json({})

    def do_POST(self):
        n = int(self.headers.get('content-length', 0))
        body = json.loads(self.rfile.read(n) or b'{}')
        LOG['api'].append(('POST', self.path, body))
        if self.path == '/api/report':
            self._json({'saved': 0.35, 'baseline': 3.2, 'optimized': 2.85})
        else:
            self._json({'ok': True})


def serve(handler, port):
    srv = ThreadingHTTPServer(('127.0.0.1', port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


DOM_PROBE = """() => {
  const q = s => document.querySelector(s);
  const below = [...document.querySelectorAll('img.below')];
  return {
    below_lazy: below.filter(i => i.loading === 'lazy' && i.decoding === 'async').length, below_total: below.length,
    hero: q('#hero').getAttribute('loading'), explicit: q('#explicit').getAttribute('loading'),
    late: q('#late') && q('#late').getAttribute('loading'),
    frame: q('#frame').getAttribute('loading'), vid: q('#vid').preload, vidauto: q('#vidauto').preload,
    preconnect: [...document.querySelectorAll('link[rel=preconnect]')].map(l => l.href + '|' + l.crossOrigin),
    defer_flag: document.documentElement.dataset.aloDefer || null,
    ga_in_dom: !!document.querySelector('script[src*="google-analytics"]'),
  };
}"""


def run(kind, prefetch):
    PREFETCH['enabled'] = prefetch
    LOG['api'].clear(); LOG['site'].clear()
    ext = str(EXTS[kind])
    profile = tempfile.mkdtemp(prefix=f'alo-{kind}-')
    out = {'kind': kind, 'prefetch': prefetch, 'console_errors': []}
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                profile, channel='chromium', headless=True,
                args=[f'--disable-extensions-except={ext}', f'--load-extension={ext}'])
            sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event('serviceworker', timeout=15000)
            ext_id = sw.url.split('/')[2]
            sw.evaluate('cfg => chrome.storage.local.set(cfg)', {'link_prefetch': prefetch})
            page = ctx.new_page()
            page.on('console', lambda m: out['console_errors'].append(m.text) if m.type == 'error' and 'google' not in m.text and 'fonts' not in m.text else None)
            page.on('pageerror', lambda e: out['console_errors'].append(str(e)))
            page.goto(SITE + '/', wait_until='load')
            ga_during_load = page.evaluate("!!document.querySelector('script[src*=\"google-analytics\"]')")
            page.wait_for_timeout(2500)  # load + 1.5 s releases deferred trackers; reports and prefetches settle
            out['dom'] = page.evaluate(DOM_PROBE)
            out['dom']['ga_in_dom_before_release'] = ga_during_load
            page.wait_for_timeout(500)
            reports = [b for m, pth, b in LOG['api'] if pth == '/api/report' and b.get('url', '').startswith('http://127.0.0.1:8765')]
            out['report'] = reports[-1] if reports else None
            out['prefetched'] = sorted({pth for pth in LOG['site'] if pth.startswith(('/article', '/promo', '/logout', '/file'))})
            store = sw.evaluate('() => chrome.storage.session.get(null)')
            out['session_keys'] = sorted(k.rstrip('0123456789') for k in store)
            tab_entry = next((v for k, v in store.items() if k.startswith('tab')), None)
            out['session_run'] = tab_entry and tab_entry.get('run')
            prog = next((v for k, v in store.items() if k.startswith('prefetch-progress-')), None)
            out['progress'] = prog and {k: prog[k] for k in ('scheduled', 'completed', 'active', 'queued', 'failed')}
            # click a content link: nav-start, then the next page load reports a navigation result
            page.click('#lb')
            page.wait_for_load_state('load')
            page.wait_for_timeout(1500)
            nav = [b for m, pth, b in LOG['api'] if pth == '/api/prefetch/navigation-result']
            out['nav_result'] = nav and {k: nav[-1][k] for k in ('target_url', 'condition', 'prefetch_completed')}
            out['nav_result_fields'] = nav and sorted(nav[-1])
            # popup
            pop = ctx.new_page()
            pop.goto(f'chrome-extension://{ext_id}/popup.html')
            pop.wait_for_timeout(800)
            out['popup_api'] = pop.inner_text('#api')
            out['popup_checks'] = pop.evaluate("() => ['enabled','lazy','defer','media','fonts','link_prefetch'].map(k => document.getElementById(k).checked)")
            pop.click('#lazy')
            pop.wait_for_timeout(300)
            out['lazy_after_toggle'] = sw.evaluate("() => chrome.storage.local.get('lazy').then(r => r.lazy)")
            ctx.close()
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    return out


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    serve(Site, 8765); api = serve(Api, 8000)
    results = {}
    for prefetch in (False, True):
        for kind in ('js', 'rust'):
            results[(kind, prefetch)] = run(kind, prefetch)
    api.shutdown()
    ok = True
    # The Rust content script also optimizes elements parsed before it started (the JS original only observes later
    # insertions and misses them when the HTML is parsed before chrome.storage answers), so DOM effects and the stats
    # derived from them are checked against the expected outcome instead of against the JS build.
    expected_dom = {'below_lazy': 40, 'below_total': 40, 'hero': None, 'explicit': 'eager', 'late': 'lazy',
                    'frame': 'lazy', 'vid': 'none', 'vidauto': 'metadata',
                    'preconnect': ['https://fonts.gstatic.com/|anonymous'], 'defer_flag': '1', 'ga_in_dom': True,
                    'ga_in_dom_before_release': False}
    for prefetch in (False, True):
        b = results[('rust', prefetch)]
        dom_ok = b['dom'] == expected_dom
        st = b['report'] and b['report']['stats']
        stats_ok = st == {'lazy_images': 42, 'deferred_scripts': 1, 'media_preload': 1, 'fonts_preconnect': 1} \
            and b['report']['disabled'] == []
        ok &= dom_ok and stats_ok
        print(f"{'OK  ' if dom_ok else 'FAIL'} rust dom (prefetch={prefetch}): {b['dom']}")
        print(f"{'OK  ' if stats_ok else 'FAIL'} rust stats (prefetch={prefetch}): {st}")
    for prefetch in (False, True):
        a, b = results[('js', prefetch)], results[('rust', prefetch)]
        print(f'\n=== JS vs Rust, link_prefetch={prefetch} ===')
        for key in a:
            if key in ('kind', 'dom'):
                continue
            va, vb = a[key], b[key]
            if key == 'report' and va and vb:
                # stats are checked above; media bytes depend on how far the video downloaded, so compare the message
                # structure, the document/image bytes and the request count (within one request)
                shape = lambda r: {'fields': sorted(r), 'url': r['url'], 'page_fields': sorted(r['page']),
                                   'document': r['page']['bytes'].get('document'), 'image': r['page']['bytes'].get('image'),
                                   'third_party': r['page']['third_party']}
                ok_req = abs(va['page']['requests'] - vb['page']['requests']) <= 1
                va, vb = shape(va), shape(vb)
                if not ok_req:
                    vb['requests_differ'] = True
            same = va == vb
            ok &= same
            print(f"{'OK  ' if same else 'DIFF'} {key}: js={va}" + ('' if same else f'\n     rust={vb}'))
        print('rust page weight:', b['report'] and b['report']['page'])
    print('\nALL MATCH' if ok else '\nDIFFERENCES FOUND')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
