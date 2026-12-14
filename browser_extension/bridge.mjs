import {MATCHES, baseline, blockRules, eligible, makePac} from "./routing.mjs";

const OURS = "controlled_by_this_extension";
const FREE = "controllable_by_this_extension";
const INSTALL = "aiRulesV1";
const VISIT = "aiVisitV1";
const CONFIRM = "aiConfirmationV1";
const SCOPE = "regular_only";
// Chromium keeps these preferences separately. Removing the top preference
// exposes another mandatory PAC synchronously, before the worker can react.
const BACKUP = "regular";
const STANDBY = "\n// AI Network Manager standby";
const LOCK = "\n// AI Network Manager independent";
const pac = data => ({mode:"pac_script",pacScript:{mandatory:true,data}});

async function digest(text) {
    const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
    return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, "0")).join("");
}

function inlineScript(value) {
    const pac = value?.pacScript;
    if (value?.mode !== "pac_script" || pac?.mandatory !== true) return "";
    if (typeof pac.data === "string") return pac.data;
    // Some Chromium versions serialize an inline script as a data URL.
    if (typeof pac.url !== "string" || pac.url.length > 32000) return "";
    const match = /^data:[^,]*,(.*)$/.exec(pac.url);
    if (!match) return "";
    try {
        const data = decodeURIComponent(match[1]);
        return /;base64,/i.test(pac.url.split(",",1)[0] + ",") ? atob(data) : data;
    } catch { return ""; }
}

function available(setting) {
    return setting?.levelOfControl === FREE && ["direct", "system"].includes(setting.value?.mode);
}

