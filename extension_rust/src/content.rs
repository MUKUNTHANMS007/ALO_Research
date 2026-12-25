//! Content script: applies page-level optimizations, prefetches eligible same-origin links (when enabled), and reports
//! the measured load time and page weight. Behavior matches the original `extension/content.js`.
use std::cell::RefCell;
use std::collections::{BTreeMap, HashSet, VecDeque};

use js_sys::{Array, WeakSet};
use wasm_bindgen::intern;
use wasm_bindgen::prelude::*;
use wasm_bindgen_futures::spawn_local;
use web_sys::{
    AddEventListenerOptions, Document, DocumentFragment, Element, Event, HtmlAnchorElement, HtmlElement,
    HtmlImageElement, HtmlLinkElement, HtmlMediaElement, MouseEvent, MutationObserver, MutationObserverInit,
    MutationRecord, Node, NodeList, Url, Window,
};

use crate::js::{self, get, get_f64, get_str, obj, truthy};
use crate::logic;

#[derive(Clone, Copy)]
struct Cfg {
    enabled: bool,
    lazy: bool,
    defer: bool,
    media: bool,
    fonts: bool,
    link_prefetch: bool,
}

#[derive(Default)]
struct Stats {
    lazy_images: u32,
    deferred_scripts: u32,
    media_preload: u32,
    fonts_preconnect: u32,
}

struct State {
    cfg: Cfg,
    win: Window,
    doc: Document,
    candidate_routes: HashSet<String>,
    scheduled_urls: HashSet<String>,
    completed_routes: HashSet<String>,
    queue: VecDeque<String>,
    active: u32,
    failed: u32,
    succeeded: u32,
    prefetch_allowed: bool,
    scan_queued: bool,
    stats: Stats,
    fonts_done: bool,
    observed_route: String,
    seen: WeakSet,
    observed_link_roots: WeakSet,
    link_observer: Option<MutationObserver>,
}

thread_local! {
    static ST: RefCell<Option<State>> = const { RefCell::new(None) };
}

fn with<R>(f: impl FnOnce(&mut State) -> R) -> Option<R> {
    ST.with(|s| s.borrow_mut().as_mut().map(f))
}

fn href(win: &Window) -> String { win.location().href().unwrap_or_default() }

/// origin + pathname of `raw` resolved against the page URL (query and fragment dropped); empty when unparsable.
/// Absolute http(s) URLs (all that `anchor.href` and `location.href` produce here) are parsed in Rust.
fn route_key(raw: &str, base: &str) -> String {
    if let Some(u) = logic::parse_http_url(raw) {
        return u.route();
    }
    match Url::new_with_base(raw, base) {
        Ok(u) => format!("{}{}", u.origin(), u.pathname()),
        Err(_) => String::new(),
    }
}

/// The page's own origin and path, read once per scan instead of once per link.
struct PageLoc {
    origin: String,
    path: String,
}

fn page_loc(win: &Window) -> PageLoc {
    let loc = win.location();
    PageLoc { origin: loc.origin().unwrap_or_default(), path: loc.pathname().unwrap_or_default() }
}

/// The anchor's absolute URL when it is a link worth prefetching (same-origin content link, not an ad or action).
fn eligible_link(a: &HtmlAnchorElement, page: &PageLoc) -> Option<String> {
    if a.has_attribute(intern("download")) || logic::rel_is_sponsored(&a.rel()) {
        return None;
    }
    // cheap URL checks first, then the selector and text checks that touch layout
    let href = a.href();
    let u = logic::parse_http_url(&href)?;
    if u.origin != page.origin || (u.path == page.path && u.search.is_empty()) || logic::blocked_path(u.path) {
        return None;
    }
    if matches!(a.closest(intern(logic::AD_SELECTOR)), Ok(Some(_))) {
        return None;
    }
    let label = format!("{} {}", a.inner_text(), a.get_attribute(intern("aria-label")).unwrap_or_default());
    if logic::contains_phrase(label.trim(), &["report this ad", "sponsored", "advertisement"]) {
        return None;
    }
    if let Ok(Some(card)) = a.closest(intern(logic::CARD_SELECTOR)) {
        let text = card.dyn_ref::<HtmlElement>().map(|h| h.inner_text()).unwrap_or_default();
        if logic::contains_phrase(&text, &["report this ad", "sponsored"]) {
            return None;
        }
    }
    Some(href)
}

