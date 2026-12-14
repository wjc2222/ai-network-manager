"use strict";
// Runs the extension's actual route builder and controller in Node, with no browser,
// no real proxy settings, no network access and no external test dependencies.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const root = path.join(__dirname,"../browser_extension");
const manifest = JSON.parse(fs.readFileSync(path.join(root,"manifest.json"),"utf8"));
const PROXY = "PROXY 127.0.0.1:18765";
const OLD = "PROXY 127.0.0.1:7897";
const FREE = "controllable_by_this_extension";
const OWN = "controlled_by_this_extension";
const system = {mode:"system",proxy:OLD,bypass:["localhost","127.*","192.168.*","10.*",
    ...Array.from({length:16},(_,i) => "172."+(16+i)+".*"),"*.local","<local>","*.office.test"]};
let routes, createBridge;
test.before(async () => {
    routes = await import("../browser_extension/routing.mjs");
    ({createBridge} = await import("../browser_extension/bridge.mjs"));
});
function memory() {
    const values = {};
    return {
        values,
        async get(k) {return structuredClone({[k]:values[k]});},
        async set(v) {Object.assign(values,structuredClone(v));},
        async remove(k) {for (const n of [].concat(k)) delete values[n];}
    };
}
function fixture(mode="system") {
    const f = {original:{levelOfControl:FREE,value:{mode}}, layers:{}, foreign:null, events:[],
        get current() {return this.foreign || this.layers.regular_only || this.layers.regular || null;},
        set current(value) {
            if (!value) {this.layers={};this.foreign=null;}
            else if (value.levelOfControl===OWN) this.layers.regular_only=value;
            else this.foreign=value;
        },
        sets:[], clears:[], reloads:[],
        inspected:[], online:{version:1,online:true,epoch:"line-a",baseline:structuredClone(system),
            seen:{claude:false,gemini:false}},
        rows:[{id:1,url:"https://claude.ai/chat/private-one"},{id:2,url:"https://gemini.google.com/app?t=private-two"},
            {id:3,url:"https://accounts.google.com/login"},{id:4,url:"https://ordinary.example/"},
            {id:5,url:"https://claude.ai/other",incognito:true}]};
    f.api = {
        local:memory(),session:memory(),probe:async () => structuredClone(f.online),
        hasHosts:async()=>true,
        dnr:{
            rules:[],session:[],changes:0,
            async getDynamicRules() {return structuredClone(this.rules);},
            async getSessionRules() {return structuredClone(this.session);},
            async updateDynamicRules({addRules,removeRuleIds}) {
                f.events.push(addRules.length?"block":"unblock");
                this.changes++;
                this.rules=this.rules.filter(x=>!removeRuleIds.includes(x.id)).concat(structuredClone(addRules));
            },
            async updateSessionRules({addRules,removeRuleIds}) {
                f.events.push(addRules.length?"allow":"revoke");
                this.session=this.session.filter(x=>!removeRuleIds.includes(x.id)).concat(structuredClone(addRules));
            }
        },
        settings:{
            async get(opts) {assert.deepEqual(opts,{incognito:false});return structuredClone(f.current || f.original);},
            async set(opts) {
                f.sets.push(structuredClone(opts));
                f.events.push("set:"+opts.scope);
                f.layers[opts.scope]={levelOfControl:OWN,value:structuredClone(opts.value)};
            },
            async clear(opts) {
                f.clears.push(opts);f.events.push("clear:"+opts.scope);
                delete f.layers[opts.scope];
            }
        },
        tabs:{
            async query(q) {
                assert.deepEqual(q,{url:routes.MATCHES});
                assert(!q.url.includes("<all_urls>"));
                return structuredClone(f.rows.filter(t => routes.targeted(new URL(t.url).hostname)));
            },
            async get(id) {f.inspected.push(id);return structuredClone(f.rows.find(t=>t.id===id));},
            async reload(id) {f.reloads.push(id);}
        }
    };
    f.restart=() => {f.api.session=memory(); f.api.dnr.session=[]; f.run=createBridge(f.api);};
    f.restart();
    f.call=(action, token)=>f.run({action,token});
    return f;
}
function resolvePac(data) {
    const env=vm.createContext({
        shExpMatch: (value, pattern) => new RegExp("^"+pattern.replaceAll(".","\\.").replaceAll("*",".*")+"$","i").test(value)
    });
    vm.runInContext(data,env,{timeout:300});
    return h=>env.FindProxyForURL("https://"+h+"/", h);
}

