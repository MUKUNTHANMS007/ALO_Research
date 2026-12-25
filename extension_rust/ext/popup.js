// Loader only: the popup logic is Rust/WebAssembly (src/popup.rs).
import init, { start_popup } from './pkg/alo_ext.js';

await init();
await start_popup();