fn query_all(node: &Node, selector: &str) -> Option<NodeList> {
    if let Some(d) = node.dyn_ref::<Document>() {
        return d.query_selector_all(selector).ok();
    }
    if let Some(f) = node.dyn_ref::<DocumentFragment>() {
        return f.query_selector_all(selector).ok();
    }
    node.dyn_ref::<Element>().and_then(|e| e.query_selector_all(selector).ok())
}

fn observe_link_root(root: &Node) {
    let todo = with(|s| {
        if s.observed_link_roots.has(root) {
            return None;
        }
        s.observed_link_roots.add(root);
        s.link_observer.clone()
    })
    .flatten();
    if let Some(obs) = todo {
        let init = MutationObserverInit::new();
        init.set_child_list(true);
        init.set_subtree(true);
        let _ = obs.observe_with_options(root, &init);
    }
}

/// URLs of eligible same-origin anchors in the document and in every open shadow root.
fn likely_links(win: &Window, doc: &Document) -> Vec<String> {
    let mut anchors = Vec::new();
    let mut roots: Vec<Node> = vec![doc.clone().into()];
    while let Some(root) = roots.pop() {
        observe_link_root(&root);
        if let Some(list) = query_all(&root, intern("a[href]")) {
            for i in 0..list.length() {
                if let Some(a) = list.item(i).and_then(|n| n.dyn_into::<HtmlAnchorElement>().ok()) {
                    anchors.push(a);
                }
            }
        }
        if let Some(all) = query_all(&root, intern("*")) {
            for i in 0..all.length() {
                if let Some(sr) = all.item(i).and_then(|n| n.dyn_into::<Element>().ok()).and_then(|e| e.shadow_root()) {
                    roots.push(sr.into());
                }
            }
        }
    }
    let page = page_loc(win);
    anchors.iter().filter_map(|a| eligible_link(a, &page)).collect()
}

fn report_prefetch_progress() {
    let msg = with(|s| {
        obj()
            .s("type", "prefetch-progress")
            .s("url", &href(&s.win))
            .f("scheduled", s.scheduled_urls.len() as f64)
            .f("completed", s.succeeded as f64)
            .f("active", s.active as f64)
            .f("queued", s.queue.len() as f64)
            .f("failed", s.failed as f64)
            .js()
    });
    if let Some(m) = msg {
        js::send_message_detached(m);
    }
}

/// Downloads a URL completely (so a cacheable body lands in the HTTP cache); true when the status was 2xx.
async fn prefetch(url: &str) -> bool {
    let init = obj()
        .s("credentials", "include")
        .s("cache", "default")
        .s("mode", "same-origin")
        .s("redirect", "follow")
        .js();
    let Ok(resp) = js::fetch(url, &init).await else { return false };
    let body = get(&resp, "body");
    if truthy(&body) {
        let Ok(reader) = js::call0(&body, "getReader") else { return false };
        loop {
            match js::call0_await(&reader, "read").await {
                Ok(chunk) if !truthy(&get(&chunk, "done")) => continue,
                Ok(_) => break,
                Err(_) => return false,
            }
        }
    }
    truthy(&get(&resp, "ok"))
}

fn pump_prefetch_queue() {
    loop {
        let next = with(|s| {
            if !(s.prefetch_allowed && s.active < logic::MAX_ACTIVE_PREFETCHES) {
                return None;
            }
            let url = s.queue.pop_front()?;
            s.active += 1;
            Some((url, href(&s.win)))
        })
        .flatten();
        let Some((url, page)) = next else { break };
        report_prefetch_progress();
        spawn_local(async move {
            let ok = prefetch(&url).await;
            with(|s| {
                if ok {
                    s.completed_routes.insert(route_key(&url, &page));
                    s.succeeded += 1;
                } else {
                    s.failed += 1;
                }
                s.active -= 1;
            });
            report_prefetch_progress();
            pump_prefetch_queue();
        });
    }
}

fn process_links() {
    let Some((win, doc)) = with(|s| (s.win.clone(), s.doc.clone())) else { return };
    let candidates = likely_links(&win, &doc);
    let page = href(&win);
    let go = with(|s| {
        for h in &candidates {
            let route = route_key(h, &page);
            if !route.is_empty() {
                s.candidate_routes.insert(route);
            }
        }
        if !s.cfg.link_prefetch || !s.prefetch_allowed {
            return false;
        }
        for h in &candidates {
            let Some(u) = logic::parse_http_url(h) else { continue };
            let target = u.without_hash.to_string();
            if s.scheduled_urls.insert(target.clone()) {
                s.queue.push_back(target);
            }
        }
        true
    })
    .unwrap_or(false);
    if go {
        pump_prefetch_queue();
        report_prefetch_progress();
    }
}

