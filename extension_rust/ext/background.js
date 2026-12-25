// Loader only: the service worker logic is Rust/WebAssembly (src/background.rs). Listeners must be registered
// synchronously when the worker starts, so they are added here and forward to the module once it is ready.
import init, { on_message, on_tab_created } from './pkg/alo_ext.js';

const ready = init();
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  ready.then(() => on_message(msg, sender, sendResponse)).catch(() => sendResponse());
  return true;  // the Rust handler always answers (with a payload only for link-candidate requests)
});
chrome.tabs.onCreated.addListener(tab => { ready.then(() => on_tab_created(tab)).catch(() => {}); });
