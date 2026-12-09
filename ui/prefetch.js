const $ = id => document.getElementById(id);

async function refreshExperiment() {
  const target = $('experiment-results');
  $('status').textContent = 'Loading local experiment results…';
  try {
    const response = await fetch('/api/prefetch/experiment-results', { cache: 'no-store' });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
    $('status').textContent = `${data.control.n + data.prefetch.n} click trial(s) · ${data.storage}`;
    const table = document.createElement('table');
    table.innerHTML = '<thead><tr><th>Site</th><th>Condition</th><th>Trials</th><th>Median click to load</th><th>Median navigation load</th><th>Cache hint rate</th><th>Prefetch completion</th><th>Improvement</th></tr></thead>';
    const body = document.createElement('tbody');
    const sites = { Overall: { control: data.control, prefetch: data.prefetch,
      median_click_to_load_improvement_pct: data.median_click_to_load_improvement_pct }, ...(data.per_site || {}) };
    const siteLabels = { stackoverflow: 'Stack Overflow', reddit: 'Reddit', medium: 'Medium', substack: 'Substack' };
    for (const [site, pair] of Object.entries(sites)) {
      for (const condition of ['control', 'prefetch']) {
        const row = pair[condition];
        const cells = [siteLabels[site] || site, condition, row.n, fmt(row.median_click_to_load_ms, ' ms'),
          fmt(row.median_navigation_load_ms, ' ms'), fmtPct(row.browser_cache_hint_rate),
          fmtPct(row.prefetch_completed_rate), condition === 'prefetch' ? fmt(pair.median_click_to_load_improvement_pct, '%') : '—'];
        const tr = document.createElement('tr');
        cells.forEach(value => { const td = document.createElement('td'); td.textContent = String(value); tr.append(td); });
        body.append(tr);
      }
    }
    table.append(body);
    const note = document.createElement('p');
    note.className = 'hint';
    note.textContent = data.note;
    target.replaceChildren(table, note);
  } catch (error) {
    $('status').textContent = `Experiment results unavailable: ${error.message}`;
    target.replaceChildren();
  }
}

function fmt(value, suffix) { return value == null ? '—' : `${value}${suffix}`; }
function fmtPct(value) { return value == null ? '—' : `${(value * 100).toFixed(1)}%`; }

$('refresh-experiment').addEventListener('click', refreshExperiment);
refreshExperiment();
setInterval(refreshExperiment, 3000);
