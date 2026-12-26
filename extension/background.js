const API = 'http://localhost:8000';
const METHOD_OF = { lazy_images: 'Lazy-load images', deferred_scripts: 'Defer third-party scripts',
                    media_preload: 'Compress / defer media', fonts_preconnect: 'Limit web fonts' };

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (msg.type !== 'page-loaded') return;
  const tabId = sender.tab && sender.tab.id;
  // methods the extension did not actually apply on this page are marked disabled so the prediction matches reality
  const disabled = Object.entries(METHOD_OF).filter(([k]) => !(msg.stats[k] > 0)).map(([, v]) => v);
  fetch(`${API}/api/report`, { method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ url: msg.url, load_ms: msg.load_ms, stats: msg.stats, disabled, page: msg.page }) })
    .then(r => r.json())
    .then(run => {
      chrome.storage.session.set({ ['tab' + tabId]: { url: msg.url, load_ms: msg.load_ms, stats: msg.stats, run } });
      if (tabId != null) {
        chrome.action.setBadgeBackgroundColor({ tabId, color: '#16a34a' });
        chrome.action.setBadgeText({ tabId, text: run.saved > 0 ? '-' + Math.round(run.saved * 1000) : '' });
      }
    })
    .catch(() => {
      if (tabId != null) { chrome.action.setBadgeBackgroundColor({ tabId, color: '#dc2626' }); chrome.action.setBadgeText({ tabId, text: '!' }); }
    });
});

function routeKey(raw) {
  try { const u = new URL(raw); u.search = ''; u.hash = ''; return u.origin + u.pathname; }
  catch { return ''; }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  const tabId = sender.tab && sender.tab.id;
  if (tabId == null) return;
  if (msg.type === 'prefetch-link-candidates') {
    fetch(`${API}/api/prefetch/status`).then(r => r.ok ? r.json() : null).then(status => {
      const source = new URL(msg.source_url);
      const allowed = status?.enabled && ['http:', 'https:'].includes(source.protocol);
      const links = (msg.links || []).filter(raw => {
        try { const u = new URL(raw); return allowed && u.origin === source.origin; }
        catch { return false; }
      });
      sendResponse({ enabled: Boolean(allowed), allowed_hosts: status?.allowed_hosts || [], accepted: links.length });
    }).catch(() => sendResponse({ enabled: false, allowed_hosts: [], accepted: 0 }));
    return true;
  }
  if (msg.type === 'prefetch-progress') {
    chrome.storage.session.set({ ['prefetch-progress-' + tabId]: {
      url: msg.url, scheduled: msg.scheduled, completed: msg.completed,
      active: msg.active, queued: msg.queued, failed: msg.failed, updated_at: Date.now()
    } });
    return;
  }
  if (msg.type === 'prefetch-nav-start') {
    const target = routeKey(msg.target_url);
    if (!target) return;
    chrome.storage.session.set({ ['nav-pending-' + tabId]: {
      source_url: msg.source_url, target_url: target, condition: msg.condition === 'prefetch' ? 'prefetch' : 'control',
      prefetch_completed: Boolean(msg.prefetch_completed), started_at: Date.now()
    } });
    return;
  }
  if (msg.type === 'prefetch-nav-loaded') {
    const key = 'nav-pending-' + tabId;
    chrome.storage.session.get(key).then(stored => {
      const pending = stored[key];
      if (!pending || routeKey(msg.url) !== pending.target_url) return;
      chrome.storage.session.remove(key);
      const body = {
        source_url: pending.source_url, target_url: pending.target_url, condition: pending.condition,
        click_to_load_ms: Math.max(0, Date.now() - pending.started_at),
        navigation_load_ms: msg.navigation_load_ms, transfer_size: msg.transfer_size,
        delivery_type: msg.delivery_type, prefetch_completed: pending.prefetch_completed
      };
      fetch(`${API}/api/prefetch/navigation-result`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
        .catch(() => { /* experiment reporting must not affect navigation */ });
    }).catch(() => {});
  }
});

// Transfer click timing state when a supported content link opens a new tab.
chrome.tabs.onCreated.addListener(tab => {
  if (tab.openerTabId == null) return;
  const sourceKey = 'nav-pending-' + tab.openerTabId;
  chrome.storage.session.get(sourceKey).then(stored => {
    const pending = stored[sourceKey];
    if (!pending) return;
    chrome.storage.session.set({ ['nav-pending-' + tab.id]: pending });
    chrome.storage.session.remove(sourceKey);
  }).catch(() => {});
});
