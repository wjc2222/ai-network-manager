const $ = id => document.getElementById(id);
let state, plan, busy = false;
const errors = {
    changed:"线路或标签已变化，请重新核对后再确认。",
    expired:"确认已过期，请重新选择。",
    conflict:"浏览器代理设置已变化，未覆盖其他规则。",
    offline:"请在桌面管理器验证线路并授权扩展连接。",
    unsupported:"不支持当前系统代理或绕过配置，未启用。",
    clear:"浏览器尚未确认清除规则，请重试。",
    guard:"无法核实目标站点拦截规则，请检查站点权限后重试。",
    verify:"未能核实新规则，已请求撤销。",
    unavailable:"没有可安全重新加载的相关标签。",
    browser:"无法核实浏览器设置，请检查扩展权限并刷新。"
};
async function call(action, extra={}) {
    const answer = await chrome.runtime.sendMessage({action,...extra});
    if (!answer?.ok) throw new Error(answer?.error || "browser");
    return answer.value;
}
function note(text="") {
    $("feedback").textContent = text;
    $("feedback").hidden = !text;
}
function controls() {
    const expired = state?.state === "expired";
    $("toggle").disabled = busy || !(expired ? state.canEnable : state?.canEnable || state?.canDisable);
    $("reload").disabled = busy || !(expired ? state.canDisable : state?.canReload);
    $("refresh").disabled = busy || !!plan;
    $("accept").disabled = $("cancel").disabled = busy;
    $("buttons").hidden = !!plan;
    $("confirm").hidden = !plan;
}
function show(s) {
    state = s;
    let title, detail, tone = "quiet";
    const fallback = s.prior === "direct" ? "原直连设置" : "启用时的系统代理和绕过设置";
    switch (s.state) {
        case "active":
            [title,tone] = s.stale ? ["规则生效 · 已有页面需重连","warn"] : ["规则生效","live"];
            detail = s.stale ? "有 " + s.stale + " 个既有标签可能仍使用旧连接。保存内容后再重新加载。"
                : "新建的目标连接交给本机网关。其他网站使用" + fallback + "。";
            break;
        case "offline":
            [title,tone] = ["规则生效 · 网关未连接","bad"];
            detail = "Claude 和 Gemini 只用本机网关。请检查管理器授权和家宽线路。";
            break;
        case "conflict":
            [title,tone] = ["未启用 · 代理受管","warn"];
            detail = "检测到浏览器策略、其他代理扩展或自定义代理配置，已保留原设置。";
            break;
        case "replaced":
            [title,tone] = ["规则已被替换或无法核实","bad"];
            detail = s.blocked ? "已拦截目标网页请求，但浏览器仍可能预连接。请勿访问目标站点。清除规则会解除拦截。"
                : "无法确认当前线路。请清除本扩展的残留规则后再检查浏览器设置。";
            break;
        case "expired":
            [title,tone] = ["规则未生效 · 需重新启用","bad"];
            detail = s.blocked ? "已拦截目标网页请求，但浏览器仍可能预连接。请先保存输入并重新启用，再访问目标站点。"
                : "浏览器未保留上次规则。请先核对桌面授权和系统代理设置。";
            break;
        case "unsupported":
            [title,tone] = ["未启用 · 设置不兼容","warn"];
            detail = "无法可靠保留当前系统代理和绕过规则。浏览器设置未更改。";
            break;
        default:
            title = s.online ? "未启用" : "未启用 · 网关未连接";
            detail = s.online ? "线路已获授权。请先保存输入再启用，新建的目标连接将使用该线路。"
                : "请在 AI 网络管理中验证线路并授权浏览器连接。";
    }
    const routed = ["active","offline"].includes(s.state);
    const ready = routed && s.standby && !s.guardError;
    $("standby").textContent = ready ? "已就绪" : routed && !s.guardError ? "仅主扩展" : "未验证";
    $("standby").dataset.seen = ready ? "yes" : "no";
    if (routed && !s.standby) {
        tone = "warn";
        title = "缺少独立断线保护";
        detail = "请先关闭目标页面，加载「断线保护扩展」后重新启用规则。";
    }
    if (s.baselineChanged) {
        tone = "warn";
        detail = "系统代理设置已变化。其他网站仍使用旧配置，请停用后重新启用以同步。";
    }
    if (s.guardError) {
        tone = "bad";
        title = "目标站点拦截状态未验证";
        detail = "请检查扩展的站点访问权限并刷新。核实前请勿访问目标站点。";
    }
    $("status").dataset.tone = tone;
    $("headline").textContent = title;
    $("detail").textContent = detail;
    for (const id of ["claude","gemini"]) {
        const observed = s.state === "active" && s.seen[id];
        $(id).textContent = observed ? "网关已观察到连接" : s.state === "active" ? "尚未观察到连接" : "未验证";
        $(id).dataset.seen = observed ? "yes" : "no";
    }
    $("matched").textContent = s.matched + " 个";
    $("hint").textContent = s.state === "active"
        ? "网关记录仅证明有连接经过，不能证明所有旧标签已切换。"
        : "停用会撤销本扩展的代理设置。已打开的页面不会自动刷新。";
    $("reload").textContent = s.state === "expired" ? "清除本扩展规则" : "重新加载相关标签";
    $("toggle").textContent = s.state === "expired" ? "重新启用代理规则" : s.canDisable
        ? (s.state === "replaced" ? "清除本扩展规则" : "停用并恢复原设置") : "启用代理规则";
}
async function run(action="status", silent=false) {
    if (busy || (plan && !["reload","cancel"].includes(action))) return;
    busy = true;
    controls();
    if (!silent) note();
    try {
        if (action === "prepare") {
            plan = await call("prepare");
            $("question").textContent = "确认重新加载 " + plan.count + " 个相关标签？";
        } else if (action === "cancel" || action === "reload") {
            const token = plan.token;
            plan = null;
            const reply = await call(action,{token});
            if (action === "reload") note("已请求重新加载 " + reply.count + " 个，跳过 " + reply.skipped + " 个。");
            show(await call("status"));
        } else {
            const reply = await call(action);
            show(reply);
            if (action === "disable") note(reply.restored ? "已撤销本扩展规则，原设置已恢复。"
                : "已撤销本扩展规则。当前设置由其他配置控制。");
        }
    } catch (error) {
        plan = null;
        note(errors[error.message] || errors.browser);
        if (action !== "status") {
            try { show(await call("status")); } catch { state = null; }
        } else state = null;
        if (!state) {
            $("status").dataset.tone = "bad";
            $("headline").textContent = "状态未验证";
            $("detail").textContent = "无法读取当前规则，请刷新后再试。";
            for (const id of ["claude","gemini","matched","standby"]) $(id).textContent = "—";
        }
    } finally {
        busy = false;
        controls();
        if (plan) $("cancel").focus();
    }
}
$("refresh").onclick = () => run();
$("toggle").onclick = () => run(state?.canDisable && state.state !== "expired" ? "disable" : "enable");
$("reload").onclick = () => run(state?.state === "expired" ? "disable" : "prepare");
$("cancel").onclick = () => run("cancel");
$("accept").onclick = () => run("reload");
run();
setInterval(() => { if (!document.hidden && !plan) run("status", true); }, 5000);
