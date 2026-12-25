//! Pure decision logic shared by the content script and the service worker. No browser APIs here, so everything in
//! this module is unit-tested natively with `cargo test`.

/// Methods reported to the API, keyed by the content-script statistic that shows the method was applied.
pub const METHODS: [(&str, &str); 4] = [
    ("lazy_images", "Lazy-load images"),
    ("deferred_scripts", "Defer third-party scripts"),
    ("media_preload", "Compress / defer media"),
    ("fonts_preconnect", "Limit web fonts"),
];

/// Settings stored in `chrome.storage.local`, with their defaults.
pub const SETTINGS: [(&str, bool); 6] = [
    ("enabled", true),
    ("lazy", true),
    ("defer", true),
    ("media", true),
    ("fonts", true),
    ("link_prefetch", false),
];

/// Selector for ad containers whose links must never be prefetched.
pub const AD_SELECTOR: &str = "[data-ad], [data-sponsored], [aria-label*=\"sponsored\" i], .sponsored, .advertisement, \
    .advertising, [id*=\"ad-container\" i], [class*=\"ad-container\" i], [data-testid*=\"ad-container\" i], \
    [data-testid*=\"advert\" i], [data-testid*=\"sponsor\" i], [class*=\"promoted\" i], [id*=\"promoted\" i]";

/// Selector for the "card" around a link (post, list item) that may carry a sponsored label.
pub const CARD_SELECTOR: &str = "article, li, [role=\"article\"], [data-testid*=\"post\" i], .s-post-summary, shreddit-post";

/// Elements the content script optimizes.
pub const OPTIMIZE_SELECTOR: &str = "img,iframe,video,audio,link[href*=\"fonts.googleapis.com\"]";

pub const MAX_ACTIVE_PREFETCHES: u32 = 3;

/// Parts of an absolute http(s) URL as serialized by the browser (`anchor.href`, `location.href`), parsed in Rust so
/// that no JavaScript `URL` object is created per link.
#[derive(Debug, PartialEq)]
pub struct UrlParts<'a> {
    pub scheme: &'a str,
    /// scheme://host[:port] without user info, as `URL.origin`
    pub origin: String,
    /// as `URL.pathname` ("/" when empty)
    pub path: &'a str,
    /// as `URL.search` (empty when there is no query or only "?")
    pub search: &'a str,
    /// the URL with the fragment removed (as `u.hash = ''; u.href`)
    pub without_hash: &'a str,
}

impl UrlParts<'_> {
    /// origin + pathname: the route key used to match clicks, prefetches and navigations.
    pub fn route(&self) -> String {
        format!("{}{}", self.origin, self.path)
    }
}

pub fn parse_http_url(href: &str) -> Option<UrlParts<'_>> {
    let without_hash = href.split('#').next().unwrap_or("");
    let (scheme, rest) = without_hash.split_once("://")?;
    if scheme != "http" && scheme != "https" {
        return None;
    }
    let auth_end = rest.find(['/', '?']).unwrap_or(rest.len());
    let authority = &rest[..auth_end];
    let host = authority.rsplit_once('@').map(|(_, h)| h).unwrap_or(authority);
    if host.is_empty() {
        return None;
    }
    let tail = &rest[auth_end..];
    let (path, query) = match tail.find('?') {
        Some(q) => (&tail[..q], &tail[q..]),
        None => (tail, ""),
    };
    Some(UrlParts {
        scheme,
        origin: format!("{scheme}://{host}"),
        path: if path.is_empty() { "/" } else { path },
        search: if query == "?" { "" } else { query },
        without_hash,
    })
}

fn is_word_byte(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_'
}