test("stable identity, MV3 and no unrestricted browsing permissions",()=>{
    const hash=crypto.createHash("sha256").update(Buffer.from(manifest.key,"base64")).digest("hex");
    const id=Array.from(hash.slice(0,32), c=>"abcdefghijklmnop"[parseInt(c,16)]).join("");
    assert.equal(id,"eojokpjgmhccjlhkpehnmignncoaidle");
    assert.equal(manifest.manifest_version,3);
    assert.equal(manifest.incognito,"not_allowed");
    assert.deepEqual(manifest.permissions,["proxy","storage","declarativeNetRequestWithHostAccess"]);
    assert.deepEqual(new Set(manifest.host_permissions),new Set(["http://127.0.0.1/*",...routes.MATCHES]));
    assert(!manifest.content_scripts && !manifest.externally_connectable);
    for (const file of [manifest.action.default_popup,manifest.background.service_worker,...Object.values(manifest.icons)]) {
        assert(fs.statSync(path.join(root,file)).size>0);
    }
    for (const [n,file] of Object.entries(manifest.icons)) {
        const png=fs.readFileSync(path.join(root,file));
        assert.equal(png.readUInt32BE(16),+n);assert.equal(png.readUInt32BE(20),+n);
    }
});
test("PAC applies to exact services only, no shared login or suffix spoofing",()=>{
    const decide=resolvePac(routes.makePac("system",system));
    for (const host of ["claude.ai","x.claude.ai","a.b.claude.com","claude.com",
        "claudeusercontent.com","uploads.claudeusercontent.com","claudeassets.com",
        "static.claudeassets.com","api.anthropic.com","console.anthropic.com",
        "gEmInI.GOOGLE.com.","api.gemini.google.com","gemini.google","generativelanguage.googleapis.com"]) {
        assert.equal(decide(host),PROXY,host);assert(routes.targeted(host));
    }
    for (const host of ["x.api.anthropic.com","anthropic.com","accounts.google.com","aistudio.google.com",
        "google.com","googleapis.com","x.generativelanguage.googleapis.com","apis.google.com",
        "gemini.google.com.example","notclaude.ai","foo.gemini.google","cdn.example","www.baidu.com"]) {
        assert.equal(decide(host),OLD,host);assert(!routes.targeted(host));
    }
    const broad=resolvePac(routes.makePac("system",{...system,bypass:["*"]}));
    assert.equal(broad("claude.ai"),PROXY);
    assert.equal(broad("other.test"),"DIRECT");
});
test("Windows local bypass, loopback and system/direct baselines remain distinct",()=>{
    const decide=resolvePac(routes.makePac("system",system));
    for (const h of ["127.0.0.1","localhost","printer","192.168.2.5","10.1.2.3","[::1]","files.local",
        "vpn.office.test","172.16.82.2","172.31.0.7"]) assert.equal(decide(h),"DIRECT",h);
    for (const h of ["172.15.20.2","172.32.0.20","www.example.org","192.167.0.20"]) assert.equal(decide(h),OLD,h);
    for (const pac of [routes.makePac("direct",system),routes.makePac("system",{mode:"system",proxy:"DIRECT",bypass:[]})]) {
        const choose=resolvePac(pac);
        assert.equal(choose("gemini.google"),PROXY);assert.equal(choose("accounts.google.com"),"DIRECT");
    }
});
test("reject unsafe baseline syntax, unsupported proxies and self-loops",()=>{
    for (const value of [{mode:"unsupported"},null,{...system,proxy:"PROXY public.example:3128"},
        {...system,proxy:"PROXY 127.0.0.1:0"},{...system,proxy:"PROXY 127.0.0.1:65536"},
        {...system,proxy:PROXY},{...system,proxy:OLD+"; DIRECT"},
        {...system,bypass:["*');return 'DIRECT';//"]},{...system,bypass:["http://user:pw@host"]},
        {...system,bypass:Array(129).fill("*.local")}]) assert.throws(()=>routes.makePac("system",value));
});
test("gateway only reads fixed endpoint with explicit header, omits cookies, fails closed",async()=>{
    const f=fixture();
    const response=await routes.gateway(async (url,opts)=>{
        assert.equal(url,"http://127.0.0.1:18765/status");
        assert.equal(opts.method,"GET");assert.deepEqual(opts.headers,{"X-AI-Manager":"1"});
        assert.equal(opts.credentials,"omit");assert.equal(opts.redirect,"error");assert.equal(opts.cache,"no-store");
        return {ok:true,text:async()=>JSON.stringify(f.online)};
    });
    assert.equal(response.epoch,"line-a");
    for(const data of [{...f.online,version:2},{...f.online,online:"true"},{...f.online,seen:{}},{...f.online,epoch:""}]) {
        assert.equal(await routes.gateway(async()=>({ok:true,text:async()=>JSON.stringify(data)})),null);
    }
    assert.equal(await routes.gateway(async()=>{throw Error("network");}),null);
});
test("arm persistent blocks before either mandatory PAC and allow only after both verify",async()=>{
    const f=fixture();
    assert.equal((await f.call("status")).state,"disabled");assert.equal(f.sets.length,0);
    const s=await f.call("enable");
    assert.equal(s.state,"active");assert.equal(s.matched,2);assert.equal(s.stale,2);
    assert.deepEqual(f.events,["block","set:regular","set:regular_only","allow"]);
    assert.equal(f.sets.length,2);
    for (const {value} of f.sets) {
        assert.equal(value.mode,"pac_script");assert.equal(value.pacScript.mandatory,true);
        const decide=resolvePac(value.pacScript.data);
        assert.equal(decide("claude.ai"),PROXY);assert.equal(decide("gemini.google.com"),PROXY);
        assert.equal(decide("other.test"),OLD);
    }
    assert.deepEqual(f.api.dnr.rules,routes.blockRules());
    assert.deepEqual(f.api.dnr.session,routes.blockRules().map(r=>({...r,id:r.id+100,priority:2,action:{type:"allow"}})));
    assert.deepEqual(f.reloads,[]);
    assert(!/private-one|private-two|https?:|line-a/.test(JSON.stringify([f.api.local.values,f.api.session.values])));
    const restore=await f.call("disable");assert(restore.restored);assert.equal(restore.state,"disabled");
    assert.deepEqual(f.clears,[{scope:"regular"},{scope:"regular_only"}]);
    assert.deepEqual(f.layers,{});assert.deepEqual(f.api.dnr.rules,[]);assert.deepEqual(f.api.dnr.session,[]);
    assert.deepEqual(f.api.local.values,{});assert.deepEqual(f.api.session.values,{});
});
test("direct browser never inherits the Windows proxy, even on restore",async()=>{
    const f=fixture("direct");f.online.baseline={mode:"unsupported"};
    assert.equal((await f.call("enable")).state,"active");
    assert.equal(resolvePac(f.current.value.pacScript.data)("other.test"),"DIRECT");
    assert((await f.call("disable")).restored);
    assert.equal((await f.api.settings.get({incognito:false})).value.mode,"direct");
});
test("never overwrite a third-party extension, policy, PAC, proxy or auto discovery",async()=>{
    for (const mode of ["pac_script","auto_detect","fixed_servers","unrecognized","system","direct"]) {
        const f=fixture(mode);
        if (mode==="system") f.original.levelOfControl="controlled_by_other_extensions";
        if (mode==="direct") f.original.levelOfControl="not_controllable";
        assert.equal((await f.call("status")).state,"conflict");
        await assert.rejects(f.call("enable"));assert.equal(f.sets.length,0);assert.equal(f.clears.length,0);
    }
    for (const info of [null,{...fixture().online,online:false},{...fixture().online,baseline:{mode:"unsupported"}}]) {
        const f=fixture();f.online=info;await assert.rejects(f.call("enable"));assert.equal(f.sets.length,0);
    }
});
test("replacement is visible and is never reverted by polling or clear",async()=>{
    const f=fixture();await f.call("enable");
    f.current={levelOfControl:"controlled_by_other_extensions",value:{mode:"pac_script",pacScript:{url:"https://other.net"}}};
    assert.equal((await f.call("status")).state,"replaced");await assert.rejects(f.call("enable"));
    assert.equal(f.sets.length,2);
    assert.equal((await f.call("disable")).restored,false);
    assert.equal(f.current.value.pacScript.url,"https://other.net");
});
test("single loss exposes the standby before the worker runs and expires all pending reloads",async()=>{
    const f=fixture();await f.call("enable");
    const plan=await f.call("prepare");
    const top=f.current.value.pacScript.data;
    delete f.layers.regular_only;
    assert.notEqual(f.current.value.pacScript.data,top);
    const choose=resolvePac(f.current.value.pacScript.data);
    assert.equal(choose("claude.ai"),PROXY);assert.equal(choose("gemini.google.com"),PROXY);
    assert.equal(choose("ordinary.example"),OLD);
    assert((await f.call("watch")).valid);
    assert.equal(f.current.value.pacScript.data,top);
    assert.equal(f.sets.at(-1).scope,"regular_only");
    await assert.rejects(f.call("reload",plan.token),/expired/);
    assert.deepEqual(f.reloads,[]);
});
test("offline restart recovers both lost layers from verified settings without visiting tabs or gateway",async()=>{
    for (const mode of ["system","direct"]) {
        const f=fixture(mode);await f.call("enable");
        const saved=structuredClone(f.sets);
        f.current=null;f.online=null;
        f.api.probe=f.api.tabs.query=async()=>assert.fail("passive access");
        f.restart();
        assert.deepEqual(f.api.dnr.session,[]);assert.deepEqual(f.api.dnr.rules,routes.blockRules());
        assert((await f.call("watch")).valid);
        assert.deepEqual(f.sets.slice(2),saved);assert.equal(f.clears.length,0);
        assert.equal(f.api.dnr.session.length,routes.blockRules().length);
        assert.equal(f.api.dnr.changes,1);
    }
});
test("missing or altered saved system baseline never installs an unverified fallthrough",async()=>{
    for(const change of [r=>delete r.prior,r=>r.prior.proxy="PROXY 127.0.0.1:8080",
        r=>r.prior.bypass=["bad();"],r=>r.hash="a".repeat(64)]) {
        const f=fixture();await f.call("enable");f.current=null;
        change(f.api.local.values.aiRulesV1);
        assert((await f.call("watch")).blocked);
        assert.equal(f.sets.length,2);assert.deepEqual(f.api.dnr.session,[]);
        assert.deepEqual(f.api.dnr.rules,routes.blockRules());
    }
});
test("a changed original mode requires manual enable and cannot inherit prior PAC",async()=>{
    const f=fixture();await f.call("enable");f.current=null;f.original.value.mode="direct";
    const s=await f.call("status");
    assert(s.blocked && s.canEnable && s.canDisable);assert.equal(s.state,"expired");
    assert.equal(f.sets.length,2);
    assert.deepEqual(f.api.dnr.rules,routes.blockRules());
    assert.equal((await f.call("enable")).state,"active");
    assert.equal(resolvePac(f.current.value.pacScript.data)("ordinary.example"),"DIRECT");
    await f.call("disable");assert.equal((await f.call("watch")).lost,false);
});
test("DNR block only covers the allowed URL authorities, including main frame",()=>{
    const rules=routes.blockRules();
    assert.equal(rules.length,2*(routes.EXACT.length+routes.SUFFIXES.length));
    assert.deepEqual(rules[1].condition.resourceTypes,["main_frame"]);
    assert(!rules[0].condition.resourceTypes);
    for(const parity of [0,1]) {
        const subset=rules.filter(r=>r.id%2===parity);
        assert(subset.every(r=>r.action.type==="block" && !!r.condition.resourceTypes===!!parity));
        const match={test:url=>subset.some(r=>new RegExp(r.condition.regexFilter,"i").test(url))};
        for(const h of [...routes.EXACT,...routes.SUFFIXES,...routes.SUFFIXES.map(s=>"www.test."+s)]) {
            for(const s of ["https://","http://","wss://","ws://"]) assert(match.test(s+h+".:443/a"));
        }
        for(const host of ["foo.api.anthropic.com","foo.gemini.google","x.generativelanguage.googleapis.com",
                "google.com","accounts.google.com","aistudio.google.com","notclaude.ai","claude.ai.example.net",
                "claude.ai@example.net","foo.test/claude.ai","foo.test/?x=@claude.ai","foo.test/#@claude.ai"]) {
            assert(!match.test("https://"+host+"/"),host);
        }
    }
});
test("no prior success means no guard; passive checks never fetch, read tabs or seize proxy",async()=>{
    const f=fixture();
    f.api.probe=f.api.tabs.query=async()=>assert.fail("passive access");
    f.restart();
    assert(!(await f.call("watch")).blocked);
    f.api.local.values.aiRulesV1={mode:"system",hash:"a".repeat(64)};
    assert(!(await f.call("watch")).blocked);
    assert.equal(f.api.dnr.changes,0);
    const g=fixture();
    g.api.hasHosts=async()=>false;
    await assert.rejects(g.call("enable"));
    assert.equal(g.sets.length,0);
    assert(!(await g.call("watch")).blocked);
    assert.equal(g.api.dnr.changes,0);
});
test("replacement and failed retries keep guard until explicit stop, without clearing foreign rules",async()=>{
    const f=fixture();await f.call("enable");
    f.api.dnr.rules=[{id:99}];
    f.api.dnr.session.push({id:98});
    f.current={levelOfControl:"controlled_by_other_extensions",value:{mode:"direct"}};
    assert((await f.call("watch")).blocked);
    assert((await f.call("status")).blocked);
    await assert.rejects(f.call("enable"));
    assert((await f.call("watch")).blocked);
    assert.equal(f.sets.length,2);assert.deepEqual(f.api.dnr.session,[{id:98}]);
    await f.call("disable");
    assert.equal(f.current.levelOfControl,"controlled_by_other_extensions");
    assert.deepEqual(f.api.dnr.rules,[{id:99}]);
    assert(!(await f.call("watch")).blocked);
    f.current=null;await f.call("enable");f.current=null;
    f.api.settings.set=async()=>{throw Error("lost");};
    assert((await f.call("watch")).blocked);
    await assert.rejects(f.call("enable"));
    assert((await f.call("watch")).blocked);
    await f.call("disable");
    assert.deepEqual(f.api.dnr.rules,[{id:99}]);
});
test("permission and rule update errors never claim a verified block or successful stop",async()=>{
    const f=fixture();await f.call("enable");
    f.current={levelOfControl:"not_controllable",value:{mode:"direct"}};
    const d=f.api.dnr;const update=d.updateDynamicRules;
    d.rules=[];
    d.updateDynamicRules=async()=>{throw Error("DNR");};
    const s=await f.call("status");assert(s.guardError);assert(!s.blocked);
    d.updateDynamicRules=update;
    assert((await f.call("status")).blocked);
    f.api.hasHosts=async()=>false;
    assert((await f.call("status")).guardError);
    d.updateDynamicRules=async()=>{throw Error("DNR");};
    await assert.rejects(f.call("disable"));
    assert(f.api.local.values.aiRulesV1.armed);
    d.updateDynamicRules=update;
    await f.call("disable");assert.deepEqual(d.rules,[]);
});
test("a rejected session allow keeps all persistent denials and disables reload",async()=>{
    const f=fixture();await f.call("enable");f.restart();
    f.api.dnr.updateSessionRules=async()=>{throw Error("DNR");};
    const s=await f.call("status");
    assert(s.guardError);assert(!s.canReload);
    assert.deepEqual(f.api.dnr.session,[]);assert.deepEqual(f.api.dnr.rules,routes.blockRules());
    await assert.rejects(f.call("prepare"),/unavailable/);
});
test("failed top repair does not clear the working mandatory backup or authorize traffic",async()=>{
    const f=fixture();await f.call("enable");f.current=null;
    const originalSet=f.api.settings.set;
    f.api.settings.set=async opts=>{
        if(opts.scope==="regular_only") throw Error("write failed");
        await originalSet(opts);
    };
    const s=await f.call("watch");
    assert(s.blocked);assert.deepEqual(f.api.dnr.session,[]);
    assert.deepEqual(f.api.dnr.rules,routes.blockRules());assert.equal(f.clears.length,0);
    assert.equal(resolvePac(f.current.value.pacScript.data)("gemini.google.com"),PROXY);
    f.api.settings.set=originalSet;
    assert((await f.call("watch")).valid);
    assert.equal(f.api.dnr.session.length,routes.blockRules().length);
});
test("concurrent recovery and explicit disable leave no later repair queued",async()=>{
    const f=fixture();await f.call("enable");f.current=null;
    const [,stop,check]=await Promise.all([f.call("watch"),f.call("disable"),f.call("watch")]);
    assert(stop.restored);assert(!check.valid && !check.lost);
    assert.deepEqual(f.layers,{});assert.deepEqual(f.api.local.values,{});
    assert.deepEqual(f.api.dnr.rules,[]);assert.deepEqual(f.api.dnr.session,[]);
});
test("restart preserves the original PAC and marks old tabs, unavailability never clears proxy",async()=>{
    const f=fixture();await f.call("enable");
    const keep=f.current.value.pacScript.data;
    const plan=await f.call("prepare");await f.call("reload",plan.token);
    assert.equal((await f.call("status")).stale,0);
    delete f.layers.regular;f.restart();
    assert.deepEqual(f.api.dnr.session,[]);assert.deepEqual(f.api.dnr.rules,routes.blockRules());
    assert.equal((await f.call("status")).stale,2);
    assert.equal(f.sets.at(-1).scope,"regular");assert.equal(f.current.value.pacScript.data,keep);
    f.current.value.pacScript={mandatory:true,url:"data:application/x-ns-proxy-autoconfig;base64,"+Buffer.from(keep).toString("base64")};
    assert.equal((await f.call("status")).state,"active");
    f.online=null;
    assert.equal((await f.call("status")).state,"offline");
    assert.equal(f.sets.length,3);assert.equal(f.clears.length,0);
    assert.equal(resolvePac(keep)("claude.ai"),PROXY);
});
test("only explicitly confirmed target tabs reload, skipped if closed, navigating or new",async()=>{
    const f=fixture();await f.call("enable");
    const first=await f.call("prepare");assert.equal(first.count,2);assert.deepEqual(f.reloads,[]);
    await f.call("cancel");await assert.rejects(f.call("reload",first.token));
    const second=await f.call("prepare");f.rows[0].url="https://other.example/";
    f.rows.push({id:88,url:"https://gemini.google.com/app"});
    assert.deepEqual(await f.call("reload",second.token),{count:1,skipped:1});
    assert.deepEqual(f.reloads,[2]);assert.deepEqual(f.inspected,[2]);
    await assert.rejects(f.call("reload",second.token));
    const third=await f.call("prepare");f.rows[1].status="loading";f.rows.at(-1).pendingUrl="https://accounts.google.com/";
    assert.equal((await f.call("reload",third.token)).count,0);
});
test("different epoch, baseline drift, and stale confirmation never silently reapply",async()=>{
    const f=fixture();await f.call("enable");
    const plan=await f.call("prepare");f.online.epoch="line-b";
    await assert.rejects(f.call("reload",plan.token));assert.deepEqual(f.reloads,[]);
    f.online.seen.claude=true;
    const s=await f.call("status");assert.equal(s.stale,2);assert.deepEqual(s.seen,{claude:true,gemini:false});
    f.online.baseline.proxy="PROXY 127.0.0.1:8899";
    const changed=await f.call("status");assert(changed.baselineChanged);assert(!changed.canReload);
    assert.equal(f.sets.length,2);assert.equal(f.clears.length,0);
});
test("failed apply rolls back own setting, failed clear keeps recoverable marker",async()=>{
    const f=fixture();
    f.api.settings.set=async opts=>{f.current={levelOfControl:OWN,value:{mode:"pac_script",pacScript:{mandatory:false,data:"bad"}}};};
    await assert.rejects(f.call("enable"));
    assert.equal(f.clears.length,2);assert.deepEqual(f.api.local.values,{});
    assert.deepEqual(f.api.dnr.rules,[]);assert.deepEqual(f.api.dnr.session,[]);
    const g=fixture();await g.call("enable");
    g.api.settings.clear=async()=>{};
    await assert.rejects(g.call("disable"));assert(Object.keys(g.api.local.values).length);
});

