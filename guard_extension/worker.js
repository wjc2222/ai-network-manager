import {baseline,makePac} from "./routing.mjs";

// Separate Chromium preference owner. No website permissions, browsing data,
// gateway access, arbitrary executable PAC input or user credentials.
const PRIMARY = "eojokpjgmhccjlhkpehnmignncoaidle";
const scope = "regular_only";
const prefs = chrome.proxy.settings;
const current = () => prefs.get({incognito:false});
const OURS = "controlled_by_this_extension";
const store = chrome.storage.local;
const key = "verifiedRoute";
const suffix = "\n// AI Network Manager independent";
const assign = data => prefs.set({scope,value:{mode:"pac_script",pacScript:{mandatory:true,data}}});
// Restore only a previous explicit grant over its original free mode.
// No dependence on the primary worker, the desktop app or the network.
async function restore() {
    const [saved,s] = await Promise.all([store.get(key),current()]);
    const record = saved[key];
    if (!record || s.levelOfControl !== "controllable_by_this_extension" ||
        record.mode !== s.value?.mode) return;
    const data = makePac(record.mode,record.prior) + suffix;
    if (data === record.expected) await assign(data);
}
async function handle(req) {
    if (req.action === "clear") {
        await store.remove(key);
        await prefs.clear({scope});
        return {ok:(await current()).levelOfControl !== OURS};
    }
    if (req.action !== "ensure") return {ok:false};
    const data = makePac(req.mode,req.prior);
    const lock = data + suffix;
    const matches = s => s.value?.mode === "pac_script" && s.value.pacScript?.mandatory === true &&
        [data, data+"\n// AI Network Manager standby", lock].includes(s.value.pacScript.data);
    const before = await current();
    if (!matches(before)) return {ok:false};
    // Chrome stores lower-priority extension preferences even when a more
    // recently installed extension currently owns the effective setting.
    await assign(lock);
    const after = await current();
    const active = after.levelOfControl === OURS;
    const ok = matches(after) && (!active || after.value.pacScript.data === lock);
    if (ok) {
        const prior = {mode:req.mode,...baseline(req.mode,req.prior)};
        const saved = (await store.get(key))[key];
        if (saved?.expected !== lock || saved?.mode !== req.mode)
            await store.set({[key]:{mode:req.mode,prior,expected:lock}});
    }
    return {ok,active};
}
let queue = restore().catch(()=>{});
// Register a startup listener so Chromium wakes this worker independently.
chrome.runtime.onStartup.addListener(()=>{});
chrome.runtime.onMessageExternal.addListener((req,sender,reply) => {
    if (sender.id !== PRIMARY || !req) return false;
    queue = queue.then(()=>handle(req)).then(reply,()=>reply({ok:false}));
    return true;
});
