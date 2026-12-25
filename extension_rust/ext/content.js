// Loader only: Chrome injects JavaScript, so this starts the Rust/WebAssembly content script (src/content.rs).
(() => {
  if (window.top !== window) return;
  import(chrome.runtime.getURL('pkg/alo_ext.js'))
    .then(async m => { await m.default(); await m.start_content(); })
    .catch(() => { /* never break the page if the module cannot load */ });
})();
