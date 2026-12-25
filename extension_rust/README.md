# ALO extension in Rust (WebAssembly)

A Rust port of the ALO browser extension in `../extension`. The content script, the service worker and the popup run as
one WebAssembly module compiled from `src/`. The original JS extension is left unchanged, because the paper's
experiments used it.

## Build and load

```bash
./build.sh            # runs the unit tests, compiles to wasm32, writes ext/pkg/
```

Then open `chrome://extensions`, turn on Developer mode, click **Load unpacked** and choose the `ext/` folder. Do not
load it at the same time as the JS extension, because both would act on every page. The ALO API (`start_alo.bat`) is
used exactly as before.

Toolchain: Rust stable with the `wasm32-unknown-unknown` target, plus the `wasm-bindgen` CLI 0.2.130. The CLI version
must match the `wasm-bindgen` version in `Cargo.toml`. On this machine both are installed under `D:\tools\rust`, and
`build.sh` finds them there. To use other locations, set `RUST_HOME_DIR` and `WASM_BINDGEN`.

## Layout

| Path | What it is |
|---|---|
| `src/logic.rs` | Pure decision logic: URL parsing, link filters, resource types, badge text. Unit-tested natively. |
| `src/content.rs` | Content script: lazy images and iframes, media preload, font preconnect, link prefetch, page-weight report, SPA navigation tracking. |
| `src/background.rs` | Service worker: posts reports to the API, sets the badge, records prefetch navigation experiments. |
| `src/popup.rs` | Popup: settings toggles, API status, last measurement for the tab. |
| `src/js.rs` | Bindings to `chrome.*` and helpers for JS objects. |
| `ext/` | The loadable extension: `manifest.json`, small JS loaders, `defer_main.js`, `popup.html`, and the generated `pkg/`. |
| `tests/e2e.py` | Loads the JS and Rust builds into Chromium and compares their behavior against a mock API. |
| `tests/bench.py` | Compares the CPU cost of no extension, the JS build and the Rust build. |

## What is still JavaScript, and why

- **The loaders** (`content.js`, `background.js`, `popup.js`) are 3–10 lines each. Chrome can only inject
  JavaScript, so each one just imports the WebAssembly module. The service-worker loader also registers the event
  listeners synchronously, which Manifest V3 requires, and forwards each event to Rust.
- **`defer_main.js`** (32 lines, copied unchanged) delays tracker scripts. It must patch `appendChild` and
  `insertBefore` in the page's own JavaScript world before any page script runs. WebAssembly loads asynchronously, so
  a Rust version would start too late to catch early trackers.

## Differences from the JS extension

All behavior matches except one fix. The JS content script reads its settings first and only then starts a
`MutationObserver`, so it misses every element the browser parsed during that wait. On small or fast pages that can
be the whole page. The Rust version scans the existing page before observing. On the e2e test page, the JS build
lazy-loaded 1 of 41 eligible images and skipped the iframe, the video and the font preconnect. The Rust build handled
all of them, and still left alone `fetchpriority="high"` images, explicit `loading` attributes and autoplay media.

This fix also changes the `stats` sent to the API. The API therefore marks fewer methods as "disabled", which is the
correct behavior. Any comparison with the paper's measurements should take this into account.

## Is it faster?

Results of `tests/bench.py` (10 runs each, median). The page inserts 3,000 links and 1,500 images after load, so both
builds process the same nodes. "Extension cost" is main-thread time minus the no-extension baseline.

| Build | Extension script time | Extension task time |
|---|---|---|
| JS (`../extension`) | 532 ms | 588 ms |
| Rust, first direct port | 721 ms (36% slower) | 707 ms |
| Rust, current | 419 ms (21% less) | 396 ms (33% less) |

The first direct port was slower than JavaScript. Almost all of this extension's work is DOM calls, and from
WebAssembly each call crosses into JavaScript and converts strings between UTF-8 and UTF-16. The current version is
faster for three reasons:

- it parses URLs in Rust instead of creating a JavaScript `URL` object for every link
- it reuses cached JS copies of the constant selector strings
- it reads the page location once per scan instead of once per link

Restoring the JS check order changed little (417 ms), so the gain comes from these changes, not from the reordering.

These savings are in the extension's own CPU time on a link-heavy synthetic page, and only matter when link scanning
runs on large pages. Page load time is dominated by the network and the page's own scripts, so this change alone
should not be expected to change page load time or Speed Index.

## Tests

```bash
cargo test --lib                                  # native unit tests for src/logic.rs
../.venv/Scripts/python.exe tests/e2e.py          # needs ports 8000 and 8765 free (stop the real API first)
../.venv/Scripts/python.exe tests/bench.py 10     # port 8766
```
