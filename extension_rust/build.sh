#!/usr/bin/env bash
# Builds the Rust/WebAssembly module into ext/pkg. Load ext/ as an unpacked extension in chrome://extensions.
# Toolchain: rustup (stable, target wasm32-unknown-unknown) and the wasm-bindgen CLI matching Cargo.toml (0.2.130).
# Override the tool locations with RUST_HOME_DIR / WASM_BINDGEN if they are installed elsewhere.
set -euo pipefail
cd "$(dirname "$0")"
RUST_HOME_DIR="${RUST_HOME_DIR:-/d/tools/rust}"
if ! command -v cargo >/dev/null 2>&1; then
  export RUSTUP_HOME="${RUSTUP_HOME:-$RUST_HOME_DIR/rustup}" CARGO_HOME="${CARGO_HOME:-$RUST_HOME_DIR/cargo}"
  export PATH="$CARGO_HOME/bin:$PATH"
fi
WASM_BINDGEN="${WASM_BINDGEN:-$(command -v wasm-bindgen || ls "$RUST_HOME_DIR"/wb/*/wasm-bindgen.exe | head -1)}"
cargo test --lib --quiet
cargo build --release --target wasm32-unknown-unknown
rm -rf ext/pkg
"$WASM_BINDGEN" --target web --no-typescript --remove-name-section --remove-producers-section --out-dir ext/pkg target/wasm32-unknown-unknown/release/alo_ext.wasm
ls -l ext/pkg