test("independent guard has a separate ID and exactly the same allowlist and PAC source",()=>{
    const guard = path.join(root,"../guard_extension");
    const cfg = JSON.parse(fs.readFileSync(path.join(guard,"manifest.json"),"utf8"));
    const key = crypto.createHash("sha256").update(Buffer.from(cfg.key,"base64")).digest("hex");
    const id = Array.from(key.slice(0,32),c=>"abcdefghijklmnop"[parseInt(c,16)]).join("");
    assert.equal(id,"fnlkdfjmcjlkmeeclanpdoggjacneccg");
    assert.deepEqual(cfg.externally_connectable,{ids:["eojokpjgmhccjlhkpehnmignncoaidle"]});
    assert.equal(cfg.incognito,"not_allowed");
    assert(!cfg.host_permissions && !cfg.content_scripts);
    assert.deepEqual(cfg.permissions,["proxy","storage"]);
    assert.deepEqual(fs.readFileSync(path.join(guard,"routing.mjs")),fs.readFileSync(path.join(root,"routing.mjs")));
    assert.equal(cfg.version,manifest.version);
    assert.equal(routes.targeted("assets-proxy.anthropic.com"),true);
    assert.equal(routes.targeted("other.assets-proxy.anthropic.com"),false);
});
test("an independently confirmed route survives loss of both preferences and never leaks to the prior proxy",async()=>{
    const f=fixture();
    let active=false, clear=false;
    const lock = routes.makePac("system",system)+"\n// AI Network Manager independent";
    f.api.guard=async req=>{
        if(req.action==="clear"){clear=true;f.foreign=null;return {ok:true};}
        assert.equal(req.action,"ensure");
        assert.equal(routes.makePac(req.mode,req.prior)+"\n// AI Network Manager independent",lock);
        return {ok:true,active};
    };
    assert((await f.call("enable")).standby);
    const pending=await f.call("prepare");
    f.layers={};active=true;
    f.foreign={levelOfControl:"controlled_by_other_extensions",value:{mode:"pac_script",pacScript:{mandatory:true,data:lock}}};
    const decision=resolvePac(f.current.value.pacScript.data);
    for(const host of [...routes.EXACT,...routes.SUFFIXES]) assert.equal(decision(host),PROXY);
    assert.equal(decision("accounts.google.com"),OLD);
    assert.equal(decision("files.local"),"DIRECT");
    f.online=null;
    const status=await f.call("status");
    assert.equal(status.state,"offline");assert(status.standby);
    assert(f.layers.regular && f.layers.regular_only);
    await assert.rejects(f.call("reload",pending.token));
    assert((await f.call("disable")).restored && clear);
    assert.deepEqual(f.api.local.values,{});
});
test("a lookalike PAC without the companion's confirmation stays blocked",async()=>{
    const f=fixture();
    f.api.guard=async()=>({ok:true,active:false});
    await f.call("enable");
    f.current={levelOfControl:"controlled_by_other_extensions",value:{mode:"pac_script",
        pacScript:{mandatory:true,data:routes.makePac("system",system)+"\n// AI Network Manager independent"}}};
    f.api.guard=async()=>null;
    const s=await f.call("status");
    assert(s.blocked && !s.canReload && !s.standby);
    assert.equal(s.state,"replaced");
    assert.deepEqual(f.api.dnr.session,[]);
    await assert.rejects(f.call("disable"),/clear/);
});
