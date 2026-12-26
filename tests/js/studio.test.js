// The Studio's own code (studio.html) with a small stand-in for the page: every element pane opens, its fields change
// the state, and Undo takes it back. node --test tests/js/studio.test.js (pytest runs it: test_v010_streamclean.py)
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const DIR = path.join(__dirname, "../../lth_overlays/data/stream");
const LOGIC = require(path.join(DIR, "logic.js"));
const HTML = fs.readFileSync(path.join(DIR, "studio.html"), "utf8");

const camel = (s) => s.replace(/-(\w)/g, (_, c) => c.toUpperCase());
class El {
  constructor(tag, attrs) {
    this.tag = tag; this.attrs = attrs; this.on = {}; this.kids = []; this.style = {}; this.dataset = {};
    for (const k of Object.keys(attrs)) if (k.startsWith("data-")) this.dataset[camel(k.slice(5))] = attrs[k];
    Object.assign(this, {id: attrs.id || "", value: attrs.value || "", checked: "checked" in attrs, clientWidth: 960});
    const cls = new Set((attrs.class || "").split(" ").filter(Boolean));
    this.classList = {toggle: (c, on) => { if (on) cls.add(c); else cls.delete(c); }, contains: (c) => cls.has(c)};
  }
  set innerHTML(h) { this.html = h; this.kids = parse(h); }
  get innerHTML() { return this.html || ""; }
  addEventListener(type, fn) { (this.on[type] = this.on[type] || []).push(fn); }
  fire(type, e) { for (const fn of this.on[type] || []) fn(e || {target: this, preventDefault() {}}); }
  matches(sel) { return sel.split(",").some((s) => { const m = /^(\w*)(?:\[([\w-]+)\])?$/.exec(s.trim()); return m && (!m[1] || m[1] === this.tag) && (!m[2] || m[2] in this.attrs); }); }
  closest(sel) { return this.matches(sel) ? this : null; }
  querySelectorAll(sel) { return this.kids.filter((k) => k.matches(sel)); }
  getAttribute(k) { return this[k] || null; }
  removeAttribute(k) { delete this[k]; }
  focus() {} select() {}
  get nextElementSibling() { return {}; }
}
function parse(html) {
  return [...html.matchAll(/<(\w+)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*>/g)].map((m) => {
    const a = {};
    for (const x of m[2].matchAll(/([\w-]+)(?:="([^"]*)")?/g)) a[x[1]] = x[2] || "";
    return new El(m[1], a);
  });
}

async function openStudio(over) {
  const statics = parse(HTML.replace(/<(style|script)[\s\S]*?<\/\1>/g, ""));
  const all = () => statics.concat(...statics.map((e) => e.kids));
  const $ = (id) => all().find((e) => e.id === id) || null;
  const app = Object.assign(LOGIC.clone(LOGIC.DEFAULT_STATE), {version: 1, scene: "live"}, over), sent = [];
  let state = {}, hook = null, view = "live";
  const ids = {live: ["bug", "goal", "cam", "bar", "chat"], brb: ["brand", "headline", "count", "socials", "game", "cam", "bar"]};
  const own = () => ((state.custom || {})[view] || []);
  const api = {
    replace(s) { state = LOGIC.clone(s); }, setScene(s) { view = s; }, setEdit() {}, pause() {}, get state() { return state; },
    select(id) { api.selected = id; hook({type: "select", id}); }, selected: null, set hook(f) { hook = f; },
    elements: () => (ids[view] || []).map((id) => ({id, name: id, hidden: !!(((state.layout || {})[view] || {})[id] || {}).hidden, overlay: ""}))
      .concat(own().map((c) => ({id: c.id, name: c.name || c.text, custom: true, overlay: c.w || ""}))),
    elementName: (id) => id, fonts: () => ["Barlow"], cameras: async () => [], overlayInfo: () => ({um: 200, uw: 400}),
  };
  $("sc").contentWindow = {LTH_STREAM: api, document: {querySelector: () => null},
    LTH_THEMES: [{id: app.theme, name: "T", cat: "C", palette: {bg: "#000000", bg2: "#111111", fg: "#ffffff", dim: "#888888", accent: "#ffcc00", accent2: "#cc00ff"}}]};
  const answer = (body) => ({ok: true, status: 200, headers: new Map([["X-Version", String(app.version)]]), json: async () => body});
  const page = {
    window: {LTH_LOGIC: LOGIC}, location: {search: "?k=key"}, innerWidth: 1500, innerHeight: 900,
    document: {getElementById: $, body: new El("body", {}), addEventListener() {}, activeElement: null, hidden: false,
      querySelectorAll: (s) => (s === ".pane" ? statics.filter((e) => e.classList.contains("pane")) : []), querySelector: () => null},
    ResizeObserver: class { observe() {} },
    setInterval() {}, clearTimeout() {}, setTimeout(fn, ms) { if (ms === 250 || ms === 0) setImmediate(fn); return 1; },
    async fetch(url, opt) {
      if (opt && opt.method === "POST") {
        const p = JSON.parse(opt.body);
        sent.push(p); LOGIC.patch(app, p); app.version++;
        assert.equal(opt.headers["X-LTH-Studio"], "key");
        return answer({ok: true, version: app.version, state: LOGIC.clone(app)});
      }
      if (url === "state.json") return answer(LOGIC.clone(app));
      return new Promise(() => {});  // the long poll and the live feed: nothing new
    },
  };
  const code = HTML.match(/<script>([\s\S]*?)<\/script>/)[1];
  new Function(...Object.keys(page), code)(...Object.values(page));
  $("sc").fire("load");
  const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((ok) => setImmediate(ok)); };
  await settle();
  const click = (id, attrs) => { const b = attrs ? new El("button", attrs) : $(id); $(id).fire("click", {target: b}); };
  return {$, app, sent, click, settle, api,
    async edit(scene, id) { click("mode", {"data-m": "edit"}); click("scenes", {"data-k": scene}); api.select(id); await settle(); },
    async set(id, type, value) { const e = $(id); if (typeof value === "boolean") e.checked = value; else e.value = String(value); e["on" + type]({target: e}); await settle(); }};
}

