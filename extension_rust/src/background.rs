//! Service worker: forwards measurements to the local ALO API, updates the toolbar badge, and records link-prefetch
//! navigation experiments. Behavior matches the original `extension/background.js`.
use js_sys::{Array, Function};
use wasm_bindgen::prelude::*;
use wasm_bindgen_futures::spawn_local;
use web_sys::Url;

use crate::js::{self, api_base, get, get_f64, get_str, obj, truthy};
use crate::logic;

fn route_key(raw: &str) -> String {
    match Url::new(raw) {
        Ok(u) => format!("{}{}", u.origin(), u.pathname()),
        Err(_) => String::new(),
    }
}

fn tab_key(prefix: &str, tab_id: Option<f64>) -> String {
    match tab_id {
        Some(id) => format!("{prefix}{id}"),
        None => format!("{prefix}undefined"),
    }
}

async fn on_page_loaded(msg: JsValue, tab_id: Option<f64>) {
    let stats = get(&msg, "stats");
    // methods not applied on this page are marked disabled so the prediction matches what actually happened
    let disabled = logic::disabled_methods(|k| get_f64(&stats, k).unwrap_or(0.0));
    let body = obj()
        .v("url", get(&msg, "url"))
        .v("load_ms", get(&msg, "load_ms"))
        .v("stats", stats.clone())
        .v("disabled", js::str_array(&disabled))
        .v("page", get(&msg, "page"))
        .js();
    match js::fetch_json(&format!("{}/api/report", api_base()), &js::post_json_init(&body), false).await {
        Ok(run) => {
            let entry = obj().v("url", get(&msg, "url")).v("load_ms", get(&msg, "load_ms")).v("stats", stats)
                .v("run", run.clone()).js();
            js::session_set_detached(obj().v(&tab_key("tab", tab_id), entry).js());
            if let Some(id) = tab_id {
                js::set_badge(id, "#16a34a", &logic::badge_text(get_f64(&run, "saved").unwrap_or(0.0)));
            }
        }
        Err(_) => {
            if let Some(id) = tab_id {
                js::set_badge(id, "#dc2626", "!");
            }
        }
    }
}

async fn link_candidates(msg: &JsValue) -> JsValue {
    let fail = || obj().b("enabled", false).v("allowed_hosts", Array::new()).f("accepted", 0.0).js();
    let Ok(status) = js::fetch_json(&format!("{}/api/prefetch/status", api_base()), &JsValue::UNDEFINED, true).await else {
        return fail();
    };
    let Ok(source) = Url::new(&get_str(msg, "source_url").unwrap_or_default()) else { return fail() };
    let allowed = truthy(&get(&status, "enabled")) && matches!(source.protocol().as_str(), "http:" | "https:");
    let links: Array = get(msg, "links").dyn_into().unwrap_or_default();
    let accepted = links
        .iter()
        .filter(|raw| {
            raw.as_string().and_then(|r| Url::new(&r).ok()).map(|u| allowed && u.origin() == source.origin()).unwrap_or(false)
        })
        .count();
    let hosts = get(&status, "allowed_hosts");
    obj()
        .b("enabled", allowed)
        .v("allowed_hosts", if truthy(&hosts) { hosts } else { Array::new().into() })
        .f("accepted", accepted as f64)
        .js()
}

