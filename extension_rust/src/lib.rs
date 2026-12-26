//! ALO browser extension in Rust. One WebAssembly module serves all three extension contexts:
//! the content script (`start_content`), the service worker (`on_message`, `on_tab_created`) and the popup
//! (`start_popup`). The thin JavaScript files in `ext/` only load this module, because Chrome can only inject JS.
pub mod logic;

#[cfg(target_arch = "wasm32")]
mod background;
#[cfg(target_arch = "wasm32")]
mod content;
#[cfg(target_arch = "wasm32")]
mod js;
#[cfg(target_arch = "wasm32")]
mod popup;
