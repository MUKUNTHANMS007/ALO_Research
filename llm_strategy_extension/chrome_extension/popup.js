const API = 'http://127.0.0.1:8765';
const $ = id => document.getElementById(id);
const setStatus = (text, kind = '') => { $('service').textContent = text; $('service').className = `status ${kind}`; };
const renderDecision = result => {
  const name = labels[result.strategy] || result.strategy;
  const confidence = Number.isFinite(result.confidence) ? ` · model confidence ${Math.round(result.confidence * 100)}%` : '';
  const choices = Object.entries(result.probabilities || {}).sort((a, b) => b[1] - a[1])
    .map(([key, probability]) => `${labels[key] || key} ${Math.round(probability * 100)}%`).join(' · ');
  const reason = typeof result.reason === 'string' ? result.reason : '';
  return `${name}${confidence}${choices ? `\n${choices}` : ''}${reason ? `\n${reason}` : ''}`;
};
let activeTab = null;
let currentSignals = null;
const labels = { balanced: 'Balanced', visual_first: 'Visual first', bandwidth_saver: 'Bandwidth saver', navigation_ready: 'Navigation ready' };
function updatePicked(strategy, source) {
  $('pickedStrategy').textContent = labels[strategy] || strategy;
  $('pickedSource').textContent = source;
}

async function askForSignals() {
  if (!activeTab?.id) return null;
  try {
    const reply = await chrome.tabs.sendMessage(activeTab.id, { type: 'alo:get-signals' });
    if (reply?.signals) {
      currentSignals = reply.signals;
      const s = currentSignals;
      $('signals').textContent = `${s.request_count} requests · ${Math.round(s.transfer_bytes / 1024)} KB visible transfer · ${s.image_count} images · ${s.script_count} scripts · ${s.network_type || 'network type unknown'}`;
      return currentSignals;
    }
  } catch { /* pages such as chrome:// do not allow content scripts */ }
  $('signals').textContent = 'Signals are unavailable for this page. Try a regular HTTP(S) website.';
  return null;
}

async function init() {
  [activeTab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!activeTab?.url?.startsWith('http')) {
    setStatus('Open an HTTP(S) page to use the advisor.', 'bad');
  } else await askForSignals();
  const prefs = await chrome.storage.local.get({ mode: 'manual', strategy: 'balanced' });
  $('automatic').checked = prefs.mode === 'automatic';
  $('strategy').value = prefs.strategy;
  updatePicked(prefs.strategy, prefs.mode === 'automatic' ? 'Picked by Groq (automatic mode)' : 'Picked manually');
  if (prefs.recommendation) $('result').textContent = renderDecision(prefs.recommendation);
  try {
    const health = await fetch(`${API}/health`).then(r => { if (!r.ok) throw Error(); return r.json(); });
    setStatus(health.groq_configured
      ? `Groq advisor ready · ${health.history_rows} history rows loaded`
      : `Advisor running · Set GROQ_API_KEY in .env (${health.history_rows} history rows)`, health.groq_configured ? 'ok' : 'bad');
  } catch { setStatus('Local advisor is offline. Manual strategies still work.', 'bad'); }
}

$('automatic').addEventListener('change', async () => {
  await chrome.storage.local.set({ mode: $('automatic').checked ? 'automatic' : 'manual' });
  if ($('automatic').checked) {
    updatePicked($('strategy').value, 'Automatic mode - asking Groq for a strategy');
    $('recommend').click();
  } else updatePicked($('strategy').value, 'Picked manually');
});
$('strategy').addEventListener('change', async () => {
  await chrome.storage.local.set({ strategy: $('strategy').value, mode: 'manual' });
  $('automatic').checked = false;
  updatePicked($('strategy').value, 'Picked manually - click Apply to use it on this page');
});
$('recommend').addEventListener('click', async () => {
  $('recommend').disabled = true;
  $('result').textContent = 'Asking the local LLM advisor…';
  try {
    const signals = await askForSignals();
    const response = await fetch(`${API}/recommend`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: activeTab.url, signals })
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.detail || 'Recommendation request failed');
    $('strategy').value = result.strategy;
    $('automatic').checked = true;
    updatePicked(result.strategy, 'Recommended by Groq - click Apply to use it on this page');
    $('result').textContent = renderDecision(result);
    await chrome.storage.local.set({ mode: 'automatic', strategy: result.strategy, recommendation: result });
    setStatus(`LLM recommendation ready · based on ${result.history_rows} matching history rows`, 'ok');
  } catch (error) {
    $('result').textContent = error.message;
    if (error.message.toLowerCase().includes('not configured')) setStatus('Add your Groq API key to the local advisor .env file.', 'bad');
  } finally { $('recommend').disabled = false; }
});
$('apply').addEventListener('click', async () => {
  const strategy = $('strategy').value;
  try {
    const reply = await chrome.tabs.sendMessage(activeTab.id, { type: 'alo:apply', strategy });
    if (!reply?.ok) throw Error(reply?.error || 'Could not apply strategy');
    $('result').textContent = `${labels[strategy]} applied to this page. ${reply.applied} eligible page hints updated.`;
    updatePicked(strategy, 'Applied to this page');
    await chrome.storage.local.set({ strategy, mode: $('automatic').checked ? 'automatic' : 'manual' });
  } catch (error) { $('result').textContent = `${error.message} Strategy is saved for the next page.`; }
});
init();
