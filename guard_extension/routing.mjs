// Deliberately no content scripts, webRequest or access to browser history.
export const GATEWAY = "http://127.0.0.1:18765/status";
export const PROXY = "PROXY 127.0.0.1:18765";
export const SUFFIXES = ["claude.ai", "claude.com", "claudeusercontent.com", "claudeassets.com",
    "gemini.google.com"];
export const EXACT = ["api.anthropic.com", "console.anthropic.com", "gemini.google",
    "generativelanguage.googleapis.com", "assets-proxy.anthropic.com"];
export const MATCHES = [...SUFFIXES.map(h => "*://*." + h + "/*"), ...EXACT.map(h => "*://" + h + "/*")];

// DNR requestDomains always includes subdomains, so it cannot express the
// exact hosts. Anchor the expression to the actual URL authority instead.
export function blockRules() {
    // Keep each compiled RE2 expression under Chromium's 2 KiB per-rule limit.
    return [...SUFFIXES,...EXACT].flatMap((host,index) => {
        const labels = SUFFIXES.includes(host) ? "([a-z0-9_-]+\\.)*" : "";
        const regexFilter = "^(https?|wss?)://([^/?#@]*@)?" + labels +
            host.replaceAll(".", "\\.") + "\\.*(:[0-9]+)?(/|$)";
        // Without resourceTypes DNR excludes main-frame navigation.
        return [0,1].map(i => ({
            id:187650+2*index+i, priority:1, action:{type:"block"},
            condition:i ? {regexFilter,resourceTypes:["main_frame"]} : {regexFilter}
        }));
    });
}

export function targeted(raw) {
    const host = String(raw).toLowerCase().replace(/\.+$/, "");
    return EXACT.includes(host) || SUFFIXES.some(base => host === base || host.endsWith("." + base));
}

export function eligible(tab) {
    if (!tab || tab.incognito || !Number.isInteger(tab.id) || tab.id < 0 || !tab.url) return false;
    try {
        const u = new URL(tab.url);
        return (u.protocol === "https:" || u.protocol === "http:") && targeted(u.hostname);
    } catch { return false; }
}

export function baseline(mode, reported) {
    if (mode === "direct") return {proxy:"DIRECT", bypass:[]};
    if (mode !== "system" || reported?.mode !== "system" || !Array.isArray(reported.bypass)) return null;
    if (reported.proxy === "DIRECT") return reported.bypass.length ? null : {proxy:"DIRECT", bypass:[]};
    const addr = typeof reported.proxy === "string" && /^PROXY 127\.0\.0\.1:([1-9]\d{0,4})$/.exec(reported.proxy);
    if (!addr || +addr[1] > 65535 || reported.proxy === PROXY || reported.bypass.length > 128) return null;
    if (reported.bypass.some(item => typeof item !== "string" ||
        !(item.toLowerCase() === "<local>" || /^[a-z0-9.*-]{1,128}$/i.test(item)))) return null;
    return {proxy:reported.proxy, bypass:[...new Set(reported.bypass.map(x => x.toLowerCase()))].sort()};
}

export function makePac(mode, reported) {
    const prior = baseline(mode, reported);
    if (!prior) throw new Error("unsupported");
    // Use only fixed, allowlisted literals. PAC does no DNS lookup and gives AI
    // destinations exactly one route. Fallbacks would leak traffic on failure.
    return [
        "function FindProxyForURL(url, host) {",
        "  host = String(host).toLowerCase().replace(/\\.+$/, '');",
        "  var exact = " + JSON.stringify(EXACT) + ";",
        "  var suffix = " + JSON.stringify(SUFFIXES) + ";",
        "  var i, s;",
        "  for (i=0; i<exact.length; i++) if (host===exact[i]) return '" + PROXY + "';",
        "  for (i=0; i<suffix.length; i++) {",
        "    s = suffix[i];",
        "    if (host===s || host.slice(-s.length-1)==='.'+s) return '" + PROXY + "';",
        "  }",
        "  if (host==='127.0.0.1' || host==='localhost' || host==='[::1]' || host==='::1') return 'DIRECT';",
        "  var bypass = " + JSON.stringify(prior.bypass) + ";",
        "  for (i=0; i<bypass.length; i++) {",
        "    s = bypass[i];",
        "    if (s==='<local>') {",
        "      if (host.indexOf('.')===-1 && host.indexOf(':')===-1) return 'DIRECT';",
        "    } else if (shExpMatch(host, s)) return 'DIRECT';",
        "  }",
        "  return '" + prior.proxy + "';",
        "}"
    ].join("\n");
}

export async function gateway(fetcher=fetch) {
    try {
        const response = await fetcher(GATEWAY, {
            method:"GET", headers:{"X-AI-Manager":"1"}, cache:"no-store", credentials:"omit",
            redirect:"error", referrerPolicy:"no-referrer", signal:AbortSignal.timeout(2200)
        });
        if (!response.ok) return null;
        const raw = await response.text();
        if (raw.length > 24000) return null;
        const obj = JSON.parse(raw);
        if (obj?.version !== 1 || typeof obj.online !== "boolean" ||
            typeof obj.epoch !== "string" || obj.epoch.length > 256 || (obj.online && !obj.epoch) ||
            typeof obj.seen?.claude !== "boolean" || typeof obj.seen?.gemini !== "boolean") return null;
        return {online:obj.online, epoch:obj.epoch, baseline:obj.baseline,
            seen:{claude:obj.seen.claude, gemini:obj.seen.gemini}};
    } catch { return null; }
}