fn queue_link_scan() {
    let Some(win) = with(|s| {
        if s.scan_queued {
            return None;
        }
        s.scan_queued = true;
        Some(s.win.clone())
    })
    .flatten() else { return };
    let cb = Closure::once_into_js(move || {
        with(|s| s.scan_queued = false);
        process_links();
    });
    let _ = win.request_animation_frame(cb.unchecked_ref());
}

fn handle(el: &Element) {
    with(|s| {
        if s.seen.has(el) {
            return;
        }
        let tag = el.tag_name();
        match tag.as_str() {
            "IMG" if s.cfg.lazy => {
                s.seen.add(el);
                // leave explicit priority hints and already-eager images alone (likely the main/LCP image)
                let complete = el.dyn_ref::<HtmlImageElement>().map(|i| i.complete()).unwrap_or(true);
                if !el.has_attribute("loading") && el.get_attribute("fetchpriority").as_deref() != Some("high") && !complete {
                    let _ = el.set_attribute("loading", "lazy");
                    let _ = el.set_attribute("decoding", "async");
                    s.stats.lazy_images += 1;
                }
            }
            "IFRAME" if s.cfg.lazy => {
                s.seen.add(el);
                if !el.has_attribute("loading") {
                    let _ = el.set_attribute("loading", "lazy");
                    s.stats.lazy_images += 1;
                }
            }
            "VIDEO" | "AUDIO" if s.cfg.media => {
                s.seen.add(el);
                if let Some(m) = el.dyn_ref::<HtmlMediaElement>() {
                    if !m.autoplay() && m.preload() != "none" {
                        m.set_preload("none");
                        s.stats.media_preload += 1;
                    }
                }
            }
            "LINK" if s.cfg.fonts && !s.fonts_done => {
                let link_href = el.dyn_ref::<HtmlLinkElement>().map(|l| l.href()).unwrap_or_default();
                if link_href.contains("fonts.googleapis.com") {
                    s.fonts_done = true;
                    if let Ok(l) = s.doc.create_element("link") {
                        let _ = l.set_attribute("rel", "preconnect");
                        let _ = l.set_attribute("href", "https://fonts.gstatic.com");
                        let _ = l.set_attribute("crossorigin", "anonymous");
                        let parent: Option<Element> = s.doc.head().map(Into::into).or_else(|| s.doc.document_element());
                        if let Some(p) = parent {
                            let _ = p.append_child(&l);
                        }
                        s.stats.fonts_preconnect += 1;
                    }
                }
            }
            _ => {}
        }
    });
}

fn scan(node: &Node) {
    let Some(el) = node.dyn_ref::<Element>() else { return };
    handle(el);
    if let Ok(list) = el.query_selector_all(intern(logic::OPTIMIZE_SELECTOR)) {
        for i in 0..list.length() {
            if let Some(e) = list.item(i).and_then(|n| n.dyn_into::<Element>().ok()) {
                handle(&e);
            }
        }
    }
}

fn str_or_null(v: &JsValue) -> JsValue { if v.is_undefined() { JsValue::NULL } else { v.clone() } }

/// Page weight by the resource types the model uses. Cross-origin responses without Timing-Allow-Origin report
/// transferSize 0: those are counted in `unknown` and priced by the API at a typical size.
fn page_weight(win: &Window, nav: &JsValue) -> JsValue {
    let mut bytes: BTreeMap<&'static str, f64> = BTreeMap::new();
    let mut unknown: BTreeMap<&'static str, f64> = BTreeMap::new();
    bytes.insert("document", get_f64(nav, "transferSize").unwrap_or(0.0));
    let res = win.performance().map(|p| p.get_entries_by_type("resource")).unwrap_or_else(Array::new);
    let own = win.location().host().unwrap_or_default();
    let own = logic::strip_www(&own).to_string();
    let mut third = 0u32;
    for e in res.iter() {
        let name = get_str(&e, "name").unwrap_or_default();
        if let Ok(u) = Url::new(&name) {
            if logic::strip_www(&u.host()) != own {
                third += 1;
            }
        }
        let t = logic::resource_type(&name, &get_str(&e, "initiatorType").unwrap_or_default());
        let transfer = get_f64(&e, "transferSize").unwrap_or(0.0);
        if transfer > 0.0 {
            *bytes.entry(t).or_insert(0.0) += transfer;
        } else if get_f64(&e, "encodedBodySize") == Some(0.0) && get_str(&e, "deliveryType").as_deref() != Some("cache") {
            *unknown.entry(t).or_insert(0.0) += 1.0;
        }
    }
    let to_obj = |m: BTreeMap<&str, f64>| m.into_iter().fold(obj(), |o, (k, v)| o.f(k, v)).js();
    obj()
        .v("bytes", to_obj(bytes))
        .v("unknown", to_obj(unknown))
        .f("requests", res.length() as f64 + 1.0)
        .f("third_party", third as f64)
        .js()
}

