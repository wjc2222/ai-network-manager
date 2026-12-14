import {createBridge} from "./bridge.mjs";
import {gateway, MATCHES} from "./routing.mjs";

function setting(method,details) {
    return new Promise((resolve,reject) => {
        chrome.proxy.settings[method](details, value => {
            if (chrome.runtime.lastError) reject(new Error("proxy"));
            else resolve(value);
        });
    });
}
const api = {
    local:chrome.storage.local, session:chrome.storage.session,
    tabs:chrome.tabs, probe:gateway, dnr:chrome.declarativeNetRequest,
    hasHosts:() => chrome.permissions.contains({origins:MATCHES}),
    guard:async message => {
        try {
            return await chrome.runtime.sendMessage("fnlkdfjmcjlkmeeclanpdoggjacneccg",message);
        } catch { return null; }
    },
    settings:{
        get:value => setting("get",value),
        set:value => setting("set",value),
        clear:value => setting("clear",value)
    }
};
const run = createBridge(api);
let badgeVersion = 0;
async function updateBadge() {
    // Only repair a previously authorized route. Never contact a website or
    // enumerate user tabs from the background.
    const v = ++badgeVersion;
    let lost = true;
    try {
        const data = await run({action:"watch"});
        lost = data.lost || data.guardError || !data.setting || (data.valid && !data.standby);
    } catch {}
    if (v !== badgeVersion) return;
    await Promise.all([
        chrome.action.setBadgeBackgroundColor({color:"#A13E36"}),
        chrome.action.setBadgeText({text:lost ? "!" : ""}),
        chrome.action.setTitle({title:lost ? "AI 网络管理 · 规则未生效，请重新核对" : "AI 网络管理"})
    ]);
}
function notifyBadge() { updateBadge().catch(() => {}); }
chrome.runtime.onStartup.addListener(notifyBadge);
chrome.runtime.onInstalled.addListener(notifyBadge);
chrome.proxy.settings.onChange.addListener(notifyBadge);
chrome.permissions.onAdded.addListener(notifyBadge);
chrome.permissions.onRemoved.addListener(notifyBadge);
notifyBadge();
const allowed = new Set(["disable","enable","status","prepare","reload","cancel"]);
chrome.runtime.onMessage.addListener((request, sender, respond) => {
    if (sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL("popup.html") ||
        !allowed.has(request?.action)) return false;
    run(request).then(value => respond({ok:true,value})).catch(err => {
        const known = ["changed","expired","conflict","offline","unsupported","clear","verify","unavailable","guard"];
        respond({ok:false,error:known.includes(err.message) ? err.message : "browser"});
    }).finally(notifyBadge);
    return true;
});
