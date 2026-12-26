// Network-level blocking of ads and analytics (rules.json), switched on/off from the popup.
(async () => {
  const box = document.getElementById('block'), main = document.getElementById('enabled');
  const stored = await chrome.storage.local.get({ block: true, enabled: true });
  box.checked = stored.block;
  const apply = () => {
    const on = box.checked && (!main || main.checked);
    chrome.storage.local.set({ block: box.checked });
    chrome.declarativeNetRequest.updateEnabledRulesets(on ? { enableRulesetIds: ['ads'] } : { disableRulesetIds: ['ads'] });
  };
  box.addEventListener('change', apply);
  if (main) main.addEventListener('change', apply);
})();