fn report_page_complete() {
    let Some(win) = with(|s| s.win.clone()) else { return };
    let cb = Closure::once_into_js(move || {
        let nav = win.performance().map(|p| p.get_entries_by_type("navigation").get(0)).unwrap_or(JsValue::UNDEFINED);
        let load_end = get_f64(&nav, "loadEventEnd").unwrap_or(0.0);
        if !(load_end > 0.0) {
            return;
        }
        let loc = win.location();
        let url = format!("{}{}", loc.origin().unwrap_or_default(), loc.pathname().unwrap_or_default());
        let stats = with(|s| {
            obj()
                .f("lazy_images", s.stats.lazy_images as f64)
                .f("deferred_scripts", s.stats.deferred_scripts as f64)
                .f("media_preload", s.stats.media_preload as f64)
                .f("fonts_preconnect", s.stats.fonts_preconnect as f64)
                .js()
        })
        .unwrap_or(JsValue::UNDEFINED);
        js::send_message_detached(
            obj().s("type", "page-loaded").s("url", &url).f("load_ms", load_end).v("stats", stats)
                .v("page", page_weight(&win, &nav)).js(),
        );
        js::send_message_detached(
            obj().s("type", "prefetch-nav-loaded").s("url", &href(&win)).f("navigation_load_ms", load_end)
                .v("transfer_size", str_or_null(&get(&nav, "transferSize")))
                .s("delivery_type", &get_str(&nav, "deliveryType").unwrap_or_default()).js(),
        );
    });
    let _ = with(|s| s.win.set_timeout_with_callback_and_timeout_and_arguments_0(cb.unchecked_ref(), 50));
}

fn on_click(event: Event) {
    let Some(me) = event.dyn_ref::<MouseEvent>() else { return };
    if me.button() != 0 || me.meta_key() || me.ctrl_key() || me.shift_key() || me.alt_key() {
        return;
    }
    let mut anchor = event.composed_path().iter().find_map(|n| n.dyn_into::<HtmlAnchorElement>().ok());
    if anchor.is_none() {
        anchor = event
            .target()
            .and_then(|t| t.dyn_into::<Element>().ok())
            .and_then(|e| e.closest("a[href]").ok().flatten())
            .and_then(|e| e.dyn_into::<HtmlAnchorElement>().ok());
    }
    let Some(a) = anchor else { return };
    let Some(win) = with(|s| s.win.clone()) else { return };
    let Some(link) = eligible_link(&a, &page_loc(&win)) else { return };
    let page = href(&win);
    let target = route_key(&link, &page);
    if target.is_empty() {
        return;
    }
    let msg = with(|s| {
        s.candidate_routes.insert(target.clone());
        obj()
            .s("type", "prefetch-nav-start")
            .s("source_url", &page)
            .s("target_url", &target)
            .s("condition", if s.cfg.link_prefetch { "prefetch" } else { "control" })
            .b("prefetch_completed", s.completed_routes.contains(&target))
            .js()
    });
    if let Some(m) = msg {
        js::send_message_detached(m);
    }
}

fn poll_route() {
    let Some((win, current)) = with(|s| (s.win.clone(), href(&s.win))) else { return };
    let changed = with(|s| {
        if current == s.observed_route {
            return false;
        }
        s.observed_route = current.clone();
        s.candidate_routes.contains(&route_key(&current, &current))
    })
    .unwrap_or(false);
    if !changed {
        return;
    }
    let url = current.clone();
    let cb = Closure::once_into_js(move || {
        js::send_message_detached(
            obj().s("type", "prefetch-nav-loaded").s("url", &url).v("navigation_load_ms", JsValue::NULL)
                .v("transfer_size", JsValue::NULL).s("delivery_type", "").js(),
        );
    });
    let _ = win.set_timeout_with_callback_and_timeout_and_arguments_0(cb.unchecked_ref(), 700);
    queue_link_scan();
}

fn read_cfg(stored: &JsValue) -> Cfg {
    let b = |k: &str, d: bool| get(stored, k).as_bool().unwrap_or(d);
    Cfg {
        enabled: b("enabled", true),
        lazy: b("lazy", true),
        defer: b("defer", true),
        media: b("media", true),
        fonts: b("fonts", true),
        link_prefetch: b("link_prefetch", false),
    }
}

