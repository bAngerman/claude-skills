// Helpers for driving Laravel / Livewire 3 pages from k6. Also handed to custom logins
// as ctx.lw.

export function csrfToken(html) {
    const meta = html.match(/<meta[^>]+name="csrf-token"[^>]+content="([^"]+)"/);
    if (meta) return meta[1];
    const input = html.match(/<input[^>]+name="_token"[^>]+value="([^"]+)"/)
        || html.match(/<input[^>]+value="([^"]+)"[^>]+name="_token"/);
    return input ? input[1] : null;
}

function absolute(uri, base) {
    if (/^https?:\/\//.test(uri)) return uri;
    return base + (uri.charAt(0) === '/' ? uri : '/' + uri);
}

// The Livewire update endpoint. data-update-uri is authoritative: stock Filament pages
// also carry an unrelated "uri":"\/admin\/login", so a bare "uri" match is only trusted
// when it ends in /update.
export function updateUri(html, base) {
    const attr = html.match(/data-update-uri="([^"]+)"/);
    if (attr) return absolute(attr[1], base);
    const json = html.match(/"uri"\s*:\s*"([^"]*\/update)"/);
    if (json) return absolute(json[1].replace(/\\\//g, '/'), base);
    return base + '/livewire/update';
}

function decodeEntities(s) {
    return s.replace(/&quot;/g, '"').replace(/&#039;/g, "'").replace(/&lt;/g, '<')
        .replace(/&gt;/g, '>').replace(/&amp;/g, '&');
}

// The raw snapshot string of the named component, from an HTML page or a Livewire
// update response (including HTML nested in effects).
export function findSnapshot(body, componentName) {
    function fromHtml(html) {
        const re = /wire:snapshot="([^"]+)"/g;
        let m;
        while ((m = re.exec(html)) !== null) {
            const decoded = decodeEntities(m[1]);
            try {
                const s = JSON.parse(decoded);
                if (s && s.memo && s.memo.name === componentName) return decoded;
            } catch (e) { /* not this one */ }
        }
        return null;
    }
    if (body && body.trim().charAt(0) === '{') {
        try {
            const obj = JSON.parse(body);
            const comps = obj.components || [];
            for (let i = 0; i < comps.length; i++) {
                const c = comps[i];
                if (c.snapshot) {
                    try {
                        const s = JSON.parse(c.snapshot);
                        if (s && s.memo && s.memo.name === componentName) return c.snapshot;
                    } catch (e) { /* skip */ }
                }
                if (c.effects && c.effects.html) {
                    const nested = fromHtml(c.effects.html);
                    if (nested) return nested;
                }
            }
        } catch (e) { /* not JSON */ }
    }
    return fromHtml(body || '');
}

export function livewireHeaders(csrf, base, referer, extra) {
    return Object.assign({
        'Content-Type': 'application/json',
        'Accept': 'text/html, application/xhtml+xml',
        'X-Livewire': 'true',
        'X-CSRF-TOKEN': csrf,
        'X-Requested-With': 'XMLHttpRequest',
        'Origin': base,
        'Referer': referer,
    }, extra || {});
}

// A real login answers with a redirect effect. A throttled or rejected submit still
// returns 200, re-rendering the form without one.
export function hasRedirect(body) {
    try {
        const obj = JSON.parse(body);
        return (obj.components || []).some(function (c) { return c.effects && c.effects.redirect; });
    } catch (e) {
        return (body || '').indexOf('"redirect"') !== -1;
    }
}

// Parsed snapshot data of every component in an update response.
export function responseSnapshots(body) {
    try {
        return (JSON.parse(body).components || []).map(function (c) {
            try { return JSON.parse(c.snapshot); } catch (e) { return null; }
        }).filter(Boolean);
    } catch (e) {
        return [];
    }
}
