const ADVISOR = 'http://127.0.0.1:8765';

chrome.runtime.onMessage.addListener((message, sender) => {
  if (message?.type !== 'alo:auto-recommend' || !sender.tab?.id) return;
  const tabId = sender.tab.id;
  chrome.storage.local.get({ mode: 'manual' }).then(async ({ mode }) => {
    if (mode !== 'automatic') return;
    try {
      const response = await fetch(`${ADVISOR}/recommend`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: message.url, signals: message.signals || {} })
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.detail || `Advisor returned ${response.status}`);
      await chrome.storage.local.set({ strategy: result.strategy, recommendation: result, recommendation_error: '' });
      chrome.tabs.sendMessage(tabId, { type: 'alo:apply', strategy: result.strategy }).catch(() => {});
      chrome.tabs.sendMessage(tabId, { type: 'alo:recommendation', result }).catch(() => {});
    } catch (error) {
      await chrome.storage.local.set({ recommendation_error: error.message });
      chrome.tabs.sendMessage(tabId, { type: 'alo:recommendation-error', error: error.message }).catch(() => {});
    }
  });
  return false;
});
