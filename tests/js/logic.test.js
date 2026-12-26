// Plain rules of the Studio and the scene page: node --test tests/js/logic.test.js (pytest runs it: test_v093_stream.py)
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("../../lth_overlays/data/stream/logic.js");
const eq = assert.deepEqual;

// the app's side: keeps the state, takes a patch, answers with the new state
function fakeApp(over) {
  const st = Object.assign(L.clone(L.DEFAULT_STATE), {version: 1}, over);
  return {
    st,
    set(p) { L.patch(st, p); st.version++; },
    save(s) { const p = s.take(); L.patch(st, L.clone(p)); st.version++; s.sent(true); s.receive(L.clone(st)); return p; },
    show(s) { return s.receive(L.clone(st)); },
  };
}
const open = (app) => L.studioState(L.clone(app.st));

test("diff and patch: only what changed, there and back", () => {
  const cases = [
    [{}, {}], [{a: 1}, {a: 1}], [{a: 1}, {a: 2, b: {c: [1]}}], [{a: {b: 1, c: 2}}, {a: {c: 2}}],
    [{l: [1, 2]}, {l: [2]}], [{a: {b: {c: 1}}}, {a: {}}], [{a: 1}, {a: {b: 1}}], [{a: {b: 1}}, {a: 1}], [{}, {a: {}}],
  ];
  for (const [a, b] of cases) {
    const a0 = L.clone(a), d = L.diff(a, b);
    eq(L.patch(L.clone(a), d), b);
    eq(a, a0);
    eq(L.diff(b, b), {});
  }
  eq(L.diff({a: {b: 1, c: 2}, d: 1}, {a: {b: 1, c: 3}}), {a: {c: 3}, d: null});
  eq(L.diff({a: null}, {}), {});  // null is the same as no key
  eq(L.diff({}, {a: null}), {});
  L.patch({}, JSON.parse('{"__proto__": {"polluted": 1}}'));
  assert.equal({}.polluted, undefined);
});

test("esc", () => {
  assert.equal(L.esc(`<img src=x onerror="a('b')">&`), "&lt;img src=x onerror=&quot;a(&#39;b&#39;)&quot;&gt;&amp;");
  assert.equal(L.esc(null) + L.esc(undefined) + L.esc(0), "0");
});

test("a design save sends only its own change", () => {
  const app = fakeApp(), s = open(app);
  s.remember(); s.S.brand.title = "Team";
  eq(s.pending(), {brand: {title: "Team"}});
  app.set({camera: {name: "From the app"}, scene: "live"});  // before the save went out
  eq(app.save(s), {brand: {title: "Team"}});
  assert.equal(app.st.camera.name, "From the app");
  assert.equal(app.st.scene, "live");
  assert.equal(s.S.scene, "live");
  eq(s.pending(), {});
});

test("0.9.0: Undo changes the state and sends it", () => {
  const app = fakeApp(), s = open(app);
  s.remember(); s.S.brand.title = "Oops"; app.save(s);
  assert.ok(s.undo());
  assert.equal(s.S.brand.title, "Your Channel");
  eq(app.save(s), {brand: {title: "Your Channel"}});
  assert.equal(app.st.brand.title, "Your Channel");
  assert.ok(s.redo() && !s.redo());
  app.save(s);
  assert.equal(app.st.brand.title, "Oops");
  assert.ok(s.canUndo && !s.canRedo);
});

test("Undo keeps what the app changed after the step", () => {
  const app = fakeApp(), s = open(app);
  s.remember(); s.S.texts.brb = "Back in 5"; app.save(s);
  app.set({camera: {name: "New", corner: "tl"}, streamlabs: {alert_set: true}, scene: "live", goal: {raised: 25}});
  assert.ok(app.show(s));
  s.undo();
  assert.equal(s.S.texts.brb, "Be right back");
  assert.equal(s.S.camera.name, "New");
  assert.equal(s.S.scene, "live");
  eq(app.save(s), {texts: {brb: "Be right back"}});
  s.redo();
  eq(app.save(s), {texts: {brb: "Back in 5"}});
  assert.equal(app.st.goal.raised, 25);
  assert.equal(app.st.streamlabs.alert_set, true);
});

test("on air: goes out only when pressed, and Undo doesn't take it back", () => {
  const app = fakeApp(), s = open(app);
  s.remember(); s.S.brand.subtitle = "GT3";
  assert.ok(s.live((x) => { x.scene = "brb"; }));
  eq(app.save(s), {brand: {subtitle: "GT3"}, scene: "brb"});
  s.S.scene = "outro"; s.S.countdown = {end_ms: 5};  // not through live(): never sent
  eq(s.pending(), {});
  app.show(s);
  s.undo();
  eq(s.pending(), {brand: {subtitle: ""}});
  assert.ok(!s.live((x) => { x.layout.live = {goal: {hidden: false}}; }));  // a design change made in Live
  s.live((x) => { x.goal.raised = 50; x.goal.raised_edit = 7; });
  eq(s.pending(), {brand: {subtitle: ""}, layout: {live: {goal: {hidden: false}}}, goal: {raised: 50, raised_edit: 7}});
});