/// Entry point called by the `content.js` loader at document_start.
#[wasm_bindgen]
pub async fn start_content() {
    let Some(win) = web_sys::window() else { return };
    let Some(doc) = win.document() else { return };
    let stored = js::local_get(&js::settings_defaults()).await.unwrap_or(JsValue::UNDEFINED);
    let cfg = read_cfg(&stored);
    let is_top = win.top().ok().flatten().map(|t| JsValue::from(t) == JsValue::from(win.clone())).unwrap_or(false);
    if !cfg.enabled || !is_top {
        return;
    }
    let link_cb = Closure::<dyn FnMut(Array, MutationObserver)>::new(|_: Array, _: MutationObserver| queue_link_scan());
    let link_observer = MutationObserver::new(link_cb.as_ref().unchecked_ref()).ok();
    link_cb.forget();
    let current = href(&win);
    ST.with(|s| {
        *s.borrow_mut() = Some(State {
            cfg,
            win: win.clone(),
            doc: doc.clone(),
            candidate_routes: HashSet::new(),
            scheduled_urls: HashSet::new(),
            completed_routes: HashSet::new(),
            queue: VecDeque::new(),
            active: 0,
            failed: 0,
            succeeded: 0,
            prefetch_allowed: false,
            scan_queued: false,
            stats: Stats::default(),
            fonts_done: false,
            observed_route: current,
            seen: WeakSet::new(),
            observed_link_roots: WeakSet::new(),
            link_observer,
        })
    });

    // link prefetch: clicks, candidate discovery, and the API's permission
    let click = Closure::<dyn FnMut(Event)>::new(on_click);
    let _ = doc.add_event_listener_with_callback_and_bool("click", click.as_ref().unchecked_ref(), true);
    click.forget();
    spawn_local(async {
        let msg = obj().s("type", "prefetch-link-candidates").s("source_url", &with(|s| href(&s.win)).unwrap_or_default())
            .v("links", Array::new()).js();
        let resp = js::send_message(&msg).await.unwrap_or(JsValue::UNDEFINED);
        with(|s| s.prefetch_allowed = truthy(&get(&resp, "enabled")));
        process_links();
    });
    process_links();
    observe_link_root(&doc.clone().into());
    let scroll = Closure::<dyn FnMut()>::new(queue_link_scan);
    let opts = AddEventListenerOptions::new();
    opts.set_passive(true);
    let _ = win.add_event_listener_with_callback_and_add_event_listener_options("scroll", scroll.as_ref().unchecked_ref(), &opts);
    scroll.forget();

    // tracker deferral is done by defer_main.js in the page's world; it signals each deferred script with an event
    if cfg.defer {
        if let Some(root) = doc.document_element() {
            let _ = root.set_attribute("data-alo-defer", "1");
        }
        let deferred = Closure::<dyn FnMut()>::new(|| {
            with(|s| s.stats.deferred_scripts += 1);
        });
        let _ = doc.add_event_listener_with_callback("alo-deferred", deferred.as_ref().unchecked_ref());
        deferred.forget();
    }

    // optimize everything already parsed, then every node added later
    if let Some(root) = doc.document_element() {
        scan(&root);
    }
    let added = Closure::<dyn FnMut(Array, MutationObserver)>::new(|records: Array, _: MutationObserver| {
        for r in records.iter() {
            if let Ok(rec) = r.dyn_into::<MutationRecord>() {
                let nodes = rec.added_nodes();
                for i in 0..nodes.length() {
                    if let Some(n) = nodes.item(i) {
                        scan(&n);
                    }
                }
            }
        }
    });
    if let Ok(obs) = MutationObserver::new(added.as_ref().unchecked_ref()) {
        let init = MutationObserverInit::new();
        init.set_child_list(true);
        init.set_subtree(true);
        let _ = obs.observe_with_options(&doc, &init);
    }
    added.forget();

    // measured load time and page weight
    if doc.ready_state() == "complete" {
        report_page_complete();
    } else {
        let on_load = Closure::<dyn FnMut()>::new(report_page_complete);
        let opts = AddEventListenerOptions::new();
        opts.set_once(true);
        let _ = win.add_event_listener_with_callback_and_add_event_listener_options("load", on_load.as_ref().unchecked_ref(), &opts);
        on_load.forget();
    }

    // SPA navigations (Reddit, parts of Medium/Substack) fire no new load event: report URL changes after a tracked click
    let poll = Closure::<dyn FnMut()>::new(poll_route);
    let _ = win.set_interval_with_callback_and_timeout_and_arguments_0(poll.as_ref().unchecked_ref(), 250);
    poll.forget();
}
