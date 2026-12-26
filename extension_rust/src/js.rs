//! Bindings to the `chrome.*` extension APIs and small helpers for building and reading JavaScript objects.
use js_sys::{Array, Function, Object, Promise, Reflect};
use wasm_bindgen::prelude::*;
use wasm_bindgen_futures::{spawn_local, JsFuture};

#[wasm_bindgen]
extern "C" {
    #[wasm_bindgen(js_namespace = ["chrome", "storage", "local"], js_name = get, catch)]
    fn local_get_raw(keys: &JsValue) -> Result<Promise, JsValue>;
    #[wasm_bindgen(js_namespace = ["chrome", "storage", "local"], js_name = set, catch)]
    fn local_set_raw(items: &JsValue) -> Result<Promise, JsValue>;
    #[wasm_bindgen(js_namespace = ["chrome", "storage", "session"], js_name = get, catch)]
    fn session_get_raw(keys: &JsValue) -> Result<Promise, JsValue>;
    #[wasm_bindgen(js_namespace = ["chrome", "storage", "session"], js_name = set, catch)]
    fn session_set_raw(items: &JsValue) -> Result<Promise, JsValue>;
    #[wasm_bindgen(js_namespace = ["chrome", "storage", "session"], js_name = remove, catch)]
    fn session_remove_raw(keys: &JsValue) -> Result<Promise, JsValue>;
    #[wasm_bindgen(js_namespace = ["chrome", "runtime"], js_name = sendMessage, catch)]
    fn send_message_raw(msg: &JsValue) -> Result<Promise, JsValue>;
    #[wasm_bindgen(js_namespace = ["chrome", "action"], js_name = setBadgeText, catch)]
    fn set_badge_text_raw(details: &JsValue) -> Result<Promise, JsValue>;
    #[wasm_bindgen(js_namespace = ["chrome", "action"], js_name = setBadgeBackgroundColor, catch)]
    fn set_badge_color_raw(details: &JsValue) -> Result<Promise, JsValue>;
    #[wasm_bindgen(js_namespace = ["chrome", "tabs"], js_name = query, catch)]
    fn tabs_query_raw(query: &JsValue) -> Result<Promise, JsValue>;
    /// `globalThis.fetch`, available in pages, content scripts and the service worker alike.
    #[wasm_bindgen(js_name = fetch, catch)]
    fn fetch_raw(url: &str, init: &JsValue) -> Result<Promise, JsValue>;
}

async fn settle(p: Result<Promise, JsValue>) -> Result<JsValue, JsValue> {
    JsFuture::from(p?).await
}

pub async fn local_get(keys: &JsValue) -> Result<JsValue, JsValue> { settle(local_get_raw(keys)).await }
pub async fn session_get(keys: &JsValue) -> Result<JsValue, JsValue> { settle(session_get_raw(keys)).await }
pub async fn send_message(msg: &JsValue) -> Result<JsValue, JsValue> { settle(send_message_raw(msg)).await }
pub async fn tabs_query(q: &JsValue) -> Result<JsValue, JsValue> { settle(tabs_query_raw(q)).await }
pub async fn fetch(url: &str, init: &JsValue) -> Result<JsValue, JsValue> { settle(fetch_raw(url, init)).await }

/// Fire-and-forget: errors (no receiver, extension reloaded) must never affect the page.
pub fn send_message_detached(msg: JsValue) {
    spawn_local(async move {
        let _ = send_message(&msg).await;
    });
}

pub fn detach(p: Result<Promise, JsValue>) {
    spawn_local(async move {
        let _ = settle(p).await;
    });
}

pub fn session_set_detached(items: JsValue) { detach(session_set_raw(&items)); }
pub fn session_remove_detached(keys: JsValue) { detach(session_remove_raw(&keys)); }
pub fn local_set_detached(items: JsValue) { detach(local_set_raw(&items)); }

pub fn set_badge(tab_id: f64, color: &str, text: &str) {
    detach(set_badge_color_raw(&obj().f("tabId", tab_id).s("color", color).js()));
    detach(set_badge_text_raw(&obj().f("tabId", tab_id).s("text", text).js()));
}

/// Builder for plain JavaScript objects.
pub struct Obj(Object);

pub fn obj() -> Obj {
    Obj(Object::new())
}

impl Obj {
    pub fn v(self, key: &str, value: impl Into<JsValue>) -> Self {
        let _ = Reflect::set(&self.0, &JsValue::from_str(key), &value.into());
        self
    }
    pub fn s(self, key: &str, value: &str) -> Self { self.v(key, JsValue::from_str(value)) }
    pub fn f(self, key: &str, value: f64) -> Self { self.v(key, JsValue::from_f64(value)) }
    pub fn b(self, key: &str, value: bool) -> Self { self.v(key, JsValue::from_bool(value)) }
    pub fn js(self) -> JsValue { self.0.into() }
}

/// Property lookup that never throws.
pub fn get(target: &JsValue, key: &str) -> JsValue {
    if target.is_undefined() || target.is_null() {
        return JsValue::UNDEFINED;
    }
    Reflect::get(target, &JsValue::from_str(key)).unwrap_or(JsValue::UNDEFINED)
}

pub fn get_str(target: &JsValue, key: &str) -> Option<String> { get(target, key).as_string() }
pub fn get_f64(target: &JsValue, key: &str) -> Option<f64> { get(target, key).as_f64() }

/// JavaScript truthiness.
pub fn truthy(v: &JsValue) -> bool { v.is_truthy() }

/// Calls a zero-argument method, e.g. `response.json()`.
pub fn call0(target: &JsValue, method: &str) -> Result<JsValue, JsValue> {
    let f: Function = get(target, method).dyn_into()?;
    f.call0(target)
}

/// Awaits a zero-argument method that returns a promise.
pub async fn call0_await(target: &JsValue, method: &str) -> Result<JsValue, JsValue> {
    let p: Promise = call0(target, method)?.dyn_into()?;
    JsFuture::from(p).await
}

/// `fetch(url, init)` then `.json()`; `None` on any network/HTTP/parse error or a non-2xx status when `require_ok`.
pub async fn fetch_json(url: &str, init: &JsValue, require_ok: bool) -> Result<JsValue, JsValue> {
    let resp = fetch(url, init).await?;
    if require_ok && !truthy(&get(&resp, "ok")) {
        return Ok(JsValue::NULL);
    }
    call0_await(&resp, "json").await
}

pub fn post_json_init(body: &JsValue) -> JsValue {
    let text = js_sys::JSON::stringify(body).map(String::from).unwrap_or_else(|_| "{}".into());
    obj()
        .s("method", "POST")
        .v("headers", obj().s("content-type", "application/json").js())
        .s("body", &text)
        .js()
}

pub fn now_ms() -> f64 { js_sys::Date::now() }

pub fn str_array(items: &[&str]) -> JsValue {
    items.iter().map(|s| JsValue::from_str(s)).collect::<Array>().into()
}

/// The settings object with defaults, as passed to `chrome.storage.local.get`.
pub fn settings_defaults() -> JsValue {
    let mut o = obj();
    for (k, v) in crate::logic::SETTINGS {
        o = o.b(k, v);
    }
    o.js()
}

pub fn api_base() -> &'static str { "http://localhost:8000" }
