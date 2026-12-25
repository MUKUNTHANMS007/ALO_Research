//! Toolbar popup: settings toggles, API status, and the last measurement for the active tab.
use js_sys::Array;
use wasm_bindgen::prelude::*;
use web_sys::{Document, Event, HtmlInputElement, Url};

use crate::js::{self, api_base, get, get_f64, get_str, obj};
use crate::logic;

fn set_html(doc: &Document, id: &str, html: &str) {
    if let Some(el) = doc.get_element_by_id(id) {
        el.set_inner_html(html);
    }
}

/// origin + pathname of a URL (query and fragment dropped); `None` when unparsable.
fn route(raw: &str) -> Option<String> {
    let u = Url::new(raw).ok()?;
    u.set_search("");
    u.set_hash("");
    Some(u.href())
}

fn n(v: &JsValue, key: &str) -> f64 { get_f64(v, key).unwrap_or(f64::NAN) }

#[wasm_bindgen]
pub async fn start_popup() {
    let Some(doc) = web_sys::window().and_then(|w| w.document()) else { return };
    let stored = js::local_get(&js::settings_defaults()).await.unwrap_or(JsValue::UNDEFINED);
    for (key, default) in logic::SETTINGS {
        let Some(input) = doc.get_element_by_id(key).and_then(|e| e.dyn_into::<HtmlInputElement>().ok()) else { continue };
        input.set_checked(get(&stored, key).as_bool().unwrap_or(default));
        let el = input.clone();
        let on_change = Closure::<dyn FnMut(Event)>::new(move |_: Event| {
            js::local_set_detached(obj().b(key, el.checked()).js());
        });
        let _ = input.add_event_listener_with_callback("change", on_change.as_ref().unchecked_ref());
        on_change.forget();
    }

    match js::fetch_json(&format!("{}/api/health", api_base()), &JsValue::UNDEFINED, false).await {
        Ok(h) => {
            let r2 = n(&get(&h, "model"), "r2_log");
            set_html(&doc, "api", &format!("<span class=\"ok\">&#9679; API connected</span> (model R² {r2:.2})"));
        }
        Err(_) => set_html(&doc, "api", "<span class=\"bad\">&#9679; API not running</span> - start start_alo.bat"),
    }

    let tabs = js::tabs_query(&obj().b("active", true).b("currentWindow", true).js()).await.unwrap_or(JsValue::UNDEFINED);
    let tab = tabs.dyn_into::<Array>().map(|a| a.get(0)).unwrap_or(JsValue::UNDEFINED);
    let Some(active) = get_str(&tab, "url").and_then(|u| route(&u)) else { return };
    let tab_id = n(&tab, "id");
    let same_route = |v: &JsValue| v.as_string().and_then(|s| route(&s)).as_deref() == Some(active.as_str());

    let key = format!("tab{tab_id}");
    let stored = js::session_get(&JsValue::from_str(&key)).await.unwrap_or(JsValue::UNDEFINED);
    let d = get(&stored, &key);
    if d.is_truthy() && same_route(&get(&d, "url")) {
        let s = get(&d, "stats");
        let run = get(&d, "run");
        let fmt = |v: f64| if v.is_finite() { format!("{v}") } else { "undefined".into() };
        set_html(
            &doc,
            "page",
            &format!(
                "<b>{:.2} s</b> measured load<br>Predicted with ALO: {:.2} s (baseline {:.2} s)<br>\
                 Applied: {} lazy images, {} delayed scripts, {} media, {} font hints",
                n(&d, "load_ms") / 1000.0,
                n(&run, "optimized"),
                n(&run, "baseline"),
                fmt(n(&s, "lazy_images")),
                fmt(n(&s, "deferred_scripts")),
                fmt(n(&s, "media_preload")),
                fmt(n(&s, "fonts_preconnect")),
            ),
        );
    }

    let pkey = format!("prefetch-progress-{tab_id}");
    let stored = js::session_get(&JsValue::from_str(&pkey)).await.unwrap_or(JsValue::UNDEFINED);
    let p = get(&stored, &pkey);
    if p.is_truthy() && same_route(&get(&p, "url")) {
        if let (Ok(div), Some(page)) = (doc.create_element("div"), doc.get_element_by_id("page")) {
            div.set_class_name("box");
            div.set_text_content(Some(&format!(
                "Link fetches: {}/{} completed; {} active, {} queued, {} failed.",
                n(&p, "completed"), n(&p, "scheduled"), n(&p, "active"), n(&p, "queued"), n(&p, "failed")
            )));
            let _ = page.append_child(&div);
        }
    }
}