export function createBridge(api) {
    const {local, session, settings, tabs, probe} = api;
    const load = async (storage, key) => (await storage.get(key))[key];
    const save = (storage, key, value) => storage.set({[key]:value});
    const current = () => settings.get({incognito:false});
    const matching = async () => (await tabs.query({url:MATCHES})).filter(eligible).map(t => t.id);

    async function reconcile(rules, needed, sessionOnly) {
        const ids = rules.map(r => r.id);
        const read = async () => (await (sessionOnly ? api.dnr.getSessionRules() :
            api.dnr.getDynamicRules())).filter(rule => ids.includes(rule.id));
        function matches(actual) {
            if (!needed) return !actual.length;
            return rules.every(r => actual.some(item => item.id === r.id && item.action.type === r.action.type &&
                item.priority === r.priority &&
                item.condition.regexFilter === r.condition.regexFilter &&
                String(item.condition.resourceTypes || []) === String(r.condition.resourceTypes || [])));
        }
        if (!matches(await read())) {
            const update = {removeRuleIds:ids, addRules:needed ? rules : []};
            if (sessionOnly) await api.dnr.updateSessionRules(update);
            else await api.dnr.updateDynamicRules(update);
            if (!matches(await read())) throw new Error("guard");
        }
    }

    // Persistent blocks survive a browser restart. Only a verified mandatory
    // route gets a higher-priority allow, which expires with the browser session.
    async function setGuard(armed, routed=false) {
        const deny = blockRules();
        const allow = deny.map(r => ({...r,id:r.id+100,priority:2,action:{type:"allow"}}));
        if (!routed) await reconcile(allow,false,true);
        await reconcile(deny,armed,false);
        if (armed && !await api.hasHosts()) throw new Error("guard");
        if (routed) await reconcile(allow,true,true);
    }

    const owns = (setting,data) => setting?.levelOfControl === OURS &&
        !!data && inlineScript(setting.value) === data;
    async function writeRoute(scope,data) {
        await settings.set({scope,value:pac(data)});
        const after = await current();
        if (!owns(after,data)) throw new Error("verify");
        return after;
    }
    async function clearRoutes() {
        // Leave the top layer in force until the underlying preference is gone.
        await settings.clear({scope:BACKUP});
        await settings.clear({scope:SCOPE});
    }
    let backupChecked = false, lockDominant = false;
    // Only regenerate from validated settings, never execute saved script text.
    // There is no gateway request, tab enumeration or new consent on startup.
    async function watch() {
        const installed = await load(local,INSTALL);
        const armed = installed?.armed === true && ["system","direct"].includes(installed.mode) &&
            /^[a-f0-9]{64}$/.test(installed.hash);
        let setting, valid = false, guardError = false, standby = false;
        try {
            setting = await current();
            if (armed) {
                const data = makePac(installed.mode,installed.prior);
                if (await digest(data) !== installed.hash) throw new Error("verify");
                valid = owns(setting,data);
                // A separately installed extension may win Chromium's precedence
                // election. Accept it only after a live, ID-bound confirmation.
                if (installed.standby && inlineScript(setting.value) === data+LOCK) {
                    const lock = await api.guard?.({action:"ensure",mode:installed.mode,prior:installed.prior});
                    setting = await current();
                    standby = valid = !!lock?.ok && lock.active && inlineScript(setting.value) === data+LOCK;
                    if (valid && (!backupChecked || !lockDominant)) {
                        await settings.set({scope:BACKUP,value:pac(data+STANDBY)});
                        await settings.set({scope:SCOPE,value:pac(data)});
                        setting = await current();
                        valid = backupChecked = owns(setting,data) || inlineScript(setting.value) === data+LOCK;
                        lockDominant = !owns(setting,data);
                        await session.remove([VISIT,CONFIRM]);
                    }
                }
                if (!valid) {
                    backupChecked = false;
                    await session.remove([VISIT,CONFIRM]);
                    // A missing preference may be repaired while offline, but
                    // never replace a policy, another extension or a new mode.
                    const latest = await current();
                    if (available(latest) && latest.value.mode === installed.mode && await api.hasHosts()) {
                        const check = await current();
                        if (!available(check) || check.value.mode !== installed.mode) throw new Error("conflict");
                        setting = await writeRoute(BACKUP,data+STANDBY);
                    } else setting = latest;
                    if (owns(setting,data+STANDBY)) {
                        setting = await writeRoute(SCOPE,data);
                        backupChecked = true;
                    }
                    valid = owns(setting,data);
                }
                if (valid && !backupChecked) {
                    // The API only exposes the effective preference. Re-seed the
                    // lower layer once on worker startup without dropping the top.
                    await settings.set({scope:BACKUP,value:pac(data+STANDBY)});
                    setting = await current();
                    valid = backupChecked = owns(setting,data);
                }
                if (valid && installed.standby && !standby) {
                    const lock = await api.guard?.({action:"ensure",mode:installed.mode,prior:installed.prior});
                    setting = await current();
                    standby = !!lock?.ok;
                    lockDominant = standby && lock.active;
                    valid = owns(setting,data) || (standby && lock.active && inlineScript(setting.value) === data+LOCK);
                }
            }
        } catch {
            valid = false;
            if (armed) await session.remove([VISIT,CONFIRM]);
        }
        const lost = !!armed && !valid;
        try { await setGuard(!!armed,valid); } catch { guardError = true; }
        return {lost, blocked:lost && !guardError, guardError, installed, setting, valid,standby};
    }

    async function inspect() {
        const {setting,installed,valid,blocked,guardError,standby} = await watch();
        if (!setting) throw new Error("browser");
        const [info,ids] = await Promise.all([probe(), matching()]);
        const ours = setting.levelOfControl === OURS;
        const online = !!info?.online;
        const mode = valid ? installed.mode : setting.value?.mode;
        const supported = !!baseline(mode,info?.baseline);
        const result = {
            state:"disabled", matched:ids.length, stale:0, online, blocked, guardError,standby,
            canEnable:false, canDisable:ours || !!installed, canReload:false,
            seen:{claude:false,gemini:false}, baselineChanged:false,
            prior:mode === "direct" ? "direct" : "system"
        };
        if (!valid) {
            if (installed && available(setting)) {
                result.state = "expired";
                result.canEnable = online && supported;
            } else if (ours || installed) result.state = "replaced";
            else if (!available(setting)) result.state = "conflict";
            else if (info && !supported) result.state = "unsupported";
            else result.canEnable = online && supported;
            return {result, ids};
        }
        result.state = online ? "active" : "offline";
        if (info && mode === "system") {
            result.baselineChanged = !supported || installed.hash !== await digest(makePac(mode,info.baseline));
        }
        if (!online) {
            // Keep the PAC installed. Never change other sites to DIRECT on a status failure.
            await session.remove([VISIT,CONFIRM]);
            return {result, ids};
        }
        result.seen = info.seen;
        const epoch = await digest(info.epoch);
        const visit = await load(session,VISIT);
        const stale = visit?.epoch === epoch && Array.isArray(visit.pending)
            ? ids.filter(id => visit.pending.includes(id)) : ids;
        if (visit?.epoch !== epoch || stale.length !== visit?.pending?.length) {
            await save(session,VISIT,{epoch,pending:stale});
        }
        result.stale = stale.length;
        result.canReload = ids.length > 0 && !result.baselineChanged && !guardError;
        return {result, ids, epoch};
    }

    async function enable() {
        const setting = await current();
        if (!available(setting)) throw new Error("conflict");
        const mode = setting.value.mode;
        if (!await api.hasHosts()) throw new Error("guard");
        const info = await probe();
        if (!info?.online) throw new Error("offline");
        const data = makePac(mode, info.baseline);
        const hash = await digest(data);
        const prior = {mode,...baseline(mode,info.baseline)};
        const latest = await current();
        if (!available(latest) || latest.value.mode !== mode) throw new Error("conflict");
        await session.remove([VISIT,CONFIRM]);
        const previous = await load(local,INSTALL);
        try {
            await setGuard(true);
            const check = await current();
            if (!available(check) || check.value.mode !== mode) throw new Error("conflict");
            await writeRoute(BACKUP,data+STANDBY);
            await writeRoute(SCOPE,data);
            const lock = await api.guard?.({action:"ensure",mode,prior});
            lockDominant = !!lock?.active;
            await save(local, INSTALL, {mode,hash,prior,armed:true,standby:!!lock?.ok});
            backupChecked = true;
        } catch (err) {
            await clearRoutes();
            if (!previous) await api.guard?.({action:"clear"});
            if (!previous) await setGuard(false);
            throw err;
        }
        return (await inspect()).result;
    }

    async function disable() {
        const previous = await load(local,INSTALL);
        const before = await current();
        if (previous || before.levelOfControl === OURS) await clearRoutes();
        if (previous?.standby || inlineScript(before.value).endsWith(LOCK)) {
            const lock = await api.guard?.({action:"clear"});
            if (lock && !lock.ok || !lock && inlineScript((await current()).value).endsWith(LOCK)) throw new Error("clear");
        }
        const restored = await current();
        if (restored.levelOfControl === OURS) throw new Error("clear");
        try { await setGuard(false); } catch { throw new Error("guard"); }
        await local.remove(INSTALL);
        backupChecked = false;
        await session.remove([VISIT,CONFIRM]);
        const {result} = await inspect();
        result.restored = !previous || (restored.value?.mode === previous.mode && available(restored));
        return result;
    }

    async function prepare() {
        const {result,ids,epoch} = await inspect();
        if (!result.canReload) throw new Error("unavailable");
        const token = crypto.randomUUID();
        await save(session,CONFIRM,{token,ids,epoch,until:Date.now()+30000});
        return {token, count:ids.length};
    }

    async function reload(token) {
        const plan = await load(session,CONFIRM);
        await session.remove(CONFIRM);
        if (!plan || plan.token !== token || Date.now() > plan.until) throw new Error("expired");
        const state = await inspect();
        if (!state.result.canReload || state.epoch !== plan.epoch) throw new Error("changed");
        const refreshed = [];
        for (const id of plan.ids) {
            if (!state.ids.includes(id)) continue;
            try {
                // An active navigation, a different AI profile or a new tab cannot inherit consent.
                const tab = await tabs.get(id);
                if (!eligible(tab) || tab.id !== id || tab.pendingUrl || tab.status === "loading") continue;
                await tabs.reload(id);
                refreshed.push(id);
            } catch { /* The tab may have closed between the two checks. */ }
        }
        const v = await load(session,VISIT);
        if (v?.epoch === plan.epoch) await save(session,VISIT,{epoch:v.epoch,pending:v.pending.filter(id => !refreshed.includes(id))});
        return {count:refreshed.length, skipped:plan.ids.length-refreshed.length};
    }

    async function handle(request) {
        switch (request?.action) {
            case "watch": return watch();
            case "status": return (await inspect()).result;
            case "enable": return enable();
            case "disable": return disable();
            case "prepare": return prepare();
            case "cancel": await session.remove(CONFIRM); return {};
            case "reload": return reload(request.token);
            default: throw new Error("unsupported");
        }
    }
    // Serialize recovery and user actions so disable cannot race a pending repair.
    let tail = Promise.resolve();
    return request => {
        const answer = tail.then(() => handle(request));
        tail = answer.catch(() => {});
        return answer;
    };
}
