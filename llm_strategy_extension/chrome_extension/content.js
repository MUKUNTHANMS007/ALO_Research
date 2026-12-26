(() => {
  const DEFAULT = 'balanced';
  const STRATEGIES = {
    balanced: { lazy_images: true, lazy_iframes: true, limit_media: true, fonts: true, prefetch_links: false },
    visual_first: { lazy_images: true, lazy_iframes: true, limit_media: false, fonts: true, prefetch_links: false },
    bandwidth_saver: { lazy_images: true, lazy_iframes: true, limit_media: true, fonts: false, prefetch_links: false },
    navigation_ready: { lazy_images: true, lazy_iframes: true, limit_media: true, fonts: true, prefetch_links: true }
  };
  let applied = new WeakSet();
  const touched = new Set();
  const originals = new WeakMap();
  let chosen = DEFAULT;

  function setStrategy(name) {
    const next = STRATEGIES[name] ? name : DEFAULT;
    if (next !== chosen) {
      for (const el of touched) {
        const old = originals.get(el);
        if (!old) continue;
        for (const attr of ['loading', 'decoding', 'fetchpriority']) {
          if (old.attrs[attr] === null) el.removeAttribute(attr); else el.setAttribute(attr, old.attrs[attr]);
        }
        if (old.preload !== null) el.preload = old.preload;
      }
      touched.clear();
      applied = new WeakSet();
      for (const hint of document.querySelectorAll('link[data-alo-font-hint], link[data-alo-prefetch]')) hint.remove();
      chosen = next;
    }
    const config = STRATEGIES[chosen];
    let changed = 0;
    const scan = root => {
      if (!root?.querySelectorAll && root?.nodeType !== 1) return;
      const elements = [];
      if (root.nodeType === 1) elements.push(root);
      if (root.querySelectorAll) elements.push(...root.querySelectorAll('img,iframe,video,audio,link[href*="fonts.googleapis.com"]'));
      for (const el of elements) {
        if (applied.has(el)) continue;
        if (!originals.has(el)) {
          originals.set(el, { attrs: { loading: el.getAttribute('loading'), decoding: el.getAttribute('decoding'), fetchpriority: el.getAttribute('fetchpriority') },
            preload: 'preload' in el ? el.preload : null });
          touched.add(el);
        }
        if (el.tagName === 'IMG' && config.lazy_images && !el.complete && !el.hasAttribute('loading') && el.getAttribute('fetchpriority') !== 'high') {
          el.loading = 'lazy'; el.decoding = 'async'; changed++;
        } else if (el.tagName === 'IFRAME' && config.lazy_iframes && !el.hasAttribute('loading')) {
          el.loading = 'lazy'; changed++;
        } else if ((el.tagName === 'VIDEO' || el.tagName === 'AUDIO') && config.limit_media && !el.autoplay && el.preload !== 'none') {
          el.preload = 'none'; changed++;
        } else if (el.tagName === 'LINK' && config.fonts && /fonts\.googleapis\.com/.test(el.href || '') && !document.querySelector('link[data-alo-font-hint]')) {
          const hint = document.createElement('link'); hint.rel = 'preconnect'; hint.href = 'https://fonts.gstatic.com'; hint.crossOrigin = 'anonymous'; hint.dataset.aloFontHint = '1';
          (document.head || document.documentElement).appendChild(hint); changed++;
        }
        applied.add(el);
      }
      if (config.prefetch_links && root.querySelectorAll) {
        let count = document.querySelectorAll('link[data-alo-prefetch]').length;
        for (const a of root.querySelectorAll('a[href]')) {
          if (count >= 20 || a.hasAttribute('download') || a.relList.contains('nofollow') || a.closest('[data-ad], [data-sponsored], .sponsored, .advertisement')) continue;
          try {
            const u = new URL(a.href);
            if (u.origin !== location.origin || !['http:', 'https:'].includes(u.protocol) || u.pathname === location.pathname) continue;
            u.hash = '';
            if (document.querySelector(`link[data-alo-prefetch][href="${CSS.escape(u.href)}"]`)) continue;
            const hint = document.createElement('link'); hint.rel = 'prefetch'; hint.href = u.href; hint.dataset.aloPrefetch = '1';
            (document.head || document.documentElement).appendChild(hint); count++; changed++;
          } catch { /* ignore invalid links */ }
        }
      }
    };
    scan(document.documentElement || document);
    return changed;
  }

  chrome.storage.local.get({ strategy: DEFAULT }).then(({ strategy }) => setStrategy(strategy)).catch(() => setStrategy(DEFAULT));
  const observer = new MutationObserver(records => records.forEach(record => record.addedNodes.forEach(node => {
    if (node.nodeType === 1) setStrategy(chosen);
  })));
  observer.observe(document, { childList: true, subtree: true });

  function signals() {
    const resources = performance.getEntriesByType('resource');
    const info = { request_count: resources.length + 1, transfer_bytes: 0, image_count: 0, script_count: 0,
      stylesheet_count: 0, font_count: 0, third_party_count: 0, network_type: navigator.connection?.effectiveType || null,
      save_data: Boolean(navigator.connection?.saveData), viewport_width: innerWidth, viewport_height: innerHeight };
    for (const item of resources) {
      try { if (new URL(item.name).host !== location.host) info.third_party_count++; } catch { /* ignore */ }
      info.transfer_bytes += item.transferSize || 0;
      const type = item.initiatorType;
      if (type === 'img' || /\.(png|jpe?g|gif|webp|avif|svg)(\?|$)/i.test(item.name)) info.image_count++;
      else if (type === 'script' || /\.m?js(\?|$)/i.test(item.name)) info.script_count++;
      else if (type === 'css' || /\.css(\?|$)/i.test(item.name)) info.stylesheet_count++;
      else if (/\.(woff2?|ttf|otf)(\?|$)/i.test(item.name)) info.font_count++;
    }
    return info;
  }
  chrome.runtime.onMessage.addListener((message, _sender, respond) => {
    if (message?.type === 'alo:get-signals') { respond({ signals: signals() }); return false; }
    if (message?.type === 'alo:apply') {
      if (!STRATEGIES[message.strategy]) { respond({ ok: false, error: 'Unknown strategy' }); return false; }
      const count = setStrategy(message.strategy);
      respond({ ok: true, applied: count }); return false;
    }
    if (message?.type === 'alo:recommendation') {
      window.dispatchEvent(new CustomEvent('alo:recommendation', { detail: message.result })); return false;
    }
  });
  chrome.storage.local.get({ mode: 'manual' }).then(({ mode }) => {
    if (mode === 'automatic') chrome.runtime.sendMessage({ type: 'alo:auto-recommend', url: location.href, signals: signals() });
  }).catch(() => {});
})();
