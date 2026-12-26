// Applies page-level optimizations and reports the measured load time. Everything is best effort and reversible
// (just reload with the extension off).
(async () => {
  const DEFAULTS = { enabled: true, lazy: true, defer: true, media: true, fonts: true, link_prefetch: false };
  let cfg = DEFAULTS;
  try { cfg = { ...DEFAULTS, ...(await chrome.storage.local.get(DEFAULTS)) }; } catch { /* use defaults */ }
  if (!cfg.enabled || window.top !== window) return;

  const candidateRoutes = new Set();
  const scheduledUrls = new Set();
  const completedPrefetchRoutes = new Set();
  const prefetchQueue = [];
  let activePrefetches = 0;
  let failedPrefetches = 0;
  let successfulPrefetches = 0;
  const MAX_ACTIVE_PREFETCHES = 3;
  function reportPrefetchProgress() {
    try {
      chrome.runtime.sendMessage({ type: 'prefetch-progress', url: location.href,
        scheduled: scheduledUrls.size, completed: successfulPrefetches,
        active: activePrefetches, queued: prefetchQueue.length, failed: failedPrefetches });
    } catch { /* diagnostics must never affect page behavior */ }
  }
  const observedLinkRoots = new WeakSet();
  const linkObserver = new MutationObserver(() => queueLinkScan());
  function observeLinkRoot(root) {
    if (observedLinkRoots.has(root)) return;
    observedLinkRoots.add(root);
    linkObserver.observe(root, { childList: true, subtree: true });
  }
  function routeKey(raw) {
    try { const u = new URL(raw, location.href); u.search = ''; u.hash = ''; return u.origin + u.pathname; }
    catch { return ''; }
  }
  function eligibleLink(anchor) {
    if (!anchor || anchor.hasAttribute('download')) return false;
    const rel = (anchor.rel || '').toLowerCase().split(/\s+/);
    if (rel.includes('sponsored')) return false;
    if (anchor.closest('[data-ad], [data-sponsored], [aria-label*="sponsored" i], .sponsored, .advertisement, .advertising, [id*="ad-container" i], [class*="ad-container" i], [data-testid*="ad-container" i], [data-testid*="advert" i], [data-testid*="sponsor" i], [class*="promoted" i], [id*="promoted" i]')) return false;
    const label = `${anchor.innerText || ''} ${anchor.getAttribute('aria-label') || ''}`.trim();
    if (/\b(report this ad|sponsored|advertisement)\b/i.test(label)) return false;
    const card = anchor.closest('article, li, [role="article"], [data-testid*="post" i], .s-post-summary, shreddit-post');
    if (card && /\breport this ad\b|\bsponsored\b/i.test(card.innerText || '')) return false;
    try {
      const u = new URL(anchor.href);
      if (!['http:', 'https:'].includes(u.protocol) || u.origin !== location.origin) return false;
      if (u.pathname === location.pathname && !u.search) return false;
      if (/\/(ads?|advertisements?|click|out|logout|signout|unsubscribe|delete|remove|checkout)\//i.test(u.pathname)) return false;
      return true;
    } catch { return false; }
  }
  function likelyLinks() {
    const anchors = [];
    function collect(root) {
      if (!root || !root.querySelectorAll) return;
      observeLinkRoot(root);
      anchors.push(...root.querySelectorAll('a[href]'));
      for (const host of root.querySelectorAll('*')) if (host.shadowRoot) collect(host.shadowRoot);
    }
    collect(document);
    return anchors.filter(eligibleLink);
  }
  document.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const anchor = event.composedPath().find(node => node instanceof HTMLAnchorElement) ||
      (event.target && event.target.closest && event.target.closest('a[href]'));
    if (!eligibleLink(anchor)) return;
    const target = routeKey(anchor.href);
    if (!target) return;
    candidateRoutes.add(target);
    try {
      chrome.runtime.sendMessage({ type: 'prefetch-nav-start', source_url: location.href,
        target_url: target, condition: cfg.link_prefetch ? 'prefetch' : 'control',
        prefetch_completed: completedPrefetchRoutes.has(target) });
    } catch { /* telemetry is optional */ }
  }, true);
  let prefetchAllowed = false;
  function pumpPrefetchQueue() {
    while (prefetchAllowed && activePrefetches < MAX_ACTIVE_PREFETCHES && prefetchQueue.length) {
      const url = prefetchQueue.shift();
      activePrefetches++;
      reportPrefetchProgress();
      fetch(url, { credentials: 'include', cache: 'default', mode: 'same-origin', redirect: 'follow' })
        .then(async response => {
          if (response.body) {
            const reader = response.body.getReader();
            while (!(await reader.read()).done) { /* Drain the response so cacheable bodies finish downloading. */ }
          }
          if (response.ok) { completedPrefetchRoutes.add(routeKey(url)); successfulPrefetches++; }
          else failedPrefetches++;
        })
        .catch(() => { failedPrefetches++; })
        .finally(() => { activePrefetches--; reportPrefetchProgress(); pumpPrefetchQueue(); });
    }
  }
  function processLinks() {
    const candidates = likelyLinks();
    for (const anchor of candidates) {
      const route = routeKey(anchor.href);
      if (route) candidateRoutes.add(route);
    }
    if (!cfg.link_prefetch || !prefetchAllowed) return;
    for (const anchor of candidates) {
      const u = new URL(anchor.href);
      u.hash = '';
      if (scheduledUrls.has(u.href)) continue;
      scheduledUrls.add(u.href);
      prefetchQueue.push(u.href);
    }
    pumpPrefetchQueue();
    reportPrefetchProgress();
  }
  chrome.runtime.sendMessage({ type: 'prefetch-link-candidates', source_url: location.href, links: [] }, response => {
    prefetchAllowed = Boolean(response && response.enabled);
    processLinks();
  });
  processLinks();
  let scanQueued = false;
  const queueLinkScan = () => {
    if (scanQueued) return;
    scanQueued = true;
    requestAnimationFrame(() => { scanQueued = false; processLinks(); });
  };
  observeLinkRoot(document);
  addEventListener('scroll', queueLinkScan, { passive: true });

  const stats = { lazy_images: 0, deferred_scripts: 0, media_preload: 0, fonts_preconnect: 0 };
  if (cfg.defer) {
    document.documentElement.dataset.aloDefer = '1';
    document.addEventListener('alo-deferred', () => { stats.deferred_scripts++; });
  }

  const seen = new WeakSet();
  const fonts = { done: false };
  function handle(el) {
    if (!el || seen.has(el)) return;
    const tag = el.tagName;
    if (tag === 'IMG' && cfg.lazy) {
      seen.add(el);
      // leave explicit priority hints and already-eager images alone (likely the main/LCP image)
      if (!el.hasAttribute('loading') && el.getAttribute('fetchpriority') !== 'high' && !el.complete) {
        el.loading = 'lazy'; el.decoding = 'async'; stats.lazy_images++;
      }
    } else if (tag === 'IFRAME' && cfg.lazy) {
      seen.add(el);
      if (!el.hasAttribute('loading')) { el.loading = 'lazy'; stats.lazy_images++; }
    } else if ((tag === 'VIDEO' || tag === 'AUDIO') && cfg.media) {
      seen.add(el);
      if (!el.autoplay && el.preload !== 'none') { el.preload = 'none'; stats.media_preload++; }
    } else if (tag === 'LINK' && cfg.fonts && !fonts.done && /fonts\.googleapis\.com/.test(el.href || '')) {
      fonts.done = true;
      const l = document.createElement('link');
      l.rel = 'preconnect'; l.href = 'https://fonts.gstatic.com'; l.crossOrigin = 'anonymous';
      (document.head || document.documentElement).appendChild(l); stats.fonts_preconnect++;
    }
  }
  const scan = root => {
    if (root.nodeType !== 1) return;
    handle(root);
    if (root.querySelectorAll) root.querySelectorAll('img,iframe,video,audio,link[href*="fonts.googleapis.com"]').forEach(handle);
  };
  new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(scan))).observe(document, { childList: true, subtree: true });

  // Page weight by the same resource types the model uses. Cross-origin responses without Timing-Allow-Origin report
  // transferSize 0 (the browser hides it): those are counted in `unknown` and priced by the API at a typical size.
  function typeOf(e) {
    const path = e.name.split(/[?#]/)[0].toLowerCase();
    if (/\.(woff2?|ttf|otf|eot)$/.test(path)) return 'font';
    if (/\.(png|jpe?g|gif|webp|avif|svg|ico|bmp)$/.test(path)) return 'image';
    if (/\.(mp4|webm|m3u8|mp3|ogg|wav|m4a|mpd)$/.test(path)) return 'media';
    if (/\.m?js$/.test(path)) return 'script';
    if (/\.css$/.test(path)) return 'stylesheet';
    switch (e.initiatorType) {
      case 'script': return 'script';
      case 'img': case 'image': return 'image';
      case 'video': case 'audio': return 'media';
      case 'xmlhttprequest': case 'fetch': return 'xhr_fetch';
      default: return 'other';
    }
  }
  function pageWeight(nav) {
    const bytes = { document: nav.transferSize || 0 }, unknown = {};
    const res = performance.getEntriesByType('resource');
    // third-party = requests to a host other than the page's own (www. ignored), as the model's training data counts them
    const own = location.host.replace(/^www\./, '');
    let third = 0;
    for (const e of res) {
      try { if (new URL(e.name).host.replace(/^www\./, '') !== own) third++; } catch { /* ignore data: URLs etc. */ }
      const t = typeOf(e);
      if (e.transferSize > 0) bytes[t] = (bytes[t] || 0) + e.transferSize;
      else if (e.encodedBodySize === 0 && e.deliveryType !== 'cache') unknown[t] = (unknown[t] || 0) + 1;
    }
    return { bytes, unknown, requests: res.length + 1, third_party: third };
  }

  const reportPageComplete = () => setTimeout(() => {
    const nav = performance.getEntriesByType('navigation')[0];
    if (!nav || !(nav.loadEventEnd > 0)) return;
    try {
      chrome.runtime.sendMessage({ type: 'page-loaded', url: location.origin + location.pathname, load_ms: nav.loadEventEnd,
                                   stats, page: pageWeight(nav) });
      chrome.runtime.sendMessage({ type: 'prefetch-nav-loaded', url: location.href,
        navigation_load_ms: nav.loadEventEnd, transfer_size: nav.transferSize,
        delivery_type: nav.deliveryType || '' });
    } catch { /* extension reloaded */ }
  }, 50);
  if (document.readyState === 'complete') reportPageComplete();
  else addEventListener('load', reportPageComplete, { once: true });

  // SPA navigations (Reddit and parts of Medium/Substack) do not fire another
  // window load event. Detect URL changes after a tracked click and report them.
  let observedRoute = location.href;
  setInterval(() => {
    if (location.href === observedRoute) return;
    observedRoute = location.href;
    if (!candidateRoutes.has(routeKey(observedRoute))) return;
    setTimeout(() => chrome.runtime.sendMessage({ type: 'prefetch-nav-loaded', url: observedRoute,
      navigation_load_ms: null, transfer_size: null, delivery_type: '' }), 700);
    queueLinkScan();
  }, 250);
})();
