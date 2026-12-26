/* LTH Stream package: the plain rules shared by the scene page (engine.js) and the Studio (studio.html). No DOM here,
   so tests/js runs this file with Node. The app has the same rules in Python (streampkg.py, obsws.py);
   tests/test_v093_stream.py checks that both sides agree. */
(function (make) {
  "use strict";
  const api = make();
  if (typeof module === "object" && module.exports) module.exports = api; else window.LTH_LOGIC = api;
})(function () {
  "use strict";
  const W = 1920, H = 1080;
  // the app's list: obs.py STREAM_SCENES, STREAM_TITLES
  const SCENE_TITLES = {intro: "Intro", starting: "Not in game", live: "Live", brb: "BRB", outro: "Outro"};
  const SCENES = Object.keys(SCENE_TITLES);
  const BAR_ITEMS = ["viewers", "last_donation", "top_donor", "last_follow", "last_sub"];
  const LAYOUT = {
    camera: {s: [384, 216], m: [480, 270], l: [640, 360], margin: 40},
    game: {starting: [560, 300, 800, 450], brb: [560, 300, 800, 450]},
  };
  const DEFAULT_STATE = {
    version: 0, theme: "trackmap-gold", scene: "starting",
    brand: {title: "Your Channel", subtitle: "", logo: "", accent: "", accent2: "", palette: {},
            socials: ["twitch.tv/yourname", "youtube.com/@yourname", "discord.gg/yourserver"]},
    texts: {intro: "", starting: "Starting soon", brb: "Be right back", outro: "Thanks for watching", live_tag: "LIVE"},
    camera: {show: true, name: "", corner: "br", size: "m", source: "lth", device: "", device_name: "", mirror: false},
    countdown: {end_ms: 0},
    bar: {show: true, pos: "bottom", items: ["viewers", "last_donation", "top_donor", "last_follow"]},
    streamlabs: {alert_set: false, alert_bad: false, chat_set: false, chat_bad: false},  // the links stay in the app
    goal: {title: "Donation goal", target: 100, raised: 0, currency: "EUR", raised_edit: 0},
    game_frame: "ui",   // what OBS shows in the frame off air: "ui" the iRacing window, "screen" the main monitor
    quality: "full",    // background animation: "full" 30 fps, "light" 15 fps, "still" a still picture
    layout: {}, style: {}, custom: {}, media: {},
  };

  const clone = (o) => JSON.parse(JSON.stringify(o));
  const isObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const isEmpty = (o) => !Object.keys(o).length;
  const ENT = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"};
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ENT[c]); }

  // ---------------------------------------------------------------- state: what changed, and putting it on another copy
  function same(a, b) {
    if (a === b) return true;
    if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((v, i) => same(v, b[i]));
    if (!isObj(a) || !isObj(b)) return false;
    const ks = Object.keys(a);
    return ks.length === Object.keys(b).length && ks.every((k) => has(b, k) && same(a[k], b[k]));
  }
  // Merge patch from a to b (RFC 7396, the app does the same in Python): only the changed keys, null = remove the key.
  // Lists and plain values are always whole. A null value is the same as no key.
  function diff(a, b) {
    const out = {};
    for (const k of Object.keys(a)) if (a[k] != null && b[k] == null) out[k] = null;
    for (const k of Object.keys(b)) {
      if (b[k] == null || same(a[k], b[k])) continue;
      if (isObj(a[k]) && isObj(b[k])) { const d = diff(a[k], b[k]); if (!isEmpty(d)) out[k] = d; }
      else out[k] = clone(b[k]);
    }
    return out;
  }
  function patch(dst, p) {  // changes dst
    for (const k of Object.keys(p)) {
      if (k === "__proto__") continue;
      if (p[k] === null) delete dst[k];
      else if (isObj(p[k])) dst[k] = patch(isObj(dst[k]) ? dst[k] : {}, p[k]);
      else dst[k] = clone(p[k]);
    }
    return dst;
  }
  // The change before -> after, made somewhere else (in the app, on air), put on another copy of the state.
  // Texts and overlays (custom) go one by one, so the copy keeps its own.
  function rebase(copy, before, after) {
    const p = diff(before, after), lists = p.custom || {};
    delete p.custom;
    patch(copy, p);
    for (const sc of Object.keys(lists)) {
      const was = (before.custom || {})[sc] || [], now = (after.custom || {})[sc] || [];
      const find = (list, id) => list.find((c) => c.id === id);
      copy.custom = copy.custom || {};
      const own = (copy.custom[sc] || []).filter((c) => !find(was, c.id) || find(now, c.id))
        .map((c) => { const n = find(now, c.id); return n && !same(n, find(was, c.id)) ? clone(n) : c; });
      copy.custom[sc] = own.concat(now.filter((c) => !find(was, c.id) && !find(own, c.id)).map(clone));
      if (lists[sc] === null && !copy.custom[sc].length) delete copy.custom[sc];
    }
    return copy;
  }

  // The Studio's copy of the state. It sends only what the streamer changed here, so a save or an Undo never puts back
  // something the app changed in the meantime (camera, on-air screen, donations).
  const ON_AIR = ["scene", "countdown", "game_frame"];  // go out only when pressed, never with a design save
  const UNDO_MAX = 150;
  function studioState(st) {
    const strip = (x) => { const s = clone(x); delete s.version; return s; };
    let base = strip(st), S = clone(base), air = {}, flying = null, undo = [], redo = [];
    const others = (before, after) => { for (const s of undo.concat(redo)) rebase(s, before, after); };
    const step = (from, to) => { if (!from.length) return false; to.push(clone(S)); S = from.pop(); return true; };
    return {
      get S() { return S; },
      get canUndo() { return undo.length > 0; },
      get canRedo() { return redo.length > 0; },
      remember() { undo.push(clone(S)); if (undo.length > UNDO_MAX) undo.shift(); redo = []; },
      undo: () => step(undo, redo),
      redo: () => step(redo, undo),
      live(fn) {  // on air right now: not an undo step, and Undo doesn't take it back
        const before = clone(S);
        fn(S);
        others(before, S);
        const d = diff(before, S), now = {};
        for (const k of ON_AIR) if (has(d, k)) now[k] = d[k];
        if (d.goal) for (const k of ["raised", "raised_edit"]) if (has(d.goal, k)) (now.goal = now.goal || {})[k] = d.goal[k];
        patch(air, now);
        return !isEmpty(now);
      },
      pending() {  // what the app doesn't have yet
        const d = diff(base, S);
        for (const k of ON_AIR.concat("streamlabs")) delete d[k];
        if (d.goal) { delete d.goal.raised; delete d.goal.raised_edit; if (isEmpty(d.goal)) delete d.goal; }
        return patch(d, air);
      },
      take() { flying = {p: this.pending(), air}; air = {}; return flying.p; },  // being sent
      sent(ok) {
        if (!flying) return;
        if (ok) patch(base, flying.p); else air = patch(flying.air, air);
        flying = null;
      },
      receive(x) {  // the app's state -> whether it brought anything new
        const now = strip(x), d = diff(base, now);
        if (isEmpty(d)) return false;
        for (const k of ON_AIR) if (has(d, k)) delete air[k];  // the app decided later
        rebase(S, base, now);
        others(base, now);
        base = now;
        return true;
      },
      add(p) { return this.receive(patch(clone(base), p)); },  // the app has already saved this (logo, media)
    };
  }

  // ---------------------------------------------------------------- places on the screen, [x, y, w, h]
  const rectOf = (o) => (o && o.rect ? o.rect.slice(0, 4).map(Number) : null);
  function camRect(cam, o) {
    const c = cam || {}, own = rectOf(o);
    if (own) return own;
    const [w, h] = LAYOUT.camera[c.size] || LAYOUT.camera.m, m = LAYOUT.camera.margin, corner = c.corner || "br";
    return [corner[1] === "l" ? m : W - m - w, corner[0] === "t" ? m : H - m - h, w, h];
  }
  function gameRect(scene, o) { return LAYOUT.game[scene] ? rectOf(o) || LAYOUT.game[scene].slice() : null; }
  // An LTH overlay is as wide as its box; the height follows what's drawn, z = {w, h} px.
  function overlayBox(r, z) {
    if (!z) return r;
    const h = Math.round(r[2] * z.h / z.w);
    let y = r[1] + r[3] / 2 > H / 2 ? r[1] + r[3] - h : r[1];  // grows away from the nearest edge of the screen
    if (r[1] >= 0 && r[1] + r[3] <= H + 1) y = Math.max(0, Math.min(y, H - h));  // and never off the screen by itself
    return [r[0], Math.round(y), r[2], h];
  }
  function scaleRect(r, width) {  // the same shape, `width` wide, around the same centre, on the screen
    let w = width, h = w * r[3] / r[2];
    if (w < 80) { h *= 80 / w; w = 80; }
    if (w > W) { h *= W / w; w = W; }
    if (h > H) { w *= H / h; h = H; }
    w = Math.round(w); h = Math.round(h);
    const x = Math.round(r[0] + r[2] / 2 - w / 2), y = Math.round(r[1] + r[3] / 2 - h / 2);
    return [Math.max(0, Math.min(W - w, x)), Math.max(0, Math.min(H - h, y)), w, h];
  }
  // A side handle dragged to px: the overlay gets wider / narrower, the text keeps its size, the other side stays.
  // z.uw - its width in the app's units, z.um - the narrowest it can be.
  function sideRect(r, z, left, px) {
    const k = r[2] / z.uw, max = Math.max(left ? r[0] + r[2] : W - r[0], r[2]);
    const want = Math.max(k * z.um, Math.min(max, left ? r[0] + r[2] - px : px - r[0]));
    const lw = Math.max(z.um, Math.round(want / k / 4) * 4), w = Math.round(lw * k);
    return {lw, rect: [left ? r[0] + r[2] - w : r[0], r[1], w, r[3]]};
  }

  // ---------------------------------------------------------------- Streamlabs widget links
  // streamlabs.com/.../alert-box/... or .../chat-box/... ending in the long widget token (not the dashboard or a help
  // page - those show Streamlabs' "Page not found" on stream)
  const SL_RE = {
    "alert-box": /^https:\/\/(?:www\.|beta\.)?streamlabs\.com\/(?:alert-box\/v\d+|widgets\/frame\/alertbox)\/[A-Za-z0-9_-]{8,512}\/?(?:[?#].*)?$/i,
    "chat-box": /^https:\/\/(?:www\.|beta\.)?streamlabs\.com\/(?:widgets\/)?chat-box(?:\/v\d+)?\/[A-Za-z0-9_-]{8,512}\/?(?:[?#].*)?$/i,
  };
  function cleanLink(url) {
    return String(url || "").trim().replace(/^["']+|["']+$/g, "").trim().replace(/^http:\/\//i, "https://")
      .replace(/^https:\/\/(www\.)?twitchalerts\.com\//i, "https://streamlabs.com/");
  }
  function linkOk(url, kind) { return SL_RE[kind].test(cleanLink(url)); }

  return {W, H, SCENES, SCENE_TITLES, BAR_ITEMS, LAYOUT, DEFAULT_STATE, clone, isEmpty, esc, same, diff, patch, rebase, studioState,
          camRect, gameRect, overlayBox, scaleRect, sideRect, cleanLink, linkOk};
});
