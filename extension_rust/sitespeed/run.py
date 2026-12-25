"""sitespeed.io comparison: no extension vs the original JS ALO extension vs the Rust/WebAssembly build.

For every site in ../../page_runs_clean.csv (column `url`) the three conditions run back to back in a random order
(seeded per site), each as one sitespeed.io call with N iterations (a fresh browser per iteration). Headless Chrome for
Testing, no video, no screenshots, no visual metrics. A stand-in for the ALO API (mock_api.py) logs the extensions'
reports so every run can be checked for a loaded extension. Resumable: finished site/condition pairs are skipped.

Run with the project venv:  ..\\..\\.venv\\Scripts\\python.exe run.py [iterations]"""
import os
import json
import random
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
ITER = int(sys.argv[1]) if len(sys.argv) > 1 else 3
SITESPEED = r'D:\tools\sitespeed\node_modules\.bin\sitespeed.io.cmd'
CHROME = r'D:\tools\sitespeed\cft\chrome-win64\chrome.exe'
DRIVER = r'D:\tools\sitespeed\cft\chromedriver-win64\chromedriver.exe'
EXTS = {'none': None, 'js': PROJECT / 'extension', 'rust': PROJECT / 'extension_rust' / 'ext'}
RESULTS = HERE / 'results'
API_LOG = HERE / 'api_log.jsonl'
PROGRESS = HERE / 'progress.jsonl'
# Never visit financial / banking / payment sites with test automation.
EXCLUDE = ('paypal.com',)


def slug(url):
    return url.split('://', 1)[1].strip('/').replace('/', '_').replace('.', '_')


def done(out):
    return len(list(out.glob('pages/*/data/browsertime.run-*.json'))) >= ITER


def api_lines():
    return sum(1 for _ in API_LOG.open(encoding='utf8')) if API_LOG.exists() else 0


def main():
    urls = list(dict.fromkeys(pd.read_csv(PROJECT / 'page_runs_clean.csv')['url'].dropna()))
    RESULTS.mkdir(exist_ok=True)
    api = subprocess.Popen([sys.executable, str(HERE / 'mock_api.py'), str(API_LOG)])
    time.sleep(1)
    try:
        for i, url in enumerate(urls, 1):
            if any(s in url for s in EXCLUDE + tuple(os.environ.get('ALO_SKIP', '').split(',')) if s):
                continue
            order = list(EXTS)
            random.Random(f'{url}-alo').shuffle(order)
            for cond in order:
                out = RESULTS / slug(url) / cond
                if done(out):
                    continue
                cmd = [SITESPEED, url, '-n', str(ITER), '--browser', 'chrome', '--headless',
                       '--video', 'false', '--visualMetrics', 'false', '--browsertime.screenshot', 'false', '--cpu',
                       '--plugins.add', 'analysisstorer',
                       '--browsertime.chrome.binaryPath', CHROME, '--browsertime.chrome.chromedriverPath', DRIVER,
                       '--outputFolder', str(out)]
                if EXTS[cond]:
                    cmd += ['--browsertime.chrome.args', f'load-extension={EXTS[cond]}',
                            '--browsertime.chrome.args', f'disable-extensions-except={EXTS[cond]}']
                before = api_lines()
                t0 = time.time()
                try:
                    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf8', errors='replace', timeout=600)
                    rc, tail = r.returncode, (r.stdout + r.stderr)[-600:]
                except subprocess.TimeoutExpired:
                    rc, tail = 'timeout', ''
                time.sleep(1.5)  # the extension's last report arrives shortly after the run ends
                new = [json.loads(l) for l in API_LOG.open(encoding='utf8')][before:] if API_LOG.exists() else []
                reports = sum(1 for x in new if x['path'] == '/api/report')
                rec = {'i': i, 'url': url, 'cond': cond, 'rc': rc, 'secs': round(time.time() - t0, 1),
                       'runs': len(list(out.glob('pages/*/data/browsertime.run-*.json'))), 'api_reports': reports,
                       'tail': tail if rc else ''}
                with PROGRESS.open('a', encoding='utf8') as f:
                    f.write(json.dumps(rec) + '\n')
                print(f"[{i}/{len(urls)}] {url} {cond}: rc={rc} runs={rec['runs']} reports={reports} {rec['secs']}s", flush=True)
    finally:
        api.terminate()


if __name__ == '__main__':
    main()