/// Case-insensitive search for whole-word phrases (JavaScript `/\b(p1|p2)\b/i`).
pub fn contains_phrase(text: &str, phrases: &[&str]) -> bool {
    let hay = text.to_ascii_lowercase();
    let bytes = hay.as_bytes();
    phrases.iter().any(|p| {
        let needle = p.to_ascii_lowercase();
        let mut from = 0;
        while let Some(pos) = hay[from..].find(&needle) {
            let start = from + pos;
            let end = start + needle.len();
            let left_ok = start == 0 || !is_word_byte(bytes[start - 1]);
            let right_ok = end == bytes.len() || !is_word_byte(bytes[end]);
            if left_ok && right_ok {
                return true;
            }
            from = start + 1;
            while from < hay.len() && !hay.is_char_boundary(from) {
                from += 1;
            }
            if from >= hay.len() {
                break;
            }
        }
        false
    })
}

/// True when a path contains an action/ad segment between two slashes, e.g. `/logout/` or `/ads/x`
/// (JavaScript `/\/(ads?|advertisements?|click|out|logout|signout|unsubscribe|delete|remove|checkout)\//i`).
pub fn blocked_path(path: &str) -> bool {
    const BLOCKED: [&str; 12] = [
        "ad", "ads", "advertisement", "advertisements", "click", "out", "logout", "signout", "unsubscribe", "delete",
        "remove", "checkout",
    ];
    let lower = path.to_ascii_lowercase();
    let parts: Vec<&str> = lower.split('/').collect();
    // a segment counts only when it has a slash on both sides: skip the text before the first slash and after the last
    parts.len() >= 3 && parts[1..parts.len() - 1].iter().any(|seg| BLOCKED.contains(seg))
}

/// `rel` attribute contains the token "sponsored".
pub fn rel_is_sponsored(rel: &str) -> bool {
    rel.split_ascii_whitespace().any(|t| t.eq_ignore_ascii_case("sponsored"))
}

/// Resource type of a Resource Timing entry, using the same classes as the model's training data.
pub fn resource_type(name: &str, initiator_type: &str) -> &'static str {
    let path = name.split(['?', '#']).next().unwrap_or("").to_ascii_lowercase();
    let has_ext = |exts: &[&str]| exts.iter().any(|e| path.ends_with(&format!(".{e}")));
    if has_ext(&["woff", "woff2", "ttf", "otf", "eot"]) {
        return "font";
    }
    if has_ext(&["png", "jpg", "jpeg", "gif", "webp", "avif", "svg", "ico", "bmp"]) {
        return "image";
    }
    if has_ext(&["mp4", "webm", "m3u8", "mp3", "ogg", "wav", "m4a", "mpd"]) {
        return "media";
    }
    if has_ext(&["js", "mjs"]) {
        return "script";
    }
    if has_ext(&["css"]) {
        return "stylesheet";
    }
    match initiator_type {
        "script" => "script",
        "img" | "image" => "image",
        "video" | "audio" => "media",
        "xmlhttprequest" | "fetch" => "xhr_fetch",
        _ => "other",
    }
}

/// Host without a leading `www.` (third-party requests are counted against this).
pub fn strip_www(host: &str) -> &str {
    host.strip_prefix("www.").unwrap_or(host)
}

/// API method names the extension did not apply on this page, given a lookup of the content-script statistics.
pub fn disabled_methods(stat: impl Fn(&str) -> f64) -> Vec<&'static str> {
    METHODS.iter().filter(|(k, _)| !(stat(k) > 0.0)).map(|(_, v)| *v).collect()
}

/// Toolbar badge for the predicted saving in seconds: "-350" for 0.35 s, empty when nothing is saved.
pub fn badge_text(saved_s: f64) -> String {
    if saved_s > 0.0 {
        format!("-{}", js_round(saved_s * 1000.0))
    } else {
        String::new()
    }
}