const CUSTOM = {live: [{id: "w1", w: "relative", name: "Relative", nw: 400, nh: 200, lw: 400}, {id: "t1", text: "Hi"}]};
const LAYOUT = {live: {w1: {rect: [100, 100, 400, 200]}}};

test("the screen buttons come from the shared list", async () => {
  const s = await openStudio();
  assert.deepEqual([...s.$("scenes").innerHTML.matchAll(/data-k="(\w+)" class="(\w*)">([^<]+)/g)].map((m) => [m[1], m[3], m[2]]),
    LOGIC.SCENES.map((k) => [k, LOGIC.SCENE_TITLES[k], k === "live" ? "on" : ""]));
});

test("every element opens with the fields it has", async () => {
  const s = await openStudio({custom: CUSTOM, layout: LAYOUT});
  const want = {
    "live bug": "show text s x y font op pa", "live goal": "show s x y font op pa", "live cam": "show text x y w h font op pa",
    "live bar": "show s font op pa", "live chat": "show x y w h op", "live w1": "show x y ws lw op del", "live t1": "show text s x y font op del",
    "brb game": "show x y w h gf op", "brb socials": "show s x y dir font op", "brb headline": "show text s x y font op",
  };
  for (const [k, fields] of Object.entries(want)) {
    const [scene, id] = k.split(" ");
    await s.edit(scene, id);
    const have = [...s.$("p-el").innerHTML.matchAll(/ id="f-(\w+)"/g)].map((m) => m[1]).filter((f) => !/^(sv|wsv|lwv|opv|pav|rp|rs)$/.test(f));
    assert.deepEqual(have.sort(), fields.split(" ").sort(), k);
    assert.equal(/id="g-title"/.test(s.$("p-el").innerHTML), id === "goal");
    assert.equal(/data-bi="viewers"/.test(s.$("p-el").innerHTML), id === "bar");
  }
  assert.deepEqual(s.sent, []);  // looking changes nothing
});

test("fields change the state, Undo and Redo put it back", async () => {
  const s = await openStudio({custom: CUSTOM, layout: LAYOUT});
  const step = async (id, type, value, get, want) => {
    const was = get();
    await s.set(id, type, value);
    assert.deepEqual(get(), want, id);
    s.click("undo"); await s.settle(); assert.deepEqual(get(), was, id + " undo");
    s.click("redo"); await s.settle(); assert.deepEqual(get(), want, id + " redo");
  };
  await s.edit("live", "cam");
  await step("f-w", "change", 640, () => s.app.layout.live.cam, {rect: [1400, 770, 640, 360]});
  await s.edit("live", "cam");
  await step("f-show", "change", false, () => (s.app.layout.live.cam || {}).hidden, true);
  await s.edit("live", "chat");
  await step("f-h", "change", 10, () => s.app.layout.live.chat, {rect: [560, 300, 800, 90]});
  await s.edit("live", "bug");
  await step("f-x", "change", 300, () => s.app.layout.live.bug, {x: 300});
  await s.set("f-x", "change", "");
  assert.deepEqual(s.app.layout.live.bug, {});
  await s.edit("live", "bar");
  s.$("p-el").querySelectorAll("[data-bi]").forEach((c) => { if (c.dataset.bi === "last_sub") { c.checked = true; c.onchange(); } });
  await s.settle();
  assert.deepEqual(s.app.bar.items, LOGIC.BAR_ITEMS);
});

test("sliders: a drag is one undo step", async () => {
  const s = await openStudio({custom: CUSTOM, layout: LAYOUT});
  await s.edit("live", "w1");
  for (const v of [450, 500, 600]) await s.set("f-lw", "input", v);
  assert.equal(String(s.$("f-lwv").textContent), "600");
  assert.equal(s.app.custom.live[0].lw, 600);
  assert.deepEqual(s.app.layout.live.w1.rect, [100, 100, 600, 200]);
  s.click("undo"); await s.settle();
  assert.equal(s.app.custom.live[0].lw, 400);
  assert.deepEqual(s.app.layout.live.w1.rect, [100, 100, 400, 200]);
  assert.equal(s.$("undo").disabled, true);
});

test("Delete and Reset", async () => {
  const s = await openStudio({custom: CUSTOM, layout: LAYOUT, style: {t1: {opacity: .5}}});
  await s.edit("live", "t1");
  s.$("f-rs").onclick(); await s.settle();
  assert.deepEqual(s.app.style, {});
  s.$("f-del").onclick(); await s.settle();
  assert.deepEqual(s.app.custom.live.map((c) => c.id), ["w1"]);
  s.click("undo"); await s.settle();
  assert.deepEqual(s.app.custom.live.map((c) => c.id), ["w1", "t1"]);
});

test("Live: a screen goes on air at once, without an undo step", async () => {
  const s = await openStudio();
  s.click("scenes", {"data-k": "brb"}); await s.settle();
  assert.deepEqual(s.sent, [{scene: "brb"}]);
  assert.equal(s.$("undo").disabled, true);
});