test("a screen switched in the app wins over one that could not be sent", () => {
  const app = fakeApp(), s = open(app);
  s.live((x) => { x.scene = "brb"; });
  s.take(); s.sent(false);  // the app was busy
  eq(s.pending(), {scene: "brb"});
  app.set({scene: "live"}); app.show(s);
  eq(s.pending(), {});
  assert.equal(s.S.scene, "live");
});

test("typing while a save is on its way", () => {
  const app = fakeApp(), s = open(app);
  s.remember(); s.S.brand.title = "a";
  const p = s.take();
  s.S.brand.title = "ab";
  app.set(L.clone(p)); s.sent(true); app.show(s);
  assert.equal(s.S.brand.title, "ab");
  eq(s.pending(), {brand: {title: "ab"}});
});

test("overlays added on air survive Undo of an earlier text, and the text still goes", () => {
  const app = fakeApp(), s = open(app);
  s.remember(); s.S.custom.live = [{id: "t1", text: "Hi"}]; app.save(s);
  s.live((x) => { x.custom.live.push({id: "w1", w: "relative", lw: 400}); }); app.save(s);
  s.undo(); app.save(s);
  eq(app.st.custom.live, [{id: "w1", w: "relative", lw: 400}]);
  s.redo(); app.save(s);
  eq(app.st.custom.live.map((c) => c.id).sort(), ["t1", "w1"]);
});

test("files saved by the app are not a design change", () => {
  const app = fakeApp(), s = open(app);
  s.remember(); s.S.brand.title = "x";
  s.add({media: {intro: {file: "a.mp4", kind: "video"}}, brand: {logo: "l.png?1"}});
  eq(s.pending(), {brand: {title: "x"}});
  s.undo();
  assert.equal(s.S.media.intro.file, "a.mp4");
  assert.equal(s.S.brand.logo, "l.png?1");
  s.add({media: {intro: null}});
  eq(s.S.media, {});
  eq(s.pending(), {});
});

test("undo steps are limited", () => {
  const s = open(fakeApp());
  for (let i = 0; i < 400; i++) { s.remember(); s.S.brand.title = "t" + i; }
  let n = 0;
  while (s.undo()) n++;
  assert.equal(n, 150);
  s.remember();
  assert.ok(!s.canRedo);
});

test("an overlay's box follows the content and stays on the screen", () => {
  eq(L.overlayBox([100, 100, 600, 300], null), [100, 100, 600, 300]);
  eq(L.overlayBox([100, 100, 600, 300], {w: 1200, h: 400}), [100, 100, 600, 200]);
  eq(L.overlayBox([100, 700, 600, 300], {w: 600, h: 200}), [100, 800, 600, 200]);  // in the lower half: the bottom stays
  eq(L.overlayBox([100, 500, 600, 300], {w: 600, h: 900})[1], 0);
  eq(L.overlayBox([0, -50, 600, 300], {w: 600, h: 300}), [0, -50, 600, 300]);  // moved off the screen on purpose
});

test("bigger and smaller: same shape, same centre, on the screen", () => {
  eq(L.scaleRect([500, 400, 400, 200], 800), [300, 300, 800, 400]);
  eq(L.scaleRect([0, 0, 400, 200], 800), [0, 0, 800, 400]);
  eq(L.scaleRect([500, 400, 400, 200], 10), [660, 480, 80, 40]);
  const [x, y, w, h] = L.scaleRect([500, 400, 200, 400], 5000);
  assert.ok(x >= 0 && y === 0 && h === 1080 && w === 540);
});

test("side handles: the text keeps its size, the other side stays", () => {
  const r = [800, 100, 600, 300], z = {uw: 600, um: 300};
  eq(L.sideRect(r, z, false, 1500), {lw: 700, rect: [800, 100, 700, 300]});
  eq(L.sideRect(r, z, true, 700), {lw: 700, rect: [700, 100, 700, 300]});
  eq(L.sideRect(r, z, false, 0).lw, 300);  // not narrower than it can be
  eq(L.sideRect(r, z, false, 9999).rect, [800, 100, 1120, 300]);  // up to the edge of the screen
  eq(L.sideRect([800, 100, 300, 150], z, false, 1150), {lw: 700, rect: [800, 100, 350, 150]});  // shown at 50 %
});

test("Streamlabs links", () => {
  const t = "0A1B2C3D4E5F60718293";
  assert.ok(L.linkOk(` "http://streamlabs.com/alert-box/v3/${t}" `, "alert-box"));
  assert.ok(L.linkOk(`https://www.twitchalerts.com/alert-box/v3/${t}`, "alert-box"));
  assert.ok(L.linkOk(`https://streamlabs.com/widgets/chat-box/v1/${t}`, "chat-box"));
  assert.ok(!L.linkOk(`https://streamlabs.com/widgets/chat-box/v1/${t}`, "alert-box"));
  assert.ok(!L.linkOk("https://streamlabs.com/dashboard#/alertbox", "alert-box"));
  assert.ok(!L.linkOk(`https://evil.example/alert-box/v3/${t}`, "alert-box"));
});