/// JavaScript `Math.round` (halves round toward +infinity).
pub fn js_round(x: f64) -> i64 {
    (x + 0.5).floor() as i64
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn phrases_need_word_boundaries() {
        assert!(contains_phrase("Sponsored", &["sponsored"]));
        assert!(contains_phrase("This is an ADVERTISEMENT.", &["advertisement"]));
        assert!(contains_phrase("click to Report this ad now", &["report this ad"]));
        assert!(!contains_phrase("unsponsored content", &["sponsored"]));
        assert!(!contains_phrase("sponsoredby", &["sponsored"]));
        assert!(!contains_phrase("", &["sponsored"]));
        assert!(contains_phrase("é sponsored é", &["sponsored"]));
        assert!(contains_phrase("x_sponsored sponsored", &["sponsored"]));
    }

    #[test]
    fn blocked_paths_match_the_js_regex() {
        assert!(blocked_path("/logout/"));
        assert!(blocked_path("/a/ads/b"));
        assert!(blocked_path("/Checkout/step"));
        assert!(blocked_path("/ad/"));
        assert!(!blocked_path("/logout"));
        assert!(!blocked_path("/reading/about-ads"));
        assert!(!blocked_path("/"));
        assert!(!blocked_path("/news/2026/story"));
        assert!(!blocked_path("/outlook/x"));
    }

    #[test]
    fn url_parts_match_the_url_api() {
        let u = parse_http_url("https://www.bbc.co.uk/news/world?x=1&y=2#top").unwrap();
        assert_eq!(u.origin, "https://www.bbc.co.uk");
        assert_eq!(u.path, "/news/world");
        assert_eq!(u.search, "?x=1&y=2");
        assert_eq!(u.without_hash, "https://www.bbc.co.uk/news/world?x=1&y=2");
        assert_eq!(u.route(), "https://www.bbc.co.uk/news/world");
        let u = parse_http_url("http://127.0.0.1:8765?q").unwrap();
        assert_eq!((u.origin.as_str(), u.path, u.search), ("http://127.0.0.1:8765", "/", "?q"));
        let u = parse_http_url("https://user:pw@example.com:8443/a/?#").unwrap();
        assert_eq!((u.origin.as_str(), u.path, u.search), ("https://example.com:8443", "/a/", ""));
        assert_eq!(u.without_hash, "https://user:pw@example.com:8443/a/?");
        let u = parse_http_url("http://[::1]:8000/x").unwrap();
        assert_eq!(u.origin, "http://[::1]:8000");
        assert!(parse_http_url("mailto:a@b.c").is_none());
        assert!(parse_http_url("javascript:void(0)").is_none());
        assert!(parse_http_url("ftp://x.org/f").is_none());
        assert!(parse_http_url("https:///nohost").is_none());
    }

    #[test]
    fn rel_tokens() {
        assert!(rel_is_sponsored("nofollow Sponsored"));
        assert!(!rel_is_sponsored("noopener"));
        assert!(!rel_is_sponsored(""));
    }

    #[test]
    fn resource_types() {
        assert_eq!(resource_type("https://x.com/a.woff2?v=1", "css"), "font");
        assert_eq!(resource_type("https://x.com/a.JPG#frag", "img"), "image");
        assert_eq!(resource_type("https://x.com/v.m3u8", "fetch"), "media");
        assert_eq!(resource_type("https://x.com/app.mjs", "script"), "script");
        assert_eq!(resource_type("https://x.com/s.css", "link"), "stylesheet");
        assert_eq!(resource_type("https://x.com/api/data", "fetch"), "xhr_fetch");
        assert_eq!(resource_type("https://x.com/api/data", "xmlhttprequest"), "xhr_fetch");
        assert_eq!(resource_type("https://x.com/pixel", "image"), "image");
        assert_eq!(resource_type("https://x.com/clip", "video"), "media");
        assert_eq!(resource_type("https://x.com/thing", "link"), "other");
        assert_eq!(resource_type("https://x.com/js", "other"), "other");
    }

    #[test]
    fn disabled_and_badge() {
        let d = disabled_methods(|k| if k == "lazy_images" { 3.0 } else { 0.0 });
        assert_eq!(d, vec!["Defer third-party scripts", "Compress / defer media", "Limit web fonts"]);
        assert_eq!(badge_text(0.35), "-350");
        assert_eq!(badge_text(0.0), "");
        assert_eq!(badge_text(-1.0), "");
        assert_eq!(badge_text(0.0125), "-13");
        assert_eq!(strip_www("www.bbc.co.uk"), "bbc.co.uk");
        assert_eq!(strip_www("news.bbc.co.uk"), "news.bbc.co.uk");
    }
}