async fn nav_loaded(msg: JsValue, tab_id: f64) {
    let key = tab_key("nav-pending-", Some(tab_id));
    let Ok(stored) = js::session_get(&JsValue::from_str(&key)).await else { return };
    let pending = get(&stored, &key);
    if !truthy(&pending) || Some(route_key(&get_str(&msg, "url").unwrap_or_default())) != get_str(&pending, "target_url") {
        return;
    }
    js::session_remove_detached(JsValue::from_str(&key));
    let started = get_f64(&pending, "started_at").unwrap_or(0.0);
    let body = obj()
        .v("source_url", get(&pending, "source_url"))
        .v("target_url", get(&pending, "target_url"))
        .v("condition", get(&pending, "condition"))
        .f("click_to_load_ms", (js::now_ms() - started).max(0.0))
        .v("navigation_load_ms", get(&msg, "navigation_load_ms"))
        .v("transfer_size", get(&msg, "transfer_size"))
        .v("delivery_type", get(&msg, "delivery_type"))
        .v("prefetch_completed", get(&pending, "prefetch_completed"))
        .js();
    // experiment reporting must not affect navigation
    let _ = js::fetch(&format!("{}/api/prefetch/navigation-result", api_base()), &js::post_json_init(&body)).await;
}

/// Handles one `chrome.runtime.onMessage` event. The JS shim always keeps the channel open, so every path ends by
/// calling `send_response` (with a payload only for link-candidate requests).
#[wasm_bindgen]
pub fn on_message(msg: JsValue, sender: JsValue, send_response: Function) {
    let respond = move |v: &JsValue| {
        let _ = send_response.call1(&JsValue::UNDEFINED, v);
    };
    let kind = get_str(&msg, "type").unwrap_or_default();
    let tab_id = get_f64(&get(&sender, "tab"), "id");
    match (kind.as_str(), tab_id) {
        ("page-loaded", _) => {
            respond(&JsValue::UNDEFINED);
            spawn_local(on_page_loaded(msg, tab_id));
        }
        ("prefetch-link-candidates", Some(_)) => spawn_local(async move {
            let r = link_candidates(&msg).await;
            respond(&r);
        }),
        ("prefetch-progress", Some(id)) => {
            respond(&JsValue::UNDEFINED);
            let entry = obj()
                .v("url", get(&msg, "url"))
                .v("scheduled", get(&msg, "scheduled"))
                .v("completed", get(&msg, "completed"))
                .v("active", get(&msg, "active"))
                .v("queued", get(&msg, "queued"))
                .v("failed", get(&msg, "failed"))
                .f("updated_at", js::now_ms())
                .js();
            js::session_set_detached(obj().v(&tab_key("prefetch-progress-", Some(id)), entry).js());
        }
        ("prefetch-nav-start", Some(id)) => {
            respond(&JsValue::UNDEFINED);
            let target = route_key(&get_str(&msg, "target_url").unwrap_or_default());
            if target.is_empty() {
                return;
            }
            let condition = if get_str(&msg, "condition").as_deref() == Some("prefetch") { "prefetch" } else { "control" };
            let entry = obj()
                .v("source_url", get(&msg, "source_url"))
                .s("target_url", &target)
                .s("condition", condition)
                .b("prefetch_completed", truthy(&get(&msg, "prefetch_completed")))
                .f("started_at", js::now_ms())
                .js();
            js::session_set_detached(obj().v(&tab_key("nav-pending-", Some(id)), entry).js());
        }
        ("prefetch-nav-loaded", Some(id)) => {
            respond(&JsValue::UNDEFINED);
            spawn_local(nav_loaded(msg, id));
        }
        _ => respond(&JsValue::UNDEFINED),
    }
}

/// Moves click-timing state to a new tab opened from a tracked link (`chrome.tabs.onCreated`).
#[wasm_bindgen]
pub fn on_tab_created(tab: JsValue) {
    let (Some(opener), Some(id)) = (get_f64(&tab, "openerTabId"), get_f64(&tab, "id")) else { return };
    spawn_local(async move {
        let source = tab_key("nav-pending-", Some(opener));
        let Ok(stored) = js::session_get(&JsValue::from_str(&source)).await else { return };
        let pending = get(&stored, &source);
        if !truthy(&pending) {
            return;
        }
        js::session_set_detached(obj().v(&tab_key("nav-pending-", Some(id)), pending).js());
        js::session_remove_detached(JsValue::from_str(&source));
    });
}
