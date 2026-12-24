/* LTH Stream package: scene engine. One page per OBS scene (intro, starting, live, brb, outro), 1920x1080.
   Background animation on a canvas, text and frames in the DOM. Camera and game areas stay transparent:
   OBS shows the camera / game capture through them. Settings come live from the app (long-poll), so changing
   anything in the Stream tab updates OBS without reloading. Light on CPU: 30 fps, static layers drawn once,
   paused while the page is hidden. */
(function () {
  "use strict";
  const W = 1920, H = 1080;
  const qs = new URLSearchParams(location.search);
  // relative: works at http://127.0.0.1:<port>/stream/<scene> (app) and as a plain folder (demo)
  const BASE = window.LTH_BASE != null ? window.LTH_BASE : ".";
  const DEMO = qs.get("demo") === "1" || !!window.LTH_DEMO;
  const SCENES = ["intro", "starting", "live", "brb", "outro"];
  let scene = window.LTH_SCENE || qs.get("scene") || (location.pathname.match(/\/stream\/(\w+)/) || [])[1] || "starting";
  const FOLLOW = scene === "program" || scene === "auto";  // one browser source that follows the app's scene
  const IN_OBS = !!window.obsstudio;  // OBS browser source (the only place that should hold the camera on air)
  const PREVIEW = qs.get("preview") === "1";  // the app's small preview: never opens the camera
  if (!SCENES.includes(scene)) scene = "starting";

  const FONT_FILES = {
    "Saira SemiCondensed": "SairaSemiCondensed-Bold.ttf", "Oswald": "Oswald-VF.ttf", "Kanit": "Kanit-SemiBold.ttf",
    "Barlow Condensed": "BarlowCondensed-SemiBold.ttf", "JetBrains Mono": "JetBrainsMono-VF.ttf",
    "Oxanium": "Oxanium-VF.ttf", "Exo 2": "Exo2-VF.ttf", "Titillium Web": "TitilliumWeb-Bold.ttf",
    "Montserrat": "Montserrat-Bold.ttf", "Chakra Petch": "ChakraPetch-Medium.ttf",
    "Roboto Condensed": "RobotoCondensed-VF.ttf", "Teko": "Teko-VF.ttf", "Russo One": "RussoOne-Regular.ttf",
    "Saira Condensed": "SairaCondensed-SemiBold.ttf", "Rajdhani": "Rajdhani-SemiBold.ttf",
    "IBM Plex Sans Condensed": "IBMPlexSansCondensed-SemiBold.ttf", "Space Grotesk": "SpaceGrotesk-VF.ttf",
    "Outfit": "Outfit-VF.ttf",
  };
  const LAYOUT = {
    camera: {s: [384, 216], m: [480, 270], l: [640, 360], margin: 40},
    game: {starting: [560, 300, 800, 450], brb: [560, 300, 800, 450]},
  };
  const DEFAULT_STATE = {
    version: 0, theme: window.LTH_THEME_DEFAULT || "trackmap-gold", scene: "starting",
    brand: {title: "Your Channel", subtitle: "", logo: "", accent: "", accent2: "", palette: {},
            socials: ["twitch.tv/yourname", "youtube.com/@yourname", "discord.gg/yourserver"]},
    texts: {intro: "", starting: "Starting soon", brb: "Be right back", outro: "Thanks for watching", live_tag: "LIVE"},
    camera: {show: true, name: "", corner: "br", size: "m", source: "lth", device: "", mirror: false},
    countdown: {end_ms: 0},
    bar: {show: true, pos: "bottom", items: ["viewers", "last_donation", "top_donor", "last_follow"]},
    streamlabs: {alert_url: "", chat_url: ""},
    goal: {title: "Donation goal", target: 100, raised: 0, currency: "EUR"},
    game_frame: "ui",   // what OBS shows in the frame off air: "ui" the iRacing window, "screen" the main monitor
    quality: "full",    // background animation: "full" 30 fps, "light" 15 fps, "still" a still picture
    layout: {}, style: {}, custom: {}, media: {},
  };
  let state = merge(JSON.parse(JSON.stringify(DEFAULT_STATE)), window.LTH_STATE || {});
  if (DEMO && !window.LTH_STATE) state.countdown.end_ms = Date.now() + 5 * 60000;
  if (FOLLOW && SCENES.includes(state.scene)) scene = state.scene;
  let live = DEMO ? {viewers: 128, last_donation: {name: "Sample donor", amount: "5.00 EUR"},
                     top_donor: {name: "Top donor", amount: "20.00 EUR"}, last_follow: "new_follower",
                     last_sub: null, live: true} : {};
  if (qs.get("theme")) state.theme = qs.get("theme");

  function merge(a, b) {
    for (const k in b) {
      if (b[k] && typeof b[k] === "object" && !Array.isArray(b[k]) && a[k] && typeof a[k] === "object") merge(a[k], b[k]);
      else a[k] = b[k];
    }
    return a;
  }
  function theme() {
    const all = window.LTH_THEMES || [];
    const th = all.find((t) => t.id === state.theme) || all.find((t) => t.id === window.LTH_THEME_DEFAULT) || all[0];
    const pal = Object.assign({}, th.palette);
    if (state.brand.accent) pal.accent = state.brand.accent;
    if (state.brand.accent2) pal.accent2 = state.brand.accent2;
    const over = state.brand.palette || {};
    for (const k of ["bg", "bg2", "fg", "dim", "accent", "accent2", "x1", "x2", "x3"]) if (/^#[0-9a-f]{6}$/i.test(over[k] || "")) pal[k] = over[k];
    pal.x1 = pal.x1 || pal.accent; pal.x2 = pal.x2 || pal.accent2; pal.x3 = pal.x3 || pal.bg2;
    return {th, pal};
  }
  function rgba(hex, a) {
    const h = hex.replace("#", "");
    const n = parseInt(h.length === 3 ? h.split("").map((c) => c + c).join("") : h, 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c])); }
  // deterministic random so every reload looks the same
  function rng(seed) { let s = seed >>> 0 || 1; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }

  // ------------------------------------------------------------------ DOM
  const root = document.getElementById("lth") || document.body;
  root.innerHTML = '<canvas id="bg" width="1920" height="1080"></canvas><div id="ui"></div>';
  const canvas = root.querySelector("#bg");
  const ctx = canvas.getContext("2d");
  const ui = root.querySelector("#ui");
  const fontsDone = {};
  function loadFont(fam) {
    if (!fam || fontsDone[fam] || !FONT_FILES[fam]) return;
    fontsDone[fam] = true;
    try {
      const f = new FontFace(fam, `url(${BASE}/fonts/${FONT_FILES[fam]})`, {weight: "100 900"});
      f.load().then((ff) => { document.fonts.add(ff); }).catch(() => {});
    } catch (e) { /* old browser: CSS fallback */ }
  }
  loadFont("Barlow Condensed");

  // ------------------------------------------------------------------ layout: every element can be moved, scaled,
  // hidden and recoloured per scene. Defaults below; overrides live in state.layout[scene][id] and state.style[id].
  // [x, y, anchor-x 0..1 (0 = left edge at x, .5 = centred), hidden by default]
  const DEF = {
    intro:    {logo: [960, 380, .5], title: [960, 575, .5], sub: [960, 662, .5], msg: [960, 735, .5], socials: [960, 830, .5, 1]},
    starting: {brand: [60, 98, 0], headline: [960, 205, .5], count: [960, 828, .5], socials: [60, 965, 0]},
    brb:      {brand: [60, 98, 0], headline: [960, 205, .5], count: [960, 828, .5], socials: [60, 965, 0]},
    outro:    {logo: [960, 370, .5], headline: [960, 572, .5], socials: [960, 690, .5]},
    live:     {bug: [36, 58, 0]},
  };
  for (const sc of SCENES) DEF[sc].goal = [960, 62, .5, 1];  // donation goal: off until turned on for a screen
  const EL_NAMES = {logo: "Logo", title: "Title", sub: "Subtitle", msg: "Message", socials: "Socials", brand: "Brand",
                    headline: "Headline", count: "Countdown", bug: "Live badge", game: "Game frame", cam: "Camera",
                    bar: "Info bar", chat: "Chat", goal: "Donation goal"};
  const lay = (id) => ((state.layout || {})[scene] || {})[id] || {};
  const sty = (id) => (state.style || {})[id] || {};
  function isHidden(id, defHidden) { const o = lay(id); return o.hidden != null ? !!o.hidden : !!defHidden; }

  function camRect() {
    const c = state.camera || {};
    const o = lay("cam");
    if (isHidden("cam", scene === "intro" || scene === "outro" || c.show === false)) return null;
    if (o.rect) return o.rect.slice(0, 4).map(Number);
    const [w, h] = LAYOUT.camera[c.size] || LAYOUT.camera.m;
    const m = LAYOUT.camera.margin;
    const corner = c.corner || "br";
    const x = corner[1] === "l" ? m : W - m - w;
    const y = corner[0] === "t" ? m : H - m - h;
    return [x, y, w, h];
  }
  // a real widget link: streamlabs.com/.../alert-box/... or .../chat-box/... ending in the long widget token
  // (not the dashboard or a help page - those show Streamlabs' "Page not found" on stream)
  const SL_RE = {
    "alert-box": /^https:\/\/(?:www\.|beta\.)?streamlabs\.com\/(?:alert-box\/v\d+|widgets\/frame\/alertbox)\/[A-Za-z0-9_-]{8,512}\/?(?:[?#].*)?$/i,
    "chat-box": /^https:\/\/(?:www\.|beta\.)?streamlabs\.com\/(?:widgets\/)?chat-box(?:\/v\d+)?\/[A-Za-z0-9_-]{8,512}\/?(?:[?#].*)?$/i,
  };
  function slWidget(url, kind) { return SL_RE[kind].test(String(url || "").trim()); }

  const APP = /\/stream\/\w+/.test(location.pathname);  // served by the app (not the demo folder)
  function chatRect() {
    if (isHidden("chat", true) && !editing) return null;
    const o = lay("chat");
    return o.rect ? o.rect.slice(0, 4).map(Number) : [1460, 140, 420, 560];
  }
  function wRect(ct) {  // an added LTH overlay's box
    const o = lay(ct.id);
    return o.rect ? o.rect.slice(0, 4).map(Number) : [W - 520, 140, 480, 300];
  }
  // The app draws an overlay as wide as its box; its height follows the content (rows, classes). What's drawn is
  // reported by the overlay's page: {w, h} px, uw = width in the app's units, um = the narrowest it can be.
  const wsizes = new Map();
  function wBox(ct) {
    const r = wRect(ct), z = wsizes.get(ct.id);
    if (!z) return r;
    const h = Math.round(r[2] * z.h / z.w);
    let y = r[1] + r[3] / 2 > H / 2 ? r[1] + r[3] - h : r[1];  // grows away from the nearest edge of the screen
    if (r[1] >= 0 && r[1] + r[3] <= H + 1) y = Math.max(0, Math.min(y, H - h));  // and never off the screen by itself
    return [r[0], Math.round(y), r[2], h];
  }
  function overlaySize(frame, z) {
    const el = frame.closest("[data-el]"), id = el && el.dataset.el, o = wsizes.get(id);
    if (!id || (o && o.w === z.w && o.h === z.h && o.uw === z.uw && o.um === z.um)) return;
    wsizes.set(id, z);
    if (drag && drag.id === id) {
      if (drag.side) el.style.height = Math.round(parseFloat(el.style.width) * z.h / z.w) + "px";
    } else build();
    if (editing) { drawSelection(); if (!o || o.um !== z.um) emit({type: "size", id}); }
  }
  function wItem(id) { return ((state.custom || {})[scene] || []).find((c) => c.id === id && c.w); }
  function gameRect() {
    if (!LAYOUT.game[scene] || isHidden("game", false)) return null;
    const o = lay("game");
    return o.rect ? o.rect.slice(0, 4).map(Number) : LAYOUT.game[scene].slice();
  }

  const ICON = {
    viewers: '<svg viewBox="0 0 24 24"><path d="M12 5C6.5 5 2.7 9.2 1.5 12c1.2 2.8 5 7 10.5 7s9.3-4.2 10.5-7C21.3 9.2 17.5 5 12 5zm0 11a4 4 0 1 1 0-8 4 4 0 0 1 0 8z"/></svg>',
    last_donation: '<svg viewBox="0 0 24 24"><path d="M12 21s-7.5-4.6-9.6-9.3C.9 8.4 3 4.5 6.7 4.5c2.1 0 3.5 1.2 4.3 2.4.8-1.2 2.2-2.4 4.3-2.4 3.7 0 5.8 3.9 4.3 7.2C19.5 16.4 12 21 12 21z"/></svg>',
    top_donor: '<svg viewBox="0 0 24 24"><path d="M3 18h18l-1.5-10-4.5 4-3-7-3 7-4.5-4z"/></svg>',
    last_follow: '<svg viewBox="0 0 24 24"><path d="M9 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm0 2c-4 0-7 2-7 4.5V20h14v-1.5C16 16 13 14 9 14zm10-6V5h-2v3h-3v2h3v3h2v-3h3V8z"/></svg>',
    last_sub: '<svg viewBox="0 0 24 24"><path d="M12 2l2.9 6.6 7.1.6-5.4 4.7 1.6 7.1L12 17.3 5.8 21l1.6-7.1L2 9.2l7.1-.6z"/></svg>',
  };
  const LABEL = {viewers: "Viewers", last_donation: "Last donation", top_donor: "Top donor",
                 last_follow: "Last follow", last_sub: "Last sub"};

  // per-element colours / font / opacity become CSS variables on the element, so its parts follow them
  function styleVars(id) {
    const s = sty(id);
    let v = "";
    if (s.color) v += `--fg:${s.color};`;
    if (s.accent) v += `--ac:${s.accent};--acA:${rgba(s.accent, 0.35)};`;
    if (s.panel) v += `--bgA:${rgba(s.panel, s.panelA != null ? +s.panelA : 0.82)};`;
    if (s.font) { loadFont(s.font); v += `--disp:"${s.font}","Barlow Condensed",sans-serif;`; }
    if (s.opacity != null && s.opacity !== "") v += `opacity:${+s.opacity};`;
    return esc(v);
  }
  function barHtml() {
    const b = state.bar || {};
    if (!b.show && !editing) return "";
    if (isHidden("bar", false) && !editing) return "";
    const items = (b.items || []).map((k) => {
      let v = live[k];
      if ((v == null || v === "") && editing) v = k === "viewers" ? "128" : {name: "Name", amount: k.includes("don") ? "5.00 EUR" : ""};
      if (v == null || v === "") return "";
      const val = typeof v === "object" ? `${esc(v.name)} <b>${esc(v.amount || "")}</b>` : esc(v);
      return `<div class="bi">${ICON[k] || ""}<span class="bl">${LABEL[k] || k}</span><span class="bv">${val}</span></div>`;
    }).join("");
    const showSoc = b.socials === true || (b.socials == null && !items);
    const soc = showSoc ? (state.brand.socials || []).filter(Boolean).slice(0, 3).map((s) => `<span>${esc(s)}</span>`).join("") : "";
    const o = lay("bar"), s = +o.s || 1;
    const y = o.y != null ? +o.y : (b.pos === "top" ? 0 : H - 40 * s);
    const hid = (isHidden("bar", false) || !b.show) ? " hid" : "";
    return `<div id="bar" class="el${hid}" data-el="bar" style="top:${y}px;width:${W / s}px;transform:scale(${s});${styleVars("bar")}">` +
      (b.brand === false ? '<div class="bbrand"></div>' : `<div class="bbrand"><img class="logo" src="${esc(logoUrl())}" alt=""><span>${esc(state.brand.title)}</span></div>`) +
      `<div class="bitems">${items}</div><div class="bsoc">${soc}</div></div>`;
  }
  function money(v) { v = +v || 0; return v.toLocaleString("en-US", {minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2}); }
  function goalHtml() {
    const g = state.goal || {}, target = Math.max(0, +g.target || 0), raised = Math.max(0, +g.raised || 0);
    const pct = target ? Math.min(100, 100 * raised / target) : 0;
    return `<div class="goal"><div class="gt"><span>${esc(g.title)}</span><b>${money(raised)} / ${money(target)} ${esc(g.currency || "")}</b></div>` +
      `<div class="gb"><i style="width:${pct.toFixed(2)}%"></i></div></div>`;
  }
  function logoUrl() { return window.LTH_LOGO_URL || (!APP && qs.get("logo")) || `${BASE}/logo?v=${encodeURIComponent(state.brand.logo || "")}`; }
  function frameHtml(r, cls, inner) {
    if (!r) return "";
    const up = cls === "cam" && r[1] + r[3] > H / 2 ? " up" : "";
    const own = cls === "cam" && (state.camera || {}).source === "lth";
    const ph = own ? '<div class="camslot">' + (DEMO || PREVIEW ? '<div class="ph">CAMERA</div>' : "") + "</div>"
      : DEMO || PREVIEW || editing ? `<div class="ph">${cls === "cam" ? "CAMERA" : state.game_frame === "screen" ? "MAIN SCREEN" : "IRACING UI"}</div>` : "";
    return `<div class="frame el ${cls}${up}" data-el="${cls}" style="left:${r[0]}px;top:${r[1]}px;width:${r[2]}px;height:${r[3]}px;${styleVars(cls)}">` + ph +
      '<i class="c tl"></i><i class="c tr"></i><i class="c bl"></i><i class="c br"></i>' + (inner || "") + "</div>";
  }
  function countdownText() {
    const end = +(state.countdown && state.countdown.end_ms) || 0;
    if (!end) return editing ? "5:00" : "";
    const s = Math.max(0, Math.round((end - Date.now()) / 1000));
    return s > 0 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : (editing ? "0:00" : "");
  }
  // one positioned element: anchor point (x, y), scale s
  function elHtml(id, inner, cls) {
    const d = (DEF[scene] || {})[id] || [960, 540, .5];
    const o = lay(id);
    const hidden = isHidden(id, d[3]);
    if (hidden && !editing) return "";
    const x = o.x != null ? +o.x : d[0], y = o.y != null ? +o.y : d[1], s = +o.s || 1, ax = d[2];
    return `<div class="el${hidden ? " hid" : ""}${cls ? " " + cls : ""}" data-el="${esc(id)}" style="left:${x}px;top:${y}px;` +
      `transform:translate(${-ax * 100}%,-50%) scale(${s});transform-origin:${ax * 100}% 50%;${styleVars(id)}">${inner}</div>`;
  }
  function elementsFor(sc) {  // ids that exist in a scene (for the editor's layer list)
    const ids = Object.keys(DEF[sc] || {}).filter((id) => EL_NAMES[id]);  // free texts are added below
    if (LAYOUT.game[sc]) ids.push("game");
    ids.push("cam");
    if (sc !== "intro") ids.push("bar");
    ids.push("chat");
    // Streamlabs alerts are their own OBS source ("LTH Alerts", on top), not part of this page
    for (const c of ((state.custom || {})[sc] || [])) ids.push(c.id);
    return ids;
  }

  // The page is a list of parts (one per element). Only parts whose HTML changed are touched, so a new viewer count
  // or donation doesn't reload the overlay / chat iframes, blink the camera or replay the entrance animations.
  let editing = false, wakeAt = 0;
  const FRAME = "iframe.chatf, iframe.wf";
  function render(parts) {
    const old = new Map([...ui.children].map((n) => [n.lthKey, n])), keep = new Set(parts.map((p) => p[0]));
    let changed = false, prev = null;
    for (const [k, n] of old) if (!keep.has(k)) { n.remove(); changed = true; }
    for (const [key, html] of parts) {
      let n = old.get(key);
      if (!n || n.lthHtml !== html) {
        changed = true;
        const t = document.createElement("template");
        t.innerHTML = html;
        const neu = t.content.firstElementChild, f = n && n.querySelector(FRAME), g = neu.querySelector(FRAME);
        if (f && g && f.getAttribute("src") === g.getAttribute("src")) {  // the same iframe, only moved or restyled: a re-inserted iframe would reload
          n.className = neu.className; n.style.cssText = neu.style.cssText;
          if (g.dataset.lw) f.dataset.lw = g.dataset.lw;
        } else {
          const vid = camVideo && camVideo.parentNode && n && n.contains(camVideo);
          if (n) n.replaceWith(neu); else if (prev) prev.after(neu); else ui.prepend(neu);
          n = neu;
          const slot = n.querySelector(".camslot");
          if (slot && (vid || !ui.contains(camVideoEl()))) slot.appendChild(camVideoEl());
        }
        n.lthKey = key; n.lthHtml = html;
      }
      prev = n;
    }
    return changed;
  }
  function wake() { wakeAt = performance.now(); }  // something changed: a still picture is drawn again
  function build() {
    const {th, pal} = theme();
    loadFont(th.font);
    const st = root.style;
    st.setProperty("--bg", pal.bg); st.setProperty("--bg2", pal.bg2); st.setProperty("--fg", pal.fg);
    st.setProperty("--dim", pal.dim); st.setProperty("--ac", pal.accent); st.setProperty("--ac2", pal.accent2);
    st.setProperty("--acA", rgba(pal.accent, 0.35)); st.setProperty("--bgA", rgba(pal.bg, 0.82));
    st.setProperty("--disp", `"${th.font}", "Barlow Condensed", "Arial Narrow", sans-serif`);
    root.className = `scene-${scene} fr-${th.frame} idea-${th.idea}${DEMO ? " demo" : ""}${editing ? " editing" : ""}`;
    const tx = state.texts || {};
    const cam = camRect();
    const c = state.camera || {};
    const camHtml = frameHtml(cam, "cam", c.name ? `<div class="tag"><span>${esc(c.name)}</span></div>` : "");
    const game = gameRect();
    const title = esc(state.brand.title), sub = esc(state.brand.subtitle);
    const soc = (state.brand.socials || []).filter(Boolean).map((s) => `<span>${esc(s)}</span>`).join("");
    const socDir = sty("socials").dir === "col" ? " col" : "";
    const logo = `<img class="logo big" src="${esc(logoUrl())}" alt="">`;
    const parts = [];
    const add = (id, html) => { if (html) parts.push([scene + ":" + id, html]); };
    const el = (id, inner) => add(id, elHtml(id, inner));
    if (scene === "intro") {
      el("logo", logo); el("title", `<div class="title">${title}</div>`);
      if (sub || editing) el("sub", `<div class="sub">${sub || "Subtitle"}</div>`);
      if (tx.intro || editing) el("msg", `<div class="msg">${esc(tx.intro || "Message")}</div>`);
      if (soc) el("socials", `<div class="socials${socDir}">${soc}</div>`);
    } else if (scene === "starting" || scene === "brb") {
      const big = esc(scene === "brb" ? tx.brb || "Be right back" : tx.starting || "Starting soon");
      el("brand", `<div class="corner-brand"><img class="logo" src="${esc(logoUrl())}" alt=""><div><div class="t">${title}</div>` +
          (sub ? `<div class="s">${sub}</div>` : "") + "</div></div>");
      el("headline", `<div class="headline">${big}</div>`); add("game", frameHtml(game, "game"));
      el("count", '<div class="count" id="count"></div>');
      if (soc) el("socials", `<div class="socials${socDir}">${soc}</div>`);
    } else if (scene === "outro") {
      el("logo", logo); el("headline", `<div class="title">${esc(tx.outro || "Thanks for watching")}</div>`);
      if (soc) el("socials", `<div class="socials big${socDir}">${soc}</div>`);
    } else { // live
      el("bug", `<div class="bug"><img class="logo" src="${esc(logoUrl())}" alt=""><span class="t">${title}</span>` +
        `<span class="live"><i></i>${esc(tx.live_tag || "LIVE")}</span></div>`);
    }
    for (const ct of ((state.custom || {})[scene] || [])) {  // free text and LTH overlays the streamer added
      if (ct.w) {  // an LTH overlay (Relative, Standings...): the app draws it, the page shows it in its box
        const r = wBox(ct), hid = isHidden(ct.id, false);
        if (hid && !editing) continue;
        add(ct.id, `<div class="el wbox${hid ? " hid" : ""}" data-el="${esc(ct.id)}" style="left:${r[0]}px;top:${r[1]}px;width:${r[2]}px;height:${r[3]}px;${styleVars(ct.id)}">` +
          `<iframe class="wf" src="${BASE}/../w/${encodeURIComponent(ct.w)}?fit=w${DEMO ? "&demo=1" : ""}" data-lw="${Math.round(+ct.lw || 0)}" scrolling="no" tabindex="-1"></iframe></div>`);
        continue;
      }
      if (!DEF[scene][ct.id]) DEF[scene][ct.id] = [960, 540, .5];
      el(ct.id, `<div class="ctext">${esc(ct.text || "Text")}</div>`);
    }
    el("goal", goalHtml()); add("cam", camHtml);
    if (scene !== "intro") add("bar", barHtml());
    // chat: the app's Stream chat widget (like the other LTH overlays). A Streamlabs Chat Box link is its own
    // OBS source ("LTH Chat") placed on this box, so here it is only a placeholder to move around in the Studio.
    const chr = chatRect();
    const slChat = slWidget((state.streamlabs || {}).chat_url, "chat-box");
    if (chr && (!slChat || editing)) {
      const inner = slChat ? '<div class="ph">STREAMLABS CHAT</div>'
        : APP ? `<iframe class="chatf" src="${BASE}/../w/chat?fit=1${DEMO ? "&demo=1" : ""}" scrolling="no"></iframe>`
        : '<div class="chatdemo">' + [["alex_r", "gg, that save"], ["mika", "what tyre pressures?"], ["jonas_k", "P3 incoming"], ["sam", "LET'S GO"]]
          .map(([n, m]) => `<p><b>${esc(n)}</b> ${esc(m)}</p>`).join("") + "</div>";
      add("chat", `<div class="el chatbox${isHidden("chat", true) ? " hid" : ""}" data-el="chat" style="left:${chr[0]}px;top:${chr[1]}px;width:${chr[2]}px;height:${chr[3]}px;${styleVars("chat")}">${inner}</div>`);
    }
    // Streamlabs alerts are not drawn here: OBS shows them as their own source "LTH Alerts" on top
    if (render(parts)) {
      wake();
      if (editing) drawSelection();
    }
    holes = [cam, game].filter(Boolean);
    holeRound = th.frame === "round" || th.frame === "neon" ? 14 : 0;
    setIdea(th, pal);
    syncMedia();
    tickCount();
    syncCamera(!!cam);
  }
  let holes = [], holeRound = 0;
  function tickCount() {
    const el = ui.querySelector("#count");
    if (!el) return;
    const t = countdownText();
    el.textContent = t;
    el.parentNode.style.display = t ? "" : "none";
  }
  setInterval(tickCount, 250);

  // ------------------------------------------------------------------ camera captured by the page itself
  // (OBS needs to be started with --enable-media-stream; the app's "Start OBS" button does that)
  let camVideo = null, camStream = null, camDev = null, camErr = "", camBusy = false;  // camDev: "id|name" asked for
  function camVideoEl() {
    if (!camVideo) {
      camVideo = document.createElement("video");
      camVideo.className = "camv"; camVideo.autoplay = true; camVideo.muted = true; camVideo.playsInline = true;
    }
    return camVideo;
  }
  function stopCam() {
    if (camStream) for (const t of camStream.getTracks()) t.stop();
    camStream = null; camDev = null;
    if (camVideo) camVideo.srcObject = null;
  }
  function camSlotErr() { const sl = ui.querySelector(".camslot"); if (sl) sl.dataset.err = PREVIEW ? "" : camErr; }
  // Device ids differ between browsers (Chrome, the app, OBS), so the camera is found again by its name.
  function pickDevice(c) {
    const id = c.device || "", name = c.device_name || "";
    if (!id && !name) return Promise.resolve("");
    return cameras().then((list) => {
      if (id && list.some((d) => d.id === id)) return id;
      const m = name && list.find((d) => d.name === name);
      return m ? m.id : "";  // not in this browser (or no names yet): the default camera
    });
  }
  let camVisible = false, camFail = null, rePicked = "";
  function syncCamera(visible) {
    camVisible = visible;
    const c = state.camera || {};
    const want = visible && c.source === "lth" && !PREVIEW && !window.LTH_NO_CAM && !(document.hidden && !IN_OBS);
    const v = camVideoEl();
    v.style.transform = c.mirror ? "scaleX(-1)" : "";
    camSlotErr();
    if (!want) { if (camStream) stopCam(); return; }
    const key = (c.device || "") + "|" + (c.device_name || "");
    if (camStream && camDev === key) return;
    if (camBusy) return;
    if (camFail && camFail.key === key && Date.now() - camFail.t < 5000) return;  // don't hammer a busy camera on every redraw
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setCamErr(IN_OBS ? "OBS was started without camera access. Press Start OBS in LTH Overlays" : "This browser can't use the camera");
      return;
    }
    camBusy = true;
    stopCam();
    pickDevice(c).then((dev) => navigator.mediaDevices.getUserMedia({audio: false, video: {deviceId: dev ? {exact: dev} : undefined,
      width: {ideal: 1920}, height: {ideal: 1080}, frameRate: {ideal: 30}}}))
      .then((s) => {
        if (!camVisible || (document.hidden && !IN_OBS)) { s.getTracks().forEach((t) => t.stop()); return; }  // no longer wanted
        for (const tr of s.getVideoTracks()) tr.addEventListener("ended", () => { if (camStream === s) { stopCam(); syncCamera(camVisible); } });
        camStream = s; camDev = key; v.srcObject = s; v.play().catch(() => {});
        camErr = ""; camFail = null; camSlotErr(); reportCameras();
        // first run: names appear only after the camera is allowed - the saved camera may be another one
        const want2 = c.device || c.device_name ? pickDevice(c) : Promise.resolve(null);
        want2.then((d) => {
          const now = (s.getVideoTracks()[0] || {getSettings: () => ({})}).getSettings().deviceId;
          if (d && now && d !== now && camStream === s && rePicked !== key) { rePicked = key; stopCam(); syncCamera(camVisible); }
        });
      })
      .catch((e) => {
        const n = e && e.name;
        camFail = {key, t: Date.now()};
        setCamErr(n === "NotAllowedError" || n === "SecurityError"
          ? (IN_OBS ? "OBS was started without camera access. Press Start OBS in LTH Overlays" : "Camera access was blocked")
          : n === "NotReadableError" || n === "AbortError" ? "The camera is used by another app"
            : n === "NotFoundError" || n === "OverconstrainedError" ? "Camera not found" : "The camera didn't start (" + (n || "error") + ")");
      })
      .finally(() => { camBusy = false; camSlotErr(); });
  }
  function setCamErr(t) {
    const changed = t !== camErr;
    camErr = t;
    camSlotErr();
    if (changed) reportCameras();
  }
  document.addEventListener("visibilitychange", () => { if (!IN_OBS) { if (document.hidden) stopCam(); else syncCamera(camVisible); } });
  function cameras() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return Promise.resolve([]);
    return navigator.mediaDevices.enumerateDevices()
      .then((ds) => ds.filter((d) => d.kind === "videoinput").map((d) => ({id: d.deviceId, name: d.label || ""})))
      .catch(() => []);
  }
  function reportCameras() {  // the app shows the list and any camera problem (from OBS) in the Stream tab
    if (DEMO || PREVIEW || !APP) return;
    cameras().then((list) => fetch(`${BASE}/devices`, {method: "POST", headers: {"Content-Type": "application/json", "X-LTH-Studio": "1"},
      body: JSON.stringify({cameras: list, error: camErr, obs: IN_OBS})}).catch(() => {}));
  }

  // ------------------------------------------------------------------ background animations
  let idea = null, ideaKey = "", base = null, basePal = null;  // base: gradient under the 2D themes, made when first drawn
  function offscreen(w, h) { const c = document.createElement("canvas"); c.width = w; c.height = h; return c; }
  function makeBase(pal) {
    const c = offscreen(W, H), g = c.getContext("2d");
    const lg = g.createLinearGradient(0, 0, W * 0.4, H);
    lg.addColorStop(0, pal.bg2); lg.addColorStop(1, pal.bg);
    g.fillStyle = lg; g.fillRect(0, 0, W, H);
    const rg = g.createRadialGradient(W * 0.5, H * 0.45, 100, W * 0.5, H * 0.5, W * 0.75);
    rg.addColorStop(0, "rgba(0,0,0,0)"); rg.addColorStop(1, "rgba(0,0,0,0.55)");
    g.fillStyle = rg; g.fillRect(0, 0, W, H);
    // fine grain so gradients do not band on stream
    const r = rng(7), img = g.getImageData(0, 0, W, H), d = img.data;
    for (let i = 0; i < d.length; i += 4) { const n = (r() - 0.5) * 6; d[i] += n; d[i + 1] += n; d[i + 2] += n; }
    g.putImageData(img, 0, 0);
    return c;
  }
  let ideaBase = "", ideaTimer = 0, ideaRebuild = false;
  function setIdea(th, pal) {
    const md = mediaOf(scene);
    const baseKey = th.id + "|" + scene + "|" + (md ? "media" : "");
    const key = baseKey + "|" + JSON.stringify(pal);
    if (key === ideaKey) return;
    // only colours changed (e.g. dragging a colour picker): rebuild once the picker settles
    if (baseKey === ideaBase && !ideaRebuild) {
      clearTimeout(ideaTimer);
      ideaTimer = setTimeout(() => { ideaTimer = 0; ideaRebuild = true; build(); }, 300);
      return;
    }
    ideaRebuild = false;
    clearTimeout(ideaTimer); ideaTimer = 0;
    ideaKey = key; ideaBase = baseKey;
    wake();
    if (idea && idea.dispose) { try { idea.dispose(); } catch (e) { /* ignore */ } }
    base = null; basePal = pal;
    if (md) { idea = null; return; }  // the streamer's own image / video replaces the animation
    const mk = IDEAS[th.idea] || IDEAS.glow;
    idea = scene === "live" ? LIVE_ACCENT(pal) : mk(pal, rng(th.id.length * 97 + 13));
  }

  // ------------------------------------------------------------------ the streamer's own intro / outro media
  function mediaOf(sc) {
    const m = (state.media || {})[sc];
    return m && m.file ? m : null;
  }
  let mediaEl = null, mediaSrc = "";
  function syncMedia() {
    const m = mediaOf(scene);
    const src = m ? ((window.LTH_MEDIA || {})[scene] || `${BASE}/media/${scene}?v=${encodeURIComponent(m.file)}`) : "";
    const kind = m ? (m.kind === "video" ? "video" : "img") : "";
    if (!m) {
      if (mediaEl) { if (mediaEl.pause) mediaEl.pause(); mediaEl.remove(); mediaEl = null; mediaSrc = ""; }
      ui.style.display = "";
      return;
    }
    if (!mediaEl || mediaEl.tagName.toLowerCase() !== kind || mediaSrc !== src) {
      if (mediaEl) { if (mediaEl.pause) mediaEl.pause(); mediaEl.remove(); }
      mediaEl = document.createElement(kind);
      mediaEl.className = "media";
      if (kind === "video") { mediaEl.autoplay = true; mediaEl.playsInline = true; }
      mediaEl.src = src; mediaSrc = src;
      root.insertBefore(mediaEl, root.firstChild);
      maskKey = "";
    }
    mediaEl.style.objectFit = m.fit === "contain" ? "contain" : "cover";
    if (kind === "video") {
      mediaEl.loop = m.loop !== false;
      mediaEl.muted = m.sound === false || editing;
      mediaEl.volume = Math.max(0, Math.min(1, m.volume != null ? +m.volume : 1));
      if (mediaEl.paused) mediaEl.play().catch(() => { mediaEl.muted = true; mediaEl.play().catch(() => {}); });
    }
    ui.style.display = m.graphics === false && !editing ? "none" : "";
    setMask(mediaEl);
  }

  const TAU = Math.PI * 2;
  let TRACKS = window.LTH_TRACKS || null;
  function tracks(cb) {
    if (TRACKS) return cb(TRACKS);
    fetch(`${BASE}/assets/tracks/index.json`).then((r) => r.json()).then((idx) =>
      Promise.all(idx.map((t) => fetch(`${BASE}/assets/tracks/${t.key}.json`).then((r) => r.json()))))
      .then((all) => { TRACKS = all; cb(all); }).catch(() => {});
  }
  function noise1(x) { return Math.sin(x) * 0.5 + Math.sin(x * 2.3 + 1.7) * 0.3 + Math.sin(x * 5.1 + 0.3) * 0.2; }

  let maskKey = "";
  function setMask(el) {  // see-through camera / game holes on a DOM layer
    const key = JSON.stringify(holes) + holeRound;
    if (key === maskKey) return;
    maskKey = key;
    const rr = (x, y, w, h, q) => q ? `M${x + q} ${y}H${x + w - q}A${q} ${q} 0 0 1 ${x + w} ${y + q}V${y + h - q}A${q} ${q} 0 0 1 ${x + w - q} ${y + h}H${x + q}A${q} ${q} 0 0 1 ${x} ${y + h - q}V${y + q}A${q} ${q} 0 0 1 ${x + q} ${y}Z`
      : `M${x} ${y}H${x + w}V${y + h}H${x}Z`;
    const d = `M0 0H${W}V${H}H0Z` + holes.map((r) => rr(r[0], r[1], r[2], r[3], holeRound)).join("");
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}"><path fill-rule="evenodd" fill="#fff" d="${d}"/></svg>`;
    const url = `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
    el.style.webkitMaskImage = url; el.style.maskImage = url;
    el.style.webkitMaskSize = "100% 100%"; el.style.maskSize = "100% 100%";
  }
  let lib3d = null;
  function load3d() {
    if (lib3d) return lib3d;
    const add = (src) => new Promise((ok, bad) => {
      const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = bad; document.head.appendChild(s);
    });
    lib3d = (window.LTH3 ? Promise.resolve() : add(`${BASE}/assets/lth3d.js`))
      .then(() => (window.LTH_SCENE3D ? null : add(`${BASE}/assets/scene3d.js`)));
    lib3d.catch(() => { lib3d = null; });
    return lib3d;
  }
  // WebGL backgrounds (three.js, loaded on demand). The WebGL canvas sits under the 2D canvas and the camera / game
  // holes are cut with a CSS mask. Without WebGL the theme falls back to a 2D idea.
  function glIdea(builder, extra, withTrack, fallbackIdea) {
    return (pal, r) => {
      let inst = null, failed = false, fallback = null, gone = false, name = "";
      const start = (tr) => load3d().then(() => {
        if (gone) return;
        try {
          const shift = scene === "starting" || scene === "brb" ? [560, -170] : [0, 0];
          const o = Object.assign({pal, rng: r, width: W, height: H, shift, track: tr, logo: logoUrl(), title: state.brand.title}, extra);
          inst = window.LTH_SCENE3D[builder](o);
          name = withTrack && tr ? tr.name || "" : "";
        } catch (e) { failed = true; }
      }).catch(() => { failed = true; });
      if (withTrack) tracks((all) => start(all[Math.floor(r() * all.length)])); else start(null);
      const draw = (c, t, dt) => {
        if (failed) { draw.layer = false; fallback = fallback || IDEAS[fallbackIdea || "glow"](pal, r); return fallback(c, t, dt); }
        if (!inst) return;
        if (!inst.canvas.parentNode) { inst.canvas.className = "gl"; root.insertBefore(inst.canvas, canvas); maskKey = ""; }
        setMask(inst.canvas);
        const f = inst.render(t, dt);
        if (scene === "intro" || scene === "outro") {  // keep the centre text readable
          const v = c.createRadialGradient(W / 2, H / 2, 80, W / 2, H / 2, 820);
          v.addColorStop(0, rgba(pal.bg, builder === "shader" ? 0.35 : 0.62)); v.addColorStop(1, rgba(pal.bg, 0));
          c.fillStyle = v; c.fillRect(0, 0, W, H);
        }
        if (f < 1) { c.fillStyle = `rgba(0,0,0,${(1 - f).toFixed(3)})`; c.fillRect(0, 0, W, H); }
        if (name && scene !== "intro") {
          c.font = `600 22px ${root.style.getPropertyValue("--disp") || "sans-serif"}`; c.textAlign = "right";
          c.fillStyle = rgba(pal.fg, 0.55); c.fillText(name.toUpperCase(), W - 60, 72);
        }
      };
      draw.layer = true;
      draw.ready = () => !!inst || failed;
      draw.dispose = () => { gone = true; if (inst) { inst.canvas.remove(); inst.dispose(); } inst = null; };
      return draw;
    };
  }
  // ------------------------------------------------------------------ shared helpers for the 2D themes
  const dispFont = () => root.style.getPropertyValue("--disp") || "sans-serif";
  // a car that drives laps of straights and corners: speed, gear, rpm (with needle inertia), throttle, brake
  function makeSim() {
    const PER = [0, 8600 / 72, 8600 / 108, 8600 / 146, 8600 / 186, 8600 / 228, 8600 / 272];
    const LAP = [["acc", 248], ["brk", 96], ["hold", 1.3], ["acc", 186], ["brk", 128], ["hold", 0.9],
                 ["acc", 266], ["brk", 74], ["hold", 1.6], ["acc", 214], ["brk", 152], ["hold", 0.7]];
    const s = {v: 110, g: 3, rpm: 4800, shown: 4800, vel: 0, step: 0, hold: 0, cut: 0, blip: 0, thr: 1, brk: 0,
               dist: 0, lapT: 0, lap: 1, best: 0, last: 0, delta: 0, steer: 0};
    const LAPLEN = 4200;
    s.tick = (dt) => {
      const [kind, arg] = LAP[s.step];
      let target;
      if (kind === "acc") {
        if (s.cut > 0) s.cut -= dt; else s.v += dt * 38 * (1 - s.v / 300) * (0.55 + 0.45 * Math.min(1, s.v * PER[s.g] / 6500));
        if (s.v * PER[s.g] > 8250 && s.g < 6 && s.cut <= 0) { s.g++; s.cut = 0.07; }
        if (s.v >= arg) s.step = (s.step + 1) % LAP.length;
        s.thr += ((s.cut > 0 ? 0 : 1) - s.thr) * Math.min(1, dt * 25); s.brk += (0 - s.brk) * Math.min(1, dt * 20);
        s.steer += (0 - s.steer) * Math.min(1, dt * 4);
      } else if (kind === "brk") {
        s.v -= dt * 85;
        if (s.g > 1 && s.v * PER[s.g - 1] < 7600 && s.blip <= 0) { s.g--; s.blip = 0.12; }
        if (s.v <= arg) { s.v = arg; s.step = (s.step + 1) % LAP.length; s.hold = 0; }
        s.thr += (0 - s.thr) * Math.min(1, dt * 25); s.brk += (0.95 - s.brk) * Math.min(1, dt * 18);
        s.steer += (0.35 * Math.sign(Math.sin(s.step * 1.7)) - s.steer) * Math.min(1, dt * 3);
      } else {
        s.hold += dt; s.v += dt * 4;
        if (s.hold >= arg) s.step = (s.step + 1) % LAP.length;
        s.thr += (0.4 - s.thr) * Math.min(1, dt * 10); s.brk += (0 - s.brk) * Math.min(1, dt * 20);
        s.steer += (0.9 * Math.sign(Math.sin(s.step * 1.7)) - s.steer) * Math.min(1, dt * 5);
      }
      target = s.v * PER[s.g];
      if (s.blip > 0) { s.blip -= dt; target += 900 * Math.sin(Math.PI * Math.max(0, s.blip) / 0.12); }
      s.rpm = Math.min(9000, Math.max(900, target));
      const k = 260, d = 2 * Math.sqrt(k);
      s.vel += (k * (s.rpm - s.shown) - d * s.vel) * dt; s.shown += s.vel * dt;
      s.dist += s.v / 3.6 * dt; s.lapT += dt;
      if (s.dist >= LAPLEN) { s.dist -= LAPLEN; s.last = s.lapT; s.best = s.best ? Math.min(s.best, s.lapT) : s.lapT; s.lapT = 0; s.lap++; }
      const ref = s.best || 95;
      s.delta = s.lapT - ref * (s.dist / LAPLEN);
    };
    s.run = (dt) => { for (let i = 0; i < 4; i++) s.tick(dt / 4); };
    s.pct = () => s.dist / LAPLEN;
    for (let i = 0; i < 600; i++) s.tick(1 / 30);  // start mid-lap
    return s;
  }
  const lapTime = (t) => { if (!t) return "-:--.---"; const m = Math.floor(t / 60), s = t - m * 60; return `${m}:${s.toFixed(3).padStart(6, "0")}`; };
  // GT car side profile (metres, nose at +x), drawn into a 2D context
  const CAR_PROF = [[2.32, 0.16], [2.36, 0.3], [2.1, 0.5], [1.3, 0.66], [0.55, 0.74], [-0.05, 1.12], [-0.95, 1.14],
                    [-1.75, 0.92], [-2.3, 0.88], [-2.34, 0.55], [-2.25, 0.2]];
  function carPath(g, x, y, len, dir) {  // x, y = ground point under the car's middle, len = px for 4.7 m
    const k = len / 4.7, d = dir || 1;
    g.beginPath();
    CAR_PROF.forEach(([px, py], i) => { const X = x + px * k * d, Y = y - py * k; i ? g.lineTo(X, Y) : g.moveTo(X, Y); });
    g.closePath();
    return k;
  }
  // thermal palette (iron): 0..1 -> rgb
  const IRON = (() => {
    const stops = [[0, [0, 0, 8]], [0.18, [32, 0, 96]], [0.36, [140, 0, 140]], [0.55, [230, 40, 40]], [0.72, [255, 140, 0]], [0.88, [255, 225, 60]], [1, [255, 255, 240]]];
    const lut = new Uint8Array(256 * 3);
    for (let i = 0; i < 256; i++) {
      const v = i / 255; let a = 0;
      while (a < stops.length - 2 && v > stops[a + 1][0]) a++;
      const [v0, c0] = stops[a], [v1, c1] = stops[a + 1], f = (v - v0) / (v1 - v0);
      for (let k = 0; k < 3; k++) lut[i * 3 + k] = Math.round(c0[k] + (c1[k] - c0[k]) * f);
    }
    return lut;
  })();
  // sample timing data for the broadcast / lap chart themes (fictional codes)
  const CODES = ["ME", "SYM", "KAU", "VIL", "PAN", "SIA", "KLA", "ALY", "UTE", "MAR", "JON", "BIR"];
  const IDEAS = {
    trackmap(pal, r) {
      let list = null, layer = null, cur = -1, path = null, since = 0;
      tracks((all) => { list = all.slice().sort(() => r() - 0.5); });
      const cars = Array.from({length: 7}, (_, i) => ({p: r(), v: 0.018 + r() * 0.006, c: i === 0 ? pal.accent : i < 3 ? pal.accent2 : pal.dim, trail: []}));
      function prep(t) {
        const pts = t.pts, sc = H * 0.86;
        const ox = W * 0.5 - sc / 2, oy = H * 0.5 - sc / 2;
        path = pts.map(([x, y]) => [ox + x * sc, oy + y * sc]);
        layer = offscreen(W, H);
        const g = layer.getContext("2d");
        g.lineJoin = "round"; g.lineCap = "round";
        const line = () => { g.beginPath(); path.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath(); };
        g.strokeStyle = rgba(pal.accent, 0.08); g.lineWidth = 46; line(); g.stroke();
        g.strokeStyle = rgba(pal.accent, 0.16); g.lineWidth = 20; line(); g.stroke();
        g.strokeStyle = rgba(pal.fg, 0.55); g.lineWidth = 5; line(); g.stroke();
        g.font = `600 22px ${getComputedStyle(root).getPropertyValue("--disp")}`;
        g.fillStyle = rgba(pal.fg, 0.35); g.textAlign = "right";
        g.fillText(t.name.toUpperCase(), W - 60, 70);
      }
      return (c, t) => {
        if (list && (cur < 0 || t - since > 30)) { cur = (cur + 1) % list.length; prep(list[cur]); since = t; }
        if (!layer) return;
        const fade = Math.min(1, (t - since) / 1.2, (since + 30 - t) / 1.2);
        c.globalAlpha = Math.max(0, fade); c.drawImage(layer, 0, 0);
        const n = path.length;
        for (const car of cars) {
          car.p = (car.p + car.v / 30) % 1;
          const f = car.p * n, i = Math.floor(f), k = f - i;
          const a = path[i % n], b = path[(i + 1) % n];
          const x = a[0] + (b[0] - a[0]) * k, y = a[1] + (b[1] - a[1]) * k;
          car.trail.push([x, y]); if (car.trail.length > 16) car.trail.shift();
          c.strokeStyle = rgba(car.c, 0.5); c.lineWidth = 4; c.beginPath();
          car.trail.forEach(([tx, ty], j) => (j ? c.lineTo(tx, ty) : c.moveTo(tx, ty))); c.stroke();
          c.fillStyle = car.c; c.beginPath(); c.arc(x, y, 7, 0, TAU); c.fill();
        }
        c.globalAlpha = 1;
      };
    },
    checkered(pal) {
      const s = 64, nx = Math.ceil(W / s) + 1, ny = Math.ceil(H / s) + 1;
      return (c, t) => {
        for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) {
          if ((i + j) % 2) continue;
          const w = Math.sin(i * 0.33 - t * 1.6) * Math.cos(j * 0.25 + t * 0.9);
          const yo = w * 10;
          c.fillStyle = rgba(pal.fg, 0.05 + 0.07 * (w + 1));
          c.fillRect(i * s, j * s + yo, s, s);
        }
        const g = c.createLinearGradient(0, 0, W, 0);
        g.addColorStop(0, rgba(pal.accent, 0)); g.addColorStop(0.5, rgba(pal.accent, 0.09)); g.addColorStop(1, rgba(pal.accent, 0));
        c.fillStyle = g; c.fillRect(0, 0, W, H);
      };
    },
    telemetry(pal) {
      const grid = offscreen(W, H), g = grid.getContext("2d");
      g.strokeStyle = rgba(pal.fg, 0.06); g.lineWidth = 1;
      for (let x = 0; x < W; x += 60) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke(); }
      for (let y = 0; y < H; y += 60) { g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); }
      const ch = [[pal.accent, 0.23, 0.17, 1.0], ["#ff3b3b", 0.5, 0.13, 1.7], [pal.accent2, 0.78, 0.12, 0.6]];
      return (c, t) => {
        c.drawImage(grid, 0, 0);
        for (const [col, yc, amp, sp] of ch) {
          c.strokeStyle = rgba(col, 0.75); c.lineWidth = 3; c.beginPath();
          for (let x = 0; x <= W; x += 8) {
            const u = (x / W) * 9 + t * sp;
            let v = noise1(u); if (col === "#ff3b3b") v = Math.max(0, v - 0.35) * 2.2 - 0.6;
            const y = H * yc - v * H * amp;
            x ? c.lineTo(x, y) : c.moveTo(x, y);
          }
          c.stroke();
        }
      };
    },
    tacho(pal) {
      // A real rev counter: a simulated car drives a loop of straights and corners. RPM follows the gears
      // (upshift drops, downshift blips), the needle has inertia, shift lights work like a GT3 wheel.
      const disp = () => (root.style.getPropertyValue("--disp") || "sans-serif");
      const cx = W / 2, cy = H * 1.06, R = H * 0.9, a0 = Math.PI * 1.06, a1 = Math.PI * 1.94, MAX = 9000, RED = 7800;
      const ang = (rpm) => a0 + (a1 - a0) * Math.min(1, Math.max(0, rpm / MAX));
      const pt = (a, rr) => [cx + Math.cos(a) * rr, cy + Math.sin(a) * rr];
      // ---- static dial (bezel, face, ticks) and its lit copy
      function dial(lit) {
        const c = offscreen(W, H), g = c.getContext("2d");
        if (!lit) {
          // brushed face: dark radial with fine concentric rings
          const fg = g.createRadialGradient(cx, cy, R * 0.2, cx, cy, R);
          fg.addColorStop(0, rgba(pal.bg2, 0.9)); fg.addColorStop(0.85, rgba(pal.bg, 0.95)); fg.addColorStop(1, rgba("#000000", 0.9));
          g.fillStyle = fg; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill();
          g.lineWidth = 1;
          for (let rr = R * 0.25; rr < R; rr += 3) { g.strokeStyle = rgba(pal.fg, 0.012 + 0.012 * Math.sin(rr * 0.7)); g.beginPath(); g.arc(cx, cy, rr, Math.PI, TAU); g.stroke(); }
          // chrome bezel
          const bz = g.createLinearGradient(0, cy - R - 30, 0, cy - R * 0.2);
          bz.addColorStop(0, "#f4f6f8"); bz.addColorStop(0.18, "#6d7379"); bz.addColorStop(0.35, "#d9dde1");
          bz.addColorStop(0.6, "#3c4146"); bz.addColorStop(1, "#9aa1a8");
          g.strokeStyle = bz; g.lineWidth = 22; g.beginPath(); g.arc(cx, cy, R + 11, Math.PI, TAU); g.stroke();
          g.strokeStyle = "rgba(0,0,0,0.75)"; g.lineWidth = 4; g.beginPath(); g.arc(cx, cy, R - 1, Math.PI, TAU); g.stroke();
          g.strokeStyle = "rgba(255,255,255,0.35)"; g.lineWidth = 1.5; g.beginPath(); g.arc(cx, cy, R + 22, Math.PI, TAU); g.stroke();
          // redline band
          g.strokeStyle = rgba(pal.accent, 0.55); g.lineWidth = 26;
          g.beginPath(); g.arc(cx, cy, R - 30, ang(RED), ang(MAX)); g.stroke();
        }
        for (let i = 0; i <= 90; i++) {
          const rpm = i * 100, a = ang(rpm), big = i % 10 === 0, mid = i % 5 === 0;
          const len = big ? 64 : mid ? 40 : 22, red = rpm >= RED;
          if (lit) {
            g.strokeStyle = red ? pal.accent : pal.accent2; g.shadowColor = red ? pal.accent : pal.accent2; g.shadowBlur = 18;
          } else {
            g.strokeStyle = rgba(red ? pal.accent : pal.fg, big ? 0.55 : mid ? 0.35 : 0.2); g.shadowBlur = 0;
          }
          g.lineWidth = big ? 7 : mid ? 4.5 : 3; g.lineCap = "butt";
          const [x0, y0] = pt(a, R - 18 - len), [x1, y1] = pt(a, R - 18);
          g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke();
          if (big) {
            const [tx, ty] = pt(a, R - 130);
            g.font = `700 54px ${disp()}`; g.textAlign = "center"; g.textBaseline = "middle";
            g.fillStyle = lit ? (red ? pal.accent : pal.fg) : rgba(red ? pal.accent : pal.fg, 0.42);
            g.fillText(String(rpm / 1000), tx, ty);
          }
        }
        if (!lit) {
          const [lx, ly] = pt(ang(1500), R - 215);
          g.font = `600 22px ${disp()}`; g.fillStyle = rgba(pal.fg, 0.3); g.textAlign = "center"; g.fillText("RPM x1000", lx, ly);
        }
        return c;
      }
      let off = null, on = null;
      const make = () => { off = dial(false); on = dial(true); };
      make(); setTimeout(make, 1200);  // again once the theme font has loaded
      // ---- shift light sprites
      function led(col, lit) {
        const c = offscreen(64, 64), g = c.getContext("2d");
        if (lit) { const gl = g.createRadialGradient(32, 32, 0, 32, 32, 32); gl.addColorStop(0, rgba(col, 0.9)); gl.addColorStop(0.45, rgba(col, 0.35)); gl.addColorStop(1, rgba(col, 0)); g.fillStyle = gl; g.fillRect(0, 0, 64, 64); }
        const d = g.createRadialGradient(28, 26, 1, 32, 32, 13);
        if (lit) { d.addColorStop(0, "#ffffff"); d.addColorStop(0.35, col); d.addColorStop(1, rgba(col, 0.8)); }
        else { d.addColorStop(0, "#3a3d42"); d.addColorStop(1, "#111316"); }
        g.fillStyle = d; g.beginPath(); g.arc(32, 32, 13, 0, TAU); g.fill();
        g.strokeStyle = "rgba(0,0,0,0.8)"; g.lineWidth = 2; g.stroke();
        return c;
      }
      const LED_COLS = ["#22e06b", "#22e06b", "#22e06b", "#22e06b", "#22e06b", "#ffd21f", "#ffd21f", "#ffd21f", "#ffd21f", "#ffd21f", "#ff2a2a", "#ff2a2a", "#ff2a2a", "#ff2a2a", "#ff2a2a"];
      const ledOff = led("#000000", false), ledOn = {}, ledBlue = led("#3d7dff", true);
      for (const col of new Set(LED_COLS)) ledOn[col] = led(col, true);
      // ---- car simulation
      const PER_KMH = [0, 8600 / 72, 8600 / 108, 8600 / 146, 8600 / 186, 8600 / 228, 8600 / 272];
      const LAP = [["acc", 248], ["brk", 96], ["hold", 1.3], ["acc", 186], ["brk", 128], ["hold", 0.9],
                   ["acc", 266], ["brk", 74], ["hold", 1.6], ["acc", 214], ["brk", 152], ["hold", 0.7]];
      const s = {v: 110, g: 3, rpm: 4800, shown: 4800, vel: 0, step: 0, tHold: 0, cut: 0, blip: 0};
      function sim(dt) {
        const [kind, arg] = LAP[s.step];
        let target = s.v * PER_KMH[s.g];
        if (kind === "acc") {
          if (s.cut > 0) s.cut -= dt;
          else s.v += dt * 38 * (1 - s.v / 300) * (0.55 + 0.45 * Math.min(1, target / 6500));
          if (target > 8250 && s.g < 6 && s.cut <= 0) { s.g++; s.cut = 0.07; }
          if (s.v >= arg) { s.step = (s.step + 1) % LAP.length; }
        } else if (kind === "brk") {
          s.v -= dt * 85;
          if (s.g > 1 && s.v * PER_KMH[s.g - 1] < 7600 && s.blip <= 0) { s.g--; s.blip = 0.12; }
          if (s.v <= arg) { s.v = arg; s.step = (s.step + 1) % LAP.length; s.tHold = 0; }
        } else {
          s.tHold += dt; s.v += dt * 4;
          if (s.tHold >= arg) s.step = (s.step + 1) % LAP.length;
        }
        target = s.v * PER_KMH[s.g];
        if (s.blip > 0) { s.blip -= dt; target += 900 * Math.sin(Math.PI * Math.max(0, s.blip) / 0.12); }
        if (LAP[s.step][0] === "hold") target += Math.sin(performance.now() / 90) * 40;
        s.rpm = Math.min(MAX, Math.max(900, target));
        // needle with inertia (critically damped spring)
        const k = 260, d = 2 * Math.sqrt(k);
        s.vel += (k * (s.rpm - s.shown) - d * s.vel) * dt; s.shown += s.vel * dt;
      }
      return (c, t, dt) => {
        for (let i = 0; i < 4; i++) sim(dt / 4);
        c.drawImage(off, 0, 0);
        // lit sweep up to the needle
        const a = ang(s.shown);
        c.save(); c.beginPath(); c.moveTo(cx, cy); c.arc(cx, cy, R + 40, a0 - 0.02, a); c.closePath(); c.clip();
        c.globalAlpha = 0.95; c.drawImage(on, 0, 0); c.restore();
        // needle
        const [nx, ny] = pt(a, R - 24), px = -Math.sin(a), py = Math.cos(a);
        c.save(); c.shadowColor = pal.accent; c.shadowBlur = 30;
        const ng = c.createLinearGradient(cx, cy, nx, ny); ng.addColorStop(0, rgba(pal.accent, 0.2)); ng.addColorStop(1, pal.accent);
        c.fillStyle = ng; c.beginPath();
        c.moveTo(cx + px * 16, cy + py * 16); c.lineTo(nx + px * 2.5, ny + py * 2.5); c.lineTo(nx - px * 2.5, ny - py * 2.5); c.lineTo(cx - px * 16, cy - py * 16);
        c.closePath(); c.fill(); c.restore();
        // shift lights
        const n = LED_COLS.length, x0 = W / 2 - (n - 1) * 26, flash = s.rpm > 8250;
        const lit = Math.floor(Math.max(0, (s.rpm - 6600) / (8250 - 6600)) * n);
        for (let i = 0; i < n; i++) {
          const spr = flash ? ((t * 8) % 2 < 1 ? ledBlue : ledOff) : i < lit ? ledOn[LED_COLS[i]] : ledOff;
          c.drawImage(spr, x0 + i * 52 - 32, 60 - 32);
        }
        // digital readout: gear, speed, rpm (left side)
        const f = disp(), side = scene === "starting" || scene === "brb", X = side ? 300 : W / 2 - 60, Y = side ? 880 : 985;
        c.textAlign = "center"; c.textBaseline = "alphabetic";
        c.fillStyle = rgba(pal.fg, 0.35); c.font = `600 22px ${f}`; c.fillText("GEAR", X, Y - 150);
        c.save(); c.shadowColor = pal.accent; c.shadowBlur = 24; c.fillStyle = pal.fg; c.font = `700 170px ${f}`;
        c.fillText(String(s.g), X, Y); c.restore();
        c.textAlign = "left"; c.fillStyle = pal.fg; c.font = `700 64px ${f}`;
        c.fillText(String(Math.round(s.v)), X + 80, Y - 70);
        c.fillStyle = rgba(pal.fg, 0.4); c.font = `600 22px ${f}`; c.fillText("KM/H", X + 82, Y - 40);
        c.fillStyle = s.rpm >= RED ? pal.accent : rgba(pal.fg, 0.8); c.font = `700 40px ${f}`;
        c.fillText(String(Math.round(s.shown / 10) * 10), X + 80, Y + 2);
        c.fillStyle = rgba(pal.fg, 0.4); c.font = `600 22px ${f}`; c.fillText("RPM", X + 82, Y + 30);
      };
    },
    synth(pal) {
      const hz = H * 0.56;
      return (c, t) => {
        const sg = c.createLinearGradient(0, hz - 380, 0, hz);
        sg.addColorStop(0, pal.accent2); sg.addColorStop(1, pal.accent);
        c.save(); c.beginPath(); c.arc(W / 2, hz, 300, Math.PI, 0); c.clip();
        c.fillStyle = sg; c.globalAlpha = 0.55; c.fillRect(W / 2 - 300, hz - 300, 600, 300);
        c.globalAlpha = 1; c.fillStyle = pal.bg;
        for (let i = 0; i < 8; i++) { const y = hz - 20 - i * 26; c.fillRect(W / 2 - 300, y, 600, 4 + i * 0.8); }
        c.restore();
        c.strokeStyle = rgba(pal.accent, 0.55); c.lineWidth = 2;
        for (let i = -24; i <= 24; i++) { c.beginPath(); c.moveTo(W / 2 + i * 18, hz); c.lineTo(W / 2 + i * 220, H); c.stroke(); }
        const sp = (t * 0.6) % 1;
        for (let k = 0; k < 14; k++) {
          const z = (k + sp) / 14, y = hz + Math.pow(z, 2.2) * (H - hz);
          c.strokeStyle = rgba(pal.accent, 0.15 + 0.5 * z); c.beginPath(); c.moveTo(0, y); c.lineTo(W, y); c.stroke();
        }
      };
    },
    rain(pal, r) {
      const bok = offscreen(W, H), g = bok.getContext("2d");
      for (let i = 0; i < 60; i++) {
        const x = r() * W, y = r() * H, rad = 20 + r() * 90, col = r() < 0.5 ? pal.accent : r() < 0.5 ? pal.accent2 : "#ffb347";
        const gr = g.createRadialGradient(x, y, 0, x, y, rad); gr.addColorStop(0, rgba(col, 0.16)); gr.addColorStop(1, rgba(col, 0));
        g.fillStyle = gr; g.beginPath(); g.arc(x, y, rad, 0, TAU); g.fill();
      }
      const drops = Array.from({length: 170}, () => ({x: r() * W, y: r() * H, s: 2 + r() * 7, v: r() < 0.25 ? 40 + r() * 140 : 0}));
      const streaks = Array.from({length: 90}, () => ({x: r() * W, y: r() * H, l: 30 + r() * 60, v: 1400 + r() * 900}));
      return (c, t, dt) => {
        c.drawImage(bok, 0, 0);
        c.strokeStyle = rgba(pal.fg, 0.14); c.lineWidth = 1.5;
        for (const s of streaks) { s.y += s.v * dt; s.x -= s.v * dt * 0.15; if (s.y > H) { s.y = -s.l; s.x = r() * W; }
          c.beginPath(); c.moveTo(s.x, s.y); c.lineTo(s.x - s.l * 0.15, s.y + s.l); c.stroke(); }
        for (const d of drops) {
          d.y += d.v * dt; if (d.y > H + 10) { d.y = -10; d.x = r() * W; }
          c.fillStyle = rgba(pal.fg, 0.10); c.beginPath(); c.arc(d.x, d.y, d.s, 0, TAU); c.fill();
          c.fillStyle = rgba(pal.fg, 0.35); c.beginPath(); c.arc(d.x - d.s * 0.3, d.y - d.s * 0.35, d.s * 0.3, 0, TAU); c.fill();
        }
      };
    },
    carbon(pal) {
      const tile = offscreen(24, 24), g = tile.getContext("2d");
      g.fillStyle = "#101012"; g.fillRect(0, 0, 24, 24);
      for (let i = 0; i < 2; i++) for (let j = 0; j < 2; j++) {
        const x = i * 12, y = j * 12, gr = g.createLinearGradient(x, y, x + 12, y + 12);
        const hor = (i + j) % 2 === 0;
        gr.addColorStop(0, hor ? "#2a2b30" : "#18191c"); gr.addColorStop(1, hor ? "#16171a" : "#2c2d32");
        g.fillStyle = gr; g.fillRect(x + 1, y + 1, 10, 10);
      }
      const layer = offscreen(W, H), lg = layer.getContext("2d");
      lg.fillStyle = lg.createPattern(tile, "repeat"); lg.fillRect(0, 0, W, H);
      return (c, t) => {
        c.globalAlpha = 0.85; c.drawImage(layer, 0, 0); c.globalAlpha = 1;
        const x = ((t * 260) % (W + 1200)) - 600;
        const g2 = c.createLinearGradient(x - 300, 0, x + 300, H * 0.3);
        g2.addColorStop(0, rgba(pal.accent, 0)); g2.addColorStop(0.5, rgba(pal.accent, 0.16)); g2.addColorStop(1, rgba(pal.accent, 0));
        c.fillStyle = g2; c.fillRect(0, 0, W, H);
      };
    },
    radar(pal, r) {
      const cx = W / 2, cy = H / 2, R = W * 0.55;
      const blips = Array.from({length: 26}, () => ({a: r() * TAU, d: 120 + r() * (R - 160), hit: -9}));
      return (c, t) => {
        c.strokeStyle = rgba(pal.accent, 0.14); c.lineWidth = 2;
        for (let k = 1; k <= 7; k++) { c.beginPath(); c.arc(cx, cy, k * R / 7, 0, TAU); c.stroke(); }
        c.beginPath(); c.moveTo(cx - R, cy); c.lineTo(cx + R, cy); c.moveTo(cx, cy - R); c.lineTo(cx, cy + R); c.stroke();
        const a = (t * 0.9) % TAU;
        for (let i = 0; i < 24; i++) {
          c.fillStyle = rgba(pal.accent, 0.11 * (1 - i / 24));
          c.beginPath(); c.moveTo(cx, cy); c.arc(cx, cy, R, a - (i + 1) * 0.025, a - i * 0.025); c.closePath(); c.fill();
        }
        for (const b of blips) {
          const da = (a - b.a + TAU) % TAU; if (da < 0.05) b.hit = t;
          const age = t - b.hit; if (age > 3) continue;
          c.fillStyle = rgba(pal.accent2, 0.9 * (1 - age / 3));
          c.beginPath(); c.arc(cx + Math.cos(b.a) * b.d, cy + Math.sin(b.a) * b.d, 7, 0, TAU); c.fill();
        }
      };
    },
    flood(pal, r) {
      const towers = [0.08, 0.32, 0.68, 0.92];
      const cars = Array.from({length: 6}, (_, i) => ({x: r() * W, v: 500 + r() * 700, y: H * (0.8 + (i % 3) * 0.05), d: i % 2 ? 1 : -1}));
      return (c, t, dt) => {
        towers.forEach((p, i) => {
          const x = W * p, sw = Math.sin(t * 0.4 + i * 1.7) * 0.25;
          const g = c.createLinearGradient(x, 0, x, H);
          g.addColorStop(0, rgba(pal.accent2, 0.22)); g.addColorStop(1, rgba(pal.accent2, 0));
          c.fillStyle = g; c.beginPath(); c.moveTo(x - 20, 0); c.lineTo(x + 20, 0);
          c.lineTo(x + Math.tan(sw + 0.25) * H, H); c.lineTo(x + Math.tan(sw - 0.25) * H, H); c.closePath(); c.fill();
          c.fillStyle = pal.accent2; c.beginPath(); c.arc(x, 6, 10, 0, TAU); c.fill();
        });
        for (const car of cars) {
          car.x += car.v * car.d * dt; if (car.x > W + 200) car.x = -200; if (car.x < -200) car.x = W + 200;
          const g = c.createLinearGradient(car.x, 0, car.x + 260 * car.d, 0);
          g.addColorStop(0, rgba(pal.accent, 0.45)); g.addColorStop(1, rgba(pal.accent, 0));
          c.fillStyle = g; c.fillRect(Math.min(car.x, car.x + 260 * car.d), car.y - 3, 260, 6);
          c.fillStyle = "#ff2a2a"; c.fillRect(car.x - 8 * car.d, car.y - 2, 6, 4);
        }
      };
    },
    smoke(pal, r) {
      const spr = offscreen(256, 256), g = spr.getContext("2d");
      const gr = g.createRadialGradient(128, 128, 0, 128, 128, 128);
      gr.addColorStop(0, "rgba(255,255,255,0.35)"); gr.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = gr; g.fillRect(0, 0, 256, 256);
      const tint = offscreen(256, 256), tg = tint.getContext("2d");
      tg.drawImage(spr, 0, 0); tg.globalCompositeOperation = "source-in"; tg.fillStyle = pal.accent; tg.fillRect(0, 0, 256, 256);
      const puffs = Array.from({length: 34}, () => ({x: r() * W, y: H * (0.3 + r() * 0.8), s: 200 + r() * 500, v: 20 + r() * 60, a: r(), acc: r() < 0.3}));
      return (c, t, dt) => {
        for (const p of puffs) {
          p.x += p.v * dt; p.y -= p.v * dt * 0.25; p.s += 12 * dt; p.a -= 0.025 * dt;
          if (p.x - p.s > W || p.a <= 0) { p.x = -p.s * 0.5; p.y = H * (0.3 + r() * 0.8); p.s = 200 + r() * 300; p.a = 0.6 + r() * 0.4; }
          c.globalAlpha = Math.max(0, Math.min(1, p.a)) * 0.6;
          c.drawImage(p.acc ? tint : spr, p.x - p.s / 2, p.y - p.s / 2, p.s, p.s);
        }
        c.globalAlpha = 1;
      };
    },
    kerbs(pal, r) {
      const asph = offscreen(W, H), g = asph.getContext("2d");
      const img = g.createImageData(W, H), d = img.data, rr = rng(3);
      for (let i = 0; i < d.length; i += 4) { const v = 18 + rr() * 16; d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; }
      g.putImageData(img, 0, 0);
      return (c, t) => {
        c.globalAlpha = 0.55; c.drawImage(asph, 0, 0); c.globalAlpha = 1;
        const bw = 110, kh = 30, off = (t * 160) % (bw * 2), b = state.bar || {};
        const top = b.show && b.pos === "top" ? 40 : 0, bot = H - kh - (b.show && b.pos !== "top" ? 40 : 0);
        for (const [y, dir] of [[top, 1], [bot, -1]]) {
          for (let x = -bw * 2; x < W + bw * 2; x += bw) {
            const xx = x + off * dir, odd = Math.round((x + 4000) / bw) % 2;
            c.fillStyle = odd ? pal.accent : pal.accent2;
            c.beginPath(); c.moveTo(xx, y); c.lineTo(xx + bw, y); c.lineTo(xx + bw - 14, y + kh); c.lineTo(xx - 14, y + kh); c.closePath(); c.fill();
          }
        }
        c.fillStyle = rgba(pal.fg, 0.7);
        const off2 = (t * 400) % 160;
        for (let x = -160; x < W; x += 160) c.fillRect(x + off2, H / 2 - 4, 80, 8);
      };
    },
    topo(pal) {
      const centers = [[W * 0.3, H * 0.4, 1], [W * 0.75, H * 0.65, 0.8]];
      return (c, t) => {
        c.lineWidth = 1.6;
        for (const [cx, cy, sc] of centers) for (let k = 1; k <= 14; k++) {
          const R = k * 52 * sc;
          c.strokeStyle = rgba(k % 5 === 0 ? pal.accent : pal.accent2, k % 5 === 0 ? 0.35 : 0.13);
          c.beginPath();
          for (let i = 0; i <= 120; i++) {
            const a = i / 120 * TAU, rr = R * (1 + 0.12 * Math.sin(a * 3 + t * 0.3 + k * 0.4) + 0.06 * Math.sin(a * 5 - t * 0.2));
            const x = cx + Math.cos(a) * rr * 1.25, y = cy + Math.sin(a) * rr;
            i ? c.lineTo(x, y) : c.moveTo(x, y);
          }
          c.stroke();
        }
      };
    },
    thermal(pal, r) {
      // a GT car under an infrared camera: brakes glow when it brakes, exhaust and tyres stay warm
      const sim = makeSim();
      const LW = 320, LH = 180, k = W / LW;
      const heat = offscreen(LW, LH), hg = heat.getContext("2d", {willReadFrequently: true});
      const view = offscreen(LW, LH), vg = view.getContext("2d");
      const out = vg.createImageData(LW, LH);
      const brakes = [0.3, 0.3];
      const carX = 930 / k, gy = 1010 / k, len = 1100 / k;
      const front = carX + 1.45 * len / 4.7, rear = carX - 1.42 * len / 4.7, wr = 0.34 * len / 4.7;
      const scale = offscreen(60, 400), sg = scale.getContext("2d");
      for (let y = 0; y < 400; y++) { const i = Math.round((1 - y / 399) * 255) * 3; sg.fillStyle = `rgb(${IRON[i]},${IRON[i + 1]},${IRON[i + 2]})`; sg.fillRect(0, y, 60, 1); }
      const grain = new Float32Array(LW * LH);
      return (c, t, dt) => {
        sim.run(dt);
        brakes[0] += (sim.brk * 1.0 - brakes[0] * 0.35) * dt * 1.6; brakes[1] += (sim.brk * 0.75 - brakes[1] * 0.35) * dt * 1.6;
        for (let i = 0; i < 2; i++) brakes[i] = Math.max(0.25, Math.min(1, brakes[i]));
        hg.globalCompositeOperation = "source-over";
        hg.fillStyle = "rgb(14,14,14)"; hg.fillRect(0, 0, LW, LH);
        const gr = hg.createLinearGradient(0, gy, 0, LH); gr.addColorStop(0, "rgb(30,30,30)"); gr.addColorStop(1, "rgb(22,22,22)");
        hg.fillStyle = gr; hg.fillRect(0, gy, LW, LH - gy);
        carPath(hg, carX, gy - wr * 0.15, len, 1); hg.fillStyle = "rgb(62,62,62)"; hg.fill();
        hg.globalCompositeOperation = "lighter";
        const blob = (x, y, rad, v) => { const g = hg.createRadialGradient(x, y, 0, x, y, rad); g.addColorStop(0, `rgb(${v},${v},${v})`); g.addColorStop(1, "rgb(0,0,0)"); hg.fillStyle = g; hg.fillRect(x - rad, y - rad, rad * 2, rad * 2); };
        blob(carX + 0.9 * len / 4.7, gy - 0.55 * len / 4.7, 0.9 * len / 4.7, 70);           // engine bay
        blob(carX - 0.35 * len / 4.7, gy - 0.9 * len / 4.7, 0.5 * len / 4.7, 40);           // driver
        blob(carX - 2.3 * len / 4.7, gy - 0.25 * len / 4.7, 0.35 * len / 4.7, 150 + 40 * Math.sin(t * 13));  // exhaust
        for (const [x, b] of [[front, brakes[0]], [rear, brakes[1]]]) {
          hg.globalCompositeOperation = "source-over";
          hg.beginPath(); hg.arc(x, gy - wr, wr, 0, TAU); hg.fillStyle = "rgb(105,105,105)"; hg.fill();       // tyre
          hg.globalCompositeOperation = "lighter";
          blob(x, gy - wr, wr * 0.75, Math.round(60 + 190 * b));                                         // disc
        }
        hg.globalCompositeOperation = "source-over";
        const src = hg.getImageData(0, 0, LW, LH).data, d = out.data;
        for (let i = 0, p = 0; p < LW * LH; p++, i += 4) {
          grain[p] = grain[p] * 0.6 + (r() - 0.5) * 6;
          const v = Math.max(0, Math.min(255, Math.round(src[i] + grain[p]))) * 3;
          d[i] = IRON[v]; d[i + 1] = IRON[v + 1]; d[i + 2] = IRON[v + 2]; d[i + 3] = 255;
        }
        vg.putImageData(out, 0, 0);
        c.imageSmoothingEnabled = true; c.drawImage(view, 0, 0, W, H);
        // HUD: brackets, cross-hair on the front brake, temperatures, scale
        c.strokeStyle = "rgba(255,255,255,0.75)"; c.lineWidth = 3;
        const br = (x, y, sx, sy) => { c.beginPath(); c.moveTo(x, y + sy * 40); c.lineTo(x, y); c.lineTo(x + sx * 40, y); c.stroke(); };
        br(40, 40, 1, 1); br(W - 40, 40, -1, 1); br(40, H - 60, 1, -1); br(W - 40, H - 60, -1, -1);
        const f = dispFont();
        c.fillStyle = "rgba(255,255,255,0.85)"; c.font = `600 24px ${f}`; c.textAlign = "left";
        const tag = (x, y, label, v) => {
          c.beginPath(); c.arc(x, y, 22, 0, TAU); c.moveTo(x - 34, y); c.lineTo(x - 14, y); c.moveTo(x + 14, y); c.lineTo(x + 34, y);
          c.moveTo(x, y - 34); c.lineTo(x, y - 14); c.moveTo(x, y + 14); c.lineTo(x, y + 34); c.stroke();
          c.fillText(`${label} ${Math.round(v)}°C`, x + 40, y - 30);
        };
        tag(front * k, (gy - wr) * k, "BRAKE F", 90 + brakes[0] * 760);
        tag(rear * k, (gy - wr) * k, "BRAKE R", 90 + brakes[1] * 620);
        c.drawImage(scale, W - 80, 160, 24, 400);
        c.font = `600 20px ${f}`; c.textAlign = "right"; c.fillText("900°C", W - 90, 176); c.fillText("20°C", W - 90, 560);
        c.textAlign = "left"; c.fillText(`IR  ε 0.95   ${Math.round(sim.v)} KM/H`, 70, H - 130);
        c.fillStyle = "rgba(255,255,255,0.05)"; for (let y = 0; y < H; y += 4) c.fillRect(0, y, W, 1);
      };
    },
    glass(pal, r) {
      // glassmorphism: soft colour fields drifting behind frosted glass panels
      const LW = 96, LH = 54;
      const lo = offscreen(LW, LH), lg = lo.getContext("2d");
      const lo2 = offscreen(24, 14), lg2 = lo2.getContext("2d");
      const blobs = [pal.accent, pal.accent2, pal.bg2, pal.accent, rgba(pal.fg, 1)].map((col, i) => ({col, ph: r() * 9, sx: 0.07 + r() * 0.08, sy: 0.05 + r() * 0.07, rad: 22 + r() * 20, a: i === 4 ? 0.18 : 0.6}));
      const panels = [
        {x: 500, y: 110, w: 920, h: 760, rad: 36, ph: 0},
        {x: 70, y: 260, w: 360, h: 240, rad: 28, ph: 1.3, lines: 3},
        {x: 1490, y: 150, w: 360, h: 300, rad: 28, ph: 2.1, lines: 4},
        {x: 120, y: 620, w: 300, h: 180, rad: 28, ph: 3.4, lines: 2},
        {x: 1520, y: 540, w: 300, h: 160, rad: 28, ph: 4.2, lines: 2},
      ];
      const grainC = offscreen(256, 256), gg = grainC.getContext("2d");
      { const im = gg.createImageData(256, 256); for (let i = 0; i < im.data.length; i += 4) { const v = r() * 255; im.data[i] = im.data[i + 1] = im.data[i + 2] = v; im.data[i + 3] = 14; } gg.putImageData(im, 0, 0); }
      const rr = (g, x, y, w, h, q) => { g.beginPath(); if (g.roundRect) g.roundRect(x, y, w, h, q); else g.rect(x, y, w, h); };
      return (c, t) => {
        lg.fillStyle = pal.bg; lg.fillRect(0, 0, LW, LH);
        for (const b of blobs) {
          const x = LW / 2 + Math.sin(t * b.sx + b.ph) * LW * 0.42, y = LH / 2 + Math.cos(t * b.sy + b.ph * 1.3) * LH * 0.4;
          const g = lg.createRadialGradient(x, y, 0, x, y, b.rad);
          g.addColorStop(0, rgba(b.col.startsWith("rgba") ? pal.fg : b.col, b.a)); g.addColorStop(1, rgba(pal.bg, 0));
          lg.fillStyle = g; lg.fillRect(0, 0, LW, LH);
        }
        lg2.drawImage(lo, 0, 0, 24, 14);
        c.imageSmoothingEnabled = true;
        c.drawImage(lo, 0, 0, W, H);
        for (const p of panels) {
          const dy = Math.sin(t * 0.35 + p.ph) * 10, x = p.x, y = p.y + dy;
          c.save(); rr(c, x, y, p.w, p.h, p.rad); c.clip();
          c.drawImage(lo2, 0, 0, W, H);
          c.fillStyle = rgba(pal.fg, 0.07); c.fillRect(x, y, p.w, p.h);
          const sh = c.createLinearGradient(x, y, x + p.w, y + p.h);
          sh.addColorStop(0, rgba("#ffffff", 0.12)); sh.addColorStop(0.45, rgba("#ffffff", 0)); sh.addColorStop(1, rgba("#ffffff", 0.04));
          c.fillStyle = sh; c.fillRect(x, y, p.w, p.h);
          if (p.lines) {  // a few placeholder content lines, like a UI card
            c.fillStyle = rgba(pal.fg, 0.22);
            for (let i = 0; i < p.lines; i++) { rr(c, x + 30, y + 40 + i * 42, (p.w - 60) * (i === 0 ? 0.5 : 0.85 - i * 0.1), 14, 7); c.fill(); }
            c.fillStyle = rgba(pal.accent, 0.8); rr(c, x + 30, y + p.h - 52, 90, 22, 11); c.fill();
          }
          c.restore();
          c.strokeStyle = rgba("#ffffff", 0.22); c.lineWidth = 1.5; rr(c, x + 0.75, y + 0.75, p.w - 1.5, p.h - 1.5, p.rad); c.stroke();
        }
        c.fillStyle = c.createPattern(grainC, "repeat"); c.fillRect(0, 0, W, H);
      };
    },
    wheel(pal, r) {
      // GT3 steering wheel display: shift lights, gear, speed, lap and delta, tyre temperatures, settings
      const sim = makeSim();
      const tyres = [82, 84, 79, 80];
      const LED = ["#22e06b", "#22e06b", "#22e06b", "#22e06b", "#ffd21f", "#ffd21f", "#ffd21f", "#ffd21f", "#ff2a2a", "#ff2a2a", "#ff2a2a", "#3d7dff"];
      const frame = offscreen(W, H), g = frame.getContext("2d");
      { // carbon surround and screen bezel
        const cw = offscreen(16, 16), cg = cw.getContext("2d");
        cg.fillStyle = "#101114"; cg.fillRect(0, 0, 16, 16);
        cg.fillStyle = "#1d1f24"; cg.fillRect(0, 0, 8, 8); cg.fillRect(8, 8, 8, 8);
        cg.fillStyle = "rgba(255,255,255,0.05)"; cg.fillRect(0, 0, 8, 2); cg.fillRect(8, 8, 8, 2);
        g.fillStyle = g.createPattern(cw, "repeat"); g.fillRect(0, 0, W, H);
        const vg = g.createRadialGradient(W / 2, H / 2, 200, W / 2, H / 2, 1100); vg.addColorStop(0, "rgba(0,0,0,0)"); vg.addColorStop(1, "rgba(0,0,0,0.7)");
        g.fillStyle = vg; g.fillRect(0, 0, W, H);
        g.fillStyle = "#050607"; g.beginPath(); if (g.roundRect) g.roundRect(40, 120, W - 80, H - 180, 26); else g.rect(40, 120, W - 80, H - 180); g.fill();
        g.strokeStyle = "rgba(255,255,255,0.08)"; g.lineWidth = 2; g.stroke();
      }
      const box = (c, x, y, w, h, label, val, col, valCol) => {
        c.fillStyle = col || "#101318"; c.fillRect(x, y, w, h);
        c.strokeStyle = "rgba(255,255,255,0.12)"; c.lineWidth = 1; c.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
        c.fillStyle = rgba(pal.fg, 0.55); c.font = `600 20px ${dispFont()}`; c.textAlign = "left"; c.fillText(label, x + 14, y + 28);
        c.fillStyle = valCol || pal.fg; c.font = `700 ${Math.round(h * 0.42)}px ${dispFont()}`; c.textAlign = "right"; c.fillText(val, x + w - 14, y + h - 16);
      };
      return (c, t, dt) => {
        sim.run(dt);
        for (let i = 0; i < 4; i++) tyres[i] += ((i < 2 ? 88 : 84) + sim.brk * 14 + Math.abs(sim.steer) * 6 * (i % 2 ? 1 : 0.7) - tyres[i]) * dt * 0.15;
        c.drawImage(frame, 0, 0);
        // shift lights
        const lit = Math.floor(Math.max(0, (sim.rpm - 6400) / (8250 - 6400)) * 11), flash = sim.rpm > 8250;
        for (let i = 0; i < 12; i++) {
          const x = W / 2 - 11 * 34 + i * 68, on = flash ? (t * 8) % 2 < 1 : i < lit, col = flash ? "#3d7dff" : LED[i];
          c.beginPath(); c.arc(x, 72, 18, 0, TAU);
          c.fillStyle = on ? col : "#16181c"; c.shadowColor = col; c.shadowBlur = on ? 28 : 0; c.fill(); c.shadowBlur = 0;
        }
        const f = dispFont();
        // gear (centre), rpm bar
        if (scene !== "intro" && scene !== "outro") { c.textAlign = "center"; c.fillStyle = pal.fg; c.font = `700 360px ${f}`; c.fillText(sim.g, W / 2, 660); }
        const rp = Math.min(1, sim.shown / 9000);
        c.fillStyle = "#14171c"; c.fillRect(80, 160, W - 160, 26);
        const bar = c.createLinearGradient(80, 0, W - 80, 0); bar.addColorStop(0, pal.accent2); bar.addColorStop(0.78, pal.accent); bar.addColorStop(1, "#ff2a2a");
        c.fillStyle = bar; c.fillRect(80, 160, (W - 160) * rp, 26);
        // left column
        box(c, 80, 210, 400, 120, "SPEED", Math.round(sim.v));
        box(c, 80, 345, 400, 120, "RPM", Math.round(sim.shown / 10) * 10, null, sim.rpm > 7800 ? "#ff4040" : pal.fg);
        box(c, 80, 480, 190, 100, "TC", "4"); box(c, 290, 480, 190, 100, "ABS", "6");
        box(c, 80, 595, 400, 100, "BRAKE BIAS", "56.4");
        // right column
        box(c, W - 480, 220, 400, 150, "LAP " + sim.lap, lapTime(sim.lapT));
        box(c, W - 480, 390, 400, 120, "BEST", lapTime(sim.best || 0), null, "#b36bff");
        const dl = sim.best ? sim.delta : 0;
        box(c, W - 480, 530, 400, 120, "DELTA", (dl >= 0 ? "+" : "") + dl.toFixed(2), null, dl > 0 ? "#ff4d4d" : "#2bd96b");
        box(c, W - 480, 670, 400, 120, "FUEL", (61.4 - sim.lap * 2.6 - sim.pct() * 2.6).toFixed(1) + " L");
        // delta bar under the gear
        c.fillStyle = "#14171c"; c.fillRect(W / 2 - 400, 720, 800, 22);
        const dw = Math.max(-1, Math.min(1, dl / 1.5)) * 400;
        c.fillStyle = dl > 0 ? "#ff4d4d" : "#2bd96b"; c.fillRect(W / 2 + Math.min(0, dw), 720, Math.abs(dw), 22);
        c.fillStyle = pal.fg; c.fillRect(W / 2 - 1, 714, 2, 34);
        // tyre temperatures
        const tc = (v) => v < 80 ? "#2f7dff" : v < 95 ? "#2bd96b" : v < 105 ? "#ffd21f" : "#ff4040";
        [[80, 712], [290, 712], [80, 790], [290, 790]].forEach(([x, y], i) => {
          c.fillStyle = tc(tyres[i]); c.globalAlpha = 0.85; c.fillRect(x, y, 190, 66); c.globalAlpha = 1;
          c.fillStyle = "#050607"; c.font = `700 36px ${f}`; c.textAlign = "center"; c.fillText(Math.round(tyres[i]) + "°", x + 95, y + 46);
        });
        // throttle / brake pedals
        c.fillStyle = "#14171c"; c.fillRect(560, 230, 26, 470); c.fillRect(W - 586, 230, 26, 470);
        c.fillStyle = "#ff3b3b"; c.fillRect(560, 230 + 470 * (1 - sim.brk), 26, 470 * sim.brk);
        c.fillStyle = "#2bd96b"; c.fillRect(W - 586, 230 + 470 * (1 - sim.thr), 26, 470 * sim.thr);
      };
    },
    classic(pal, r) {
      // vintage five-gauge cluster rising from the bottom edge: chrome rings, black faces, needles from the sim
      const sim = makeSim();
      const G = [
        {x: 400, r: 300, min: 0, max: 280, lab: "KM/H", step: 40, val: () => sim.v},
        {x: 960, r: 380, min: 0, max: 9, lab: "RPM x1000", step: 1, val: () => sim.shown / 1000, red: 7.8},
        {x: 1520, r: 300, min: 0, max: 150, lab: "OIL °C", step: 30, val: () => 92 + sim.thr * 6},
      ];
      const cy = H + 60, a0 = Math.PI * 1.15, a1 = Math.PI * 1.85;
      const dial = offscreen(W, H), g = dial.getContext("2d");
      const green = pal.accent;
      for (const q of G) {
        const ring = g.createLinearGradient(q.x - q.r, cy - q.r, q.x + q.r, cy + q.r);
        ring.addColorStop(0, "#f6f7f8"); ring.addColorStop(0.3, "#70767d"); ring.addColorStop(0.55, "#e1e4e7"); ring.addColorStop(1, "#3b4045");
        g.fillStyle = ring; g.beginPath(); g.arc(q.x, cy, q.r + 16, 0, TAU); g.fill();
        const face = g.createRadialGradient(q.x, cy - q.r * 0.3, 10, q.x, cy, q.r);
        face.addColorStop(0, "#1a1b1d"); face.addColorStop(1, "#060607");
        g.fillStyle = face; g.beginPath(); g.arc(q.x, cy, q.r, 0, TAU); g.fill();
        const n = Math.round((q.max - q.min) / q.step);
        for (let i = 0; i <= n * 5; i++) {
          const v = q.min + i * q.step / 5, a = a0 + (a1 - a0) * (v - q.min) / (q.max - q.min), big = i % 5 === 0;
          g.strokeStyle = q.red && v >= q.red ? "#ff3b30" : big ? rgba(pal.fg, 0.9) : rgba(pal.fg, 0.45); g.lineWidth = big ? 4 : 2;
          g.beginPath(); g.moveTo(q.x + Math.cos(a) * (q.r - (big ? 34 : 18)), cy + Math.sin(a) * (q.r - (big ? 34 : 18))); g.lineTo(q.x + Math.cos(a) * (q.r - 6), cy + Math.sin(a) * (q.r - 6)); g.stroke();
          if (big) {
            g.fillStyle = green; g.shadowColor = green; g.shadowBlur = 10;
            g.font = `600 ${Math.round(q.r * 0.13)}px ${dispFont()}`; g.textAlign = "center"; g.textBaseline = "middle";
            const lab = q.step < 1 ? (v === 0 ? "E" : v === 1 ? "F" : v === 0.5 ? "½" : "") : String(Math.round(v));
            g.fillText(lab, q.x + Math.cos(a) * (q.r - q.r * 0.26), cy + Math.sin(a) * (q.r - q.r * 0.26)); g.shadowBlur = 0;
          }
        }
        g.fillStyle = rgba(pal.fg, 0.55); g.font = `600 ${Math.round(q.r * 0.085)}px ${dispFont()}`; g.textAlign = "center";
        g.fillText(q.lab, q.x, cy - q.r * 0.42);
        const glass = g.createLinearGradient(q.x - q.r, cy - q.r, q.x + q.r * 0.2, cy);
        glass.addColorStop(0, "rgba(255,255,255,0.10)"); glass.addColorStop(0.5, "rgba(255,255,255,0)");
        g.fillStyle = glass; g.beginPath(); g.arc(q.x, cy, q.r, Math.PI, TAU); g.fill();
      }
      let made = false;
      return (c, t, dt) => {
        if (!made && t > 1.2) { made = true; }  // fonts settle; dial is static
        sim.run(dt);
        c.drawImage(dial, 0, 0);
        for (const q of G) {
          const v = Math.max(q.min, Math.min(q.max, q.val())), a = a0 + (a1 - a0) * (v - q.min) / (q.max - q.min);
          c.save(); c.translate(q.x, cy); c.rotate(a);
          c.fillStyle = "#f4f1e8"; c.shadowColor = "rgba(0,0,0,0.6)"; c.shadowBlur = 8;
          c.beginPath(); c.moveTo(-q.r * 0.12, -4); c.lineTo(q.r * 0.9, -1.5); c.lineTo(q.r * 0.9, 1.5); c.lineTo(-q.r * 0.12, 4); c.closePath(); c.fill();
          c.restore();
          c.fillStyle = "#222"; c.beginPath(); c.arc(q.x, cy, q.r * 0.08, 0, TAU); c.fill();
        }
      };
    },
    vfd(pal, r) {
      // 1980s vacuum-fluorescent digital dash: bar-graph tach, seven-segment speed and gear, ghosted unlit segments
      const sim = makeSim();
      const cx = W / 2, cy = H * 0.95, R0 = 760, R1 = 860, a0 = Math.PI * 1.08, a1 = Math.PI * 1.92, NB = 60;
      const SEG = {0: "abcdef", 1: "bc", 2: "abdeg", 3: "abcdg", 4: "bcfg", 5: "acdfg", 6: "acdefg", 7: "abc", 8: "abcdefg", 9: "abcdfg", N: "ceg", "-": "g"};
      function digit(c, ch, x, y, w, h, col) {
        const th = w * 0.16, segs = {a: [x + th, y, w - 2 * th, th], b: [x + w - th, y + th, th, h / 2 - th * 1.5], c: [x + w - th, y + h / 2 + th * 0.5, th, h / 2 - th * 1.5],
          d: [x + th, y + h - th, w - 2 * th, th], e: [x, y + h / 2 + th * 0.5, th, h / 2 - th * 1.5], f: [x, y + th, th, h / 2 - th * 1.5], g: [x + th, y + h / 2 - th / 2, w - 2 * th, th]};
        const on = SEG[ch] || "";
        for (const k in segs) {
          const s = segs[k], lit = on.includes(k);
          c.fillStyle = lit ? col : rgba(col, 0.07);
          c.shadowColor = col; c.shadowBlur = lit ? 18 : 0;
          c.fillRect(s[0], s[1], s[2], s[3]);
        }
        c.shadowBlur = 0;
      }
      const mesh = offscreen(W, H), mg = mesh.getContext("2d");
      mg.fillStyle = "rgba(0,0,0,0.22)";
      for (let y = 0; y < H; y += 3) mg.fillRect(0, y, W, 1);
      for (let x = 0; x < W; x += 3) mg.fillRect(x, 0, 1, H);
      const glare = mg.createLinearGradient(0, 0, W, H); glare.addColorStop(0.2, "rgba(255,255,255,0)"); glare.addColorStop(0.32, "rgba(255,255,255,0.05)"); glare.addColorStop(0.42, "rgba(255,255,255,0)");
      mg.fillStyle = glare; mg.fillRect(0, 0, W, H);
      const cyan = pal.accent, amber = pal.accent2;
      return (c, t, dt) => {
        sim.run(dt);
        const lit = Math.round(sim.shown / 9000 * NB);
        for (let i = 0; i < NB; i++) {
          const aa = a0 + (a1 - a0) * i / NB, ab = a0 + (a1 - a0) * (i + 0.72) / NB, on = i < lit;
          const col = i >= NB * 0.87 ? "#ff3b30" : i >= NB * 0.7 ? amber : cyan;
          const rTop = R0 + (R1 - R0) * (0.4 + 0.6 * i / NB);
          c.beginPath(); c.arc(cx, cy, rTop, aa, ab); c.arc(cx, cy, R0, ab, aa, true); c.closePath();
          c.fillStyle = on ? col : rgba(col, 0.07); c.shadowColor = col; c.shadowBlur = on ? 22 : 0; c.fill();
        }
        c.shadowBlur = 0;
        c.fillStyle = rgba(cyan, 0.8); c.font = `600 26px ${dispFont()}`; c.textAlign = "center";
        for (let k = 0; k <= 9; k++) { const a = a0 + (a1 - a0) * k / 9; c.fillText(String(k), cx + Math.cos(a) * (R0 - 40), cy + Math.sin(a) * (R0 - 40) + 9); }
        const sp = String(Math.round(sim.v)).padStart(3, " ");
        for (let i = 0; i < 3; i++) if (sp[i] !== " " || i === 2) digit(c, sp[i] === " " ? "-" : sp[i], 120 + i * 120, 760, 96, 180, cyan); else digit(c, "", 120 + i * 120, 760, 96, 180, cyan);
        c.fillStyle = rgba(cyan, 0.7); c.font = `600 28px ${dispFont()}`; c.textAlign = "left"; c.fillText("KM/H", 480, 935);
        digit(c, String(sim.g), W - 300, 740, 140, 220, amber);
        c.fillStyle = rgba(amber, 0.7); c.fillText("GEAR", W - 300, 1000);
        c.drawImage(mesh, 0, 0);
      };
    },
    analysis(pal, r) {
      // MoTeC-style data analysis: stacked traces with a cursor, track map, sector table
      const sim = makeSim(), N = 2400, data = [];
      for (let i = 0; i < N; i++) { for (let k = 0; k < 3; k++) sim.tick(1 / 60); data.push([sim.v, sim.thr, sim.brk, sim.g, sim.steer, sim.pct()]); }
      const ch = [["SPEED", 0, 0, 280, pal.accent], ["THROTTLE", 1, 0, 1, "#2bd96b"], ["BRAKE", 2, 0, 1, "#ff4040"], ["GEAR", 3, 1, 6, pal.accent2], ["STEER", 4, -1, 1, "#b36bff"]];
      let map = null;
      tracks((all) => { map = all[Math.floor(r() * all.length)]; });
      const X0 = 60, X1 = W - 60, Y0 = 170, RH = 160;
      const win = 600;
      return (c, t) => {
        c.fillStyle = "#0c0e11"; c.fillRect(0, 0, W, H);
        const f = dispFont(), head = (t * 60) % N;
        for (let k = 0; k < ch.length; k++) {
          const [name, idx, lo, hi, col] = ch[k], y = Y0 + k * RH;
          c.fillStyle = k % 2 ? "#0f1216" : "#11141a"; c.fillRect(X0, y, X1 - X0, RH - 8);
          c.strokeStyle = "rgba(255,255,255,0.05)"; c.lineWidth = 1;
          for (let gx = X0; gx < X1; gx += 120) { c.beginPath(); c.moveTo(gx + 0.5, y); c.lineTo(gx + 0.5, y + RH - 8); c.stroke(); }
          c.fillStyle = rgba(pal.fg, 0.55); c.font = `600 18px ${f}`; c.textAlign = "left"; c.fillText(name, X0 + 10, y + 22);
          c.strokeStyle = col; c.lineWidth = 2.5; c.beginPath();
          for (let px = 0; px <= X1 - X0; px += 3) {
            const i = Math.floor((head - win + px / (X1 - X0) * win + N) % N), v = (data[i][idx] - lo) / (hi - lo);
            const yy = y + RH - 18 - Math.max(0, Math.min(1, v)) * (RH - 46);
            px ? c.lineTo(X0 + px, yy) : c.moveTo(X0 + px, yy);
          }
          c.stroke();
          const cur = data[Math.floor(head - win * 0.25 + N) % N][idx];
          c.fillStyle = col; c.textAlign = "right"; c.font = `700 20px ${f}`;
          c.fillText(idx === 3 ? String(cur) : idx === 0 ? Math.round(cur) + " km/h" : Math.round(cur * 100) + "%", X1 - 12, y + 24);
        }
        const cx = X0 + (X1 - X0) * 0.75;
        c.strokeStyle = rgba(pal.fg, 0.7); c.lineWidth = 1.5; c.beginPath(); c.moveTo(cx, Y0 - 6); c.lineTo(cx, Y0 + ch.length * RH); c.stroke();
        // header
        c.fillStyle = rgba(pal.fg, 0.8); c.font = `600 22px ${f}`; c.textAlign = "right";
        c.fillText("LAP 7   " + lapTime(84.512) + "   REF " + lapTime(84.128), X1, 96);
        // track map with the cursor position
        if (map) {
          const mx = X1 - 330, my = 980, ms = 300, pts = map.pts;
          c.fillStyle = "rgba(10,12,15,0.85)"; c.fillRect(mx - 20, my - ms - 20 - 0, ms + 40, ms + 40);
          c.strokeStyle = rgba(pal.fg, 0.35); c.lineWidth = 6; c.beginPath();
          pts.forEach((p, i) => { const x = mx + p[0] * ms, y = my - ms + p[1] * ms; i ? c.lineTo(x, y) : c.moveTo(x, y); }); c.closePath(); c.stroke();
          const pc = data[Math.floor(head - win * 0.25 + N) % N][5], p = pts[Math.floor(pc * pts.length) % pts.length];
          c.fillStyle = pal.accent; c.beginPath(); c.arc(mx + p[0] * ms, my - ms + p[1] * ms, 10, 0, TAU); c.fill();
        }
      };
    },
    broadcast(pal, r) {
      // TV-style graphics: timing tower with position changes, bold angled panels sweeping behind
      const order = CODES.slice(0, 10).map((code, i) => ({code, y: i, gap: i ? i * 1.3 + r() * 0.8 : 0, col: [pal.accent, pal.accent2, "#e8e8ea", "#ff7a00", "#2bd96b", "#3d7dff", "#ff4da6", "#ffd21f", "#9b5cff", "#1fd1c1"][i]}));
      let nextSwap = 4, lap = 12;
      return (c, t, dt) => {
        // panels
        const g = c.createLinearGradient(0, 0, W, H); g.addColorStop(0, pal.bg2); g.addColorStop(1, pal.bg);
        c.fillStyle = g; c.fillRect(0, 0, W, H);
        for (let i = 0; i < 6; i++) {
          const x = ((i * 520 + t * (40 + i * 12)) % (W + 1400)) - 700, w = 180 + (i % 3) * 140;
          c.fillStyle = i % 3 === 0 ? rgba(pal.accent, 0.16) : rgba(pal.fg, 0.035 + (i % 2) * 0.025);
          c.beginPath(); c.moveTo(x, H); c.lineTo(x + w, H); c.lineTo(x + w + 620, 0); c.lineTo(x + 620, 0); c.closePath(); c.fill();
        }
        c.fillStyle = rgba(pal.accent, 0.9); c.beginPath(); c.moveTo(0, H - 14); c.lineTo(W * 0.55, H - 14); c.lineTo(W * 0.55 - 14, H); c.lineTo(0, H); c.fill();
        // tower
        if (t > nextSwap) {
          nextSwap = t + 3 + r() * 3;
          const i = 1 + Math.floor(r() * 8), a = order.find((o) => Math.round(o.y) === i), b = order.find((o) => Math.round(o.y) === i + 1);
          if (a && b) { a.to = i + 1; b.to = i; const gg = a.gap; a.gap = b.gap; b.gap = gg; }
          if (r() < 0.3) lap++;
        }
        const f = dispFont(), X = 40, Y = 280, RW = 330, RH = 56;
        c.fillStyle = rgba("#000000", 0.55); c.fillRect(X, Y - 70, RW, 70);
        c.fillStyle = pal.fg; c.font = `700 30px ${f}`; c.textAlign = "left"; c.fillText(`LAP ${lap} / 30`, X + 20, Y - 24);
        for (const o of order) {
          if (o.to != null) { o.y += (o.to - o.y) * Math.min(1, dt * 5); if (Math.abs(o.to - o.y) < 0.01) { o.y = o.to; o.to = null; } }
          o.gap += dt * 0.004 * (o.y + 1) * (r() - 0.3);
          const y = Y + o.y * RH;
          c.fillStyle = Math.round(o.y) % 2 ? "rgba(12,13,16,0.86)" : "rgba(20,22,27,0.86)"; c.fillRect(X, y, RW, RH - 2);
          c.fillStyle = pal.fg; c.font = `700 28px ${f}`; c.textAlign = "center"; c.fillText(Math.round(o.y) + 1, X + 30, y + 39);
          c.fillStyle = o.col; c.fillRect(X + 60, y + 12, 6, RH - 26);
          c.fillStyle = pal.fg; c.textAlign = "left"; c.fillText(o.code, X + 80, y + 39);
          c.fillStyle = rgba(pal.fg, 0.75); c.font = `600 24px ${f}`; c.textAlign = "right";
          c.fillText(o.y < 0.5 ? "LEADER" : "+" + Math.max(0.1, o.gap).toFixed(1), X + RW - 16, y + 38);
        }
        c.font = `600 14px ${f}`; c.textAlign = "left"; c.fillStyle = rgba(pal.fg, 0.35); c.fillText("SAMPLE DATA", X, Y + 10 * RH + 24);
      };
    },
    pitboard(pal, r) {
      // night pit wall: bokeh of floodlights and passing cars, a pit board with changing numbers
      const bokeh = Array.from({length: 46}, () => ({x: r() * W, y: r() * H * 0.75, rad: 20 + r() * 70, col: r() < 0.7 ? "#ffd9a0" : r() < 0.5 ? pal.accent : "#bcd6ff", a: 0.08 + r() * 0.18, ph: r() * 9}));
      const boards = [["P3", "+1.4", "L12"], ["P3", "-0.6", "L13"], ["P2", "+0.3", "L14"], ["BOX", "", ""], ["P2", "+2.1", "L16"]];
      let bi = 0, nextB = 4, flip = 0;
      const streaks = [];
      return (c, t, dt) => {
        const g = c.createLinearGradient(0, 0, 0, H); g.addColorStop(0, "#07080b"); g.addColorStop(1, pal.bg2);
        c.fillStyle = g; c.fillRect(0, 0, W, H);
        c.globalCompositeOperation = "lighter";
        for (const b of bokeh) {
          const a = b.a * (0.75 + 0.25 * Math.sin(t * 0.7 + b.ph));
          const gr = c.createRadialGradient(b.x, b.y, b.rad * 0.6, b.x, b.y, b.rad);
          gr.addColorStop(0, rgba(b.col, a)); gr.addColorStop(0.9, rgba(b.col, a * 1.3)); gr.addColorStop(1, rgba(b.col, 0));
          c.fillStyle = gr; c.beginPath(); c.arc(b.x, b.y, b.rad, 0, TAU); c.fill();
        }
        if (r() < dt * 0.9) streaks.push({x: -600, y: 560 + r() * 160, v: 2400 + r() * 1200});
        for (let i = streaks.length - 1; i >= 0; i--) {
          const s = streaks[i]; s.x += s.v * dt;
          if (s.x > W + 900) { streaks.splice(i, 1); continue; }
          for (const [col, dy, len] of [["#ff2a1a", 0, 700], ["#ffffff", -6, 260]]) {
            const gr = c.createLinearGradient(s.x - len, 0, s.x, 0); gr.addColorStop(0, rgba(col, 0)); gr.addColorStop(1, rgba(col, 0.55));
            c.fillStyle = gr; c.fillRect(s.x - len, s.y + dy, len, 6);
          }
        }
        c.globalCompositeOperation = "source-over";
        // pit wall top
        c.fillStyle = "#0c0d10"; c.fillRect(0, 820, W, H - 820);
        c.fillStyle = rgba(pal.accent, 0.8); c.fillRect(0, 820, W, 6);
        // board
        if (t > nextB) { nextB = t + 4; flip = 1; bi = (bi + 1) % boards.length; }
        flip = Math.max(0, flip - dt * 3);
        const bx = 90, by = 300, bw = 400, bh = 470;
        c.save(); c.translate(bx + bw / 2, by + bh); c.rotate(-0.05 + Math.sin(t * 0.8) * 0.012); c.translate(-bw / 2, -bh);
        c.fillStyle = "#3a3d42"; c.fillRect(bw / 2 - 10, bh, 20, 400);
        c.fillStyle = "#ffd21f"; c.fillRect(-14, -14, bw + 28, bh + 28);
        for (let i = 0; i < 12; i++) { c.fillStyle = "#111"; c.beginPath(); c.moveTo(-14 + i * 40, -14); c.lineTo(6 + i * 40, -14); c.lineTo(-14 + i * 40 + 0, 6); c.fill(); }
        c.fillStyle = "#0b0b0c"; c.fillRect(0, 0, bw, bh);
        const rows = boards[bi], f = dispFont();
        c.textAlign = "center"; c.font = `700 120px ${f}`;
        rows.forEach((txt, i) => {
          const y = 22 + i * 150;
          c.fillStyle = "#1a1b1e"; c.fillRect(20, y, bw - 40, 130);
          c.save(); c.beginPath(); c.rect(20, y, bw - 40, 130); c.clip();
          c.fillStyle = txt === "BOX" ? "#ff3b30" : "#f2f2f2";
          c.fillText(txt, bw / 2, y + 112 - flip * 130 * (i + 1) / 3);
          c.restore();
        });
        c.restore();
      };
    },
    lapchart(pal, r) {
      // lap chart: twelve positions over thirty laps, drawn lap by lap
      const NC = 12, NL = 30;
      const pos = [];
      let cur = Array.from({length: NC}, (_, i) => i);
      for (let l = 0; l <= NL; l++) {
        if (l) for (let k = 0; k < 2; k++) { const i = Math.floor(r() * (NC - 1)); if (r() < 0.55) [cur[i], cur[i + 1]] = [cur[i + 1], cur[i]]; }
        const p = new Array(NC); cur.forEach((car, place) => { p[car] = place; }); pos.push(p);
      }
      const cols = [pal.accent, pal.accent2, "#e8e8ea", "#ff7a00", "#2bd96b", "#3d7dff", "#ff4da6", "#ffd21f", "#9b5cff", "#1fd1c1", "#9aa0a8", "#ff4040"];
      const X0 = 160, X1 = W - 200, Y0 = 140, Y1 = H - 130, CYC = 26;
      const xs = (l) => X0 + (X1 - X0) * l / NL, ys = (p) => Y0 + (Y1 - Y0) * p / (NC - 1);
      return (c, t) => {
        c.fillStyle = pal.bg; c.fillRect(0, 0, W, H);
        const f = dispFont(), prog = Math.min(NL, ((t % CYC) / (CYC - 6)) * NL);
        c.strokeStyle = rgba(pal.fg, 0.06); c.lineWidth = 1;
        for (let l = 0; l <= NL; l += 5) { c.beginPath(); c.moveTo(xs(l), Y0 - 20); c.lineTo(xs(l), Y1 + 20); c.stroke(); }
        c.fillStyle = rgba(pal.fg, 0.35); c.font = `600 20px ${f}`; c.textAlign = "right";
        for (let p = 0; p < NC; p++) c.fillText("P" + (p + 1), X0 - 24, ys(p) + 7);
        c.textAlign = "center"; for (let l = 0; l <= NL; l += 5) c.fillText("L" + l, xs(l), Y1 + 58);
        for (let k = NC - 1; k >= 0; k--) {
          const hl = k === 0;
          c.strokeStyle = hl ? cols[0] : rgba(cols[k], 0.55); c.lineWidth = hl ? 6 : 3;
          c.shadowColor = cols[k]; c.shadowBlur = hl ? 18 : 0;
          c.beginPath();
          for (let l = 0; l <= Math.floor(prog); l++) {
            const x = xs(l), y = ys(pos[l][k]);
            if (!l) c.moveTo(x, y);
            else { const px = xs(l - 1), py = ys(pos[l - 1][k]); c.bezierCurveTo(px + (x - px) / 2, py, px + (x - px) / 2, y, x, y); }
          }
          const L = Math.floor(prog), fr = prog - L;
          if (L < NL) { const px = xs(L), py = ys(pos[L][k]), x = xs(L + 1), y = ys(pos[L + 1][k]); c.lineTo(px + (x - px) * fr, py + (y - py) * fr); }
          c.stroke(); c.shadowBlur = 0;
          const ex = xs(L + (L < NL ? fr : 0)), ey = L < NL ? ys(pos[L][k]) + (ys(pos[L + 1][k]) - ys(pos[L][k])) * fr : ys(pos[NL][k]);
          c.fillStyle = hl ? cols[0] : cols[k]; c.beginPath(); c.arc(ex, ey, hl ? 9 : 6, 0, TAU); c.fill();
          c.font = `700 ${hl ? 24 : 18}px ${f}`; c.textAlign = "left"; c.fillStyle = hl ? pal.fg : rgba(pal.fg, 0.6);
          c.fillText(CODES[k], ex + 16, ey + 7);
        }
        c.fillStyle = rgba(pal.fg, 0.3); c.font = `600 14px ${f}`; c.textAlign = "left"; c.fillText("SAMPLE DATA", X0, H - 40);
      };
    },
    sakura(pal, r) {
      // night mountain pass: moon, layered ridges with mist, a winding road with car lights, falling petals
      const sky = offscreen(W, H), g = sky.getContext("2d");
      const sg = g.createLinearGradient(0, 0, 0, H); sg.addColorStop(0, "#090716"); sg.addColorStop(0.55, pal.bg2); sg.addColorStop(1, pal.bg);
      g.fillStyle = sg; g.fillRect(0, 0, W, H);
      for (let i = 0; i < 260; i++) { g.fillStyle = rgba("#ffffff", r() * 0.6); g.fillRect(r() * W, r() * H * 0.5, 1.6, 1.6); }
      const mx = W * 0.74, my = 230;
      const mg = g.createRadialGradient(mx, my, 60, mx, my, 360); mg.addColorStop(0, rgba("#fff1e6", 0.35)); mg.addColorStop(1, rgba("#fff1e6", 0));
      g.fillStyle = mg; g.fillRect(0, 0, W, H);
      g.fillStyle = "#fff3ea"; g.beginPath(); g.arc(mx, my, 86, 0, TAU); g.fill();
      const ridge = (y0, amp, seed, col, mist) => {
        g.fillStyle = col; g.beginPath(); g.moveTo(0, H);
        for (let x = 0; x <= W; x += 8) g.lineTo(x, y0 - amp * (0.55 * noise1(x / 260 + seed) + 0.3 * noise1(x / 90 + seed * 2) + 0.15 * noise1(x / 40 + seed * 3)));
        g.lineTo(W, H); g.fill();
        if (mist) { const m = g.createLinearGradient(0, y0 - amp * 0.3, 0, y0 + 120); m.addColorStop(0, rgba(pal.dim, 0)); m.addColorStop(1, rgba(pal.dim, 0.16)); g.fillStyle = m; g.fillRect(0, y0 - amp, W, amp + 240); }
      };
      ridge(560, 170, 1.3, "#1a1428", true); ridge(700, 150, 4.1, "#130f1e", true); ridge(860, 120, 7.7, "#0c0a14", false);
      // torii gate silhouette on the front ridge
      g.fillStyle = "#07060c"; const tx = 300, ty = 780;
      g.fillRect(tx - 70, ty - 150, 14, 160); g.fillRect(tx + 56, ty - 150, 14, 160);
      g.beginPath(); g.moveTo(tx - 110, ty - 160); g.quadraticCurveTo(tx, ty - 150, tx + 110, ty - 160); g.lineTo(tx + 104, ty - 146); g.quadraticCurveTo(tx, ty - 138, tx - 104, ty - 146); g.fill();
      g.fillRect(tx - 86, ty - 125, 172, 10);
      // switchback road on the middle ridge
      const road = [];
      for (let i = 0; i <= 200; i++) { const u = i / 200; road.push([W * 0.18 + u * W * 0.7 + Math.sin(u * 18) * 70, 930 - u * 360 - Math.cos(u * 18) * 26]); }
      g.strokeStyle = rgba("#000000", 0.6); g.lineWidth = 10; g.beginPath(); road.forEach((p, i) => (i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]))); g.stroke();
      const petals = Array.from({length: 90}, () => ({x: r() * W, y: r() * H, s: 6 + r() * 9, vx: 20 + r() * 40, vy: 30 + r() * 50, rot: r() * 6, vr: (r() - 0.5) * 3, ph: r() * 9}));
      const cars = [0.0, 0.33, 0.66];
      return (c, t, dt) => {
        c.drawImage(sky, 0, 0);
        c.globalCompositeOperation = "lighter";
        for (let k = 0; k < cars.length; k++) {
          cars[k] = (cars[k] + dt * 0.045) % 1;
          for (let q = 0; q < 26; q++) {
            const u = cars[k] - q * 0.0025; if (u < 0) continue;
            const p = road[Math.floor(u * 200)], a = 1 - q / 26;
            c.fillStyle = q < 2 ? rgba("#ffffff", 0.9) : rgba("#ff3020", 0.35 * a);
            c.beginPath(); c.arc(p[0], p[1], q < 2 ? 4 : 3, 0, TAU); c.fill();
          }
          const p = road[Math.floor(cars[k] * 200)], hg = c.createRadialGradient(p[0], p[1], 0, p[0], p[1], 60);
          hg.addColorStop(0, rgba("#fff6d8", 0.35)); hg.addColorStop(1, rgba("#fff6d8", 0)); c.fillStyle = hg; c.fillRect(p[0] - 60, p[1] - 60, 120, 120);
        }
        c.globalCompositeOperation = "source-over";
        for (const p of petals) {
          p.x += (p.vx + Math.sin(t + p.ph) * 20) * dt; p.y += p.vy * dt; p.rot += p.vr * dt;
          if (p.y > H + 20) { p.y = -20; p.x = r() * W; } if (p.x > W + 20) p.x = -20;
          c.save(); c.translate(p.x, p.y); c.rotate(p.rot); c.scale(1, 0.55 + 0.45 * Math.sin(t * 2 + p.ph));
          c.fillStyle = rgba(pal.accent, 0.85); c.beginPath(); c.ellipse(0, 0, p.s, p.s * 0.6, 0, 0, TAU); c.fill();
          c.restore();
        }
      };
    },
    phonk(pal, r) {
      // drift tape: halftone gradient, a car sliding sideways in its own smoke, VHS scan lines and tracking noise
      const bgc = offscreen(W, H), g = bgc.getContext("2d");
      const lg = g.createLinearGradient(0, 0, W, H); lg.addColorStop(0, pal.bg2); lg.addColorStop(1, pal.bg);
      g.fillStyle = lg; g.fillRect(0, 0, W, H);
      for (let y = 0; y < H; y += 14) for (let x = (y / 14) % 2 ? 7 : 0; x < W; x += 14) {
        const v = (x / W * 0.7 + (1 - y / H) * 0.3), rad = 1 + v * 4.5;
        g.fillStyle = rgba(pal.accent, 0.22); g.beginPath(); g.arc(x, y, rad, 0, TAU); g.fill();
      }
      const smoke = [];
      return (c, t, dt) => {
        c.drawImage(bgc, 0, 0);
        const cyc = (t % 7) / 7, x = -500 + cyc * (W + 1000), y = 820 + Math.sin(cyc * Math.PI) * -60, ang = -0.32;
        if (r() < 0.9) smoke.push({x: x - 140, y: y + 10, rad: 40, a: 0.5, vx: -60 - r() * 60, vy: -20 - r() * 30});
        c.globalCompositeOperation = "lighter";
        for (let i = smoke.length - 1; i >= 0; i--) {
          const s = smoke[i]; s.x += s.vx * dt; s.y += s.vy * dt; s.rad += 90 * dt; s.a -= dt * 0.18;
          if (s.a <= 0) { smoke.splice(i, 1); continue; }
          const gr = c.createRadialGradient(s.x, s.y, 0, s.x, s.y, s.rad); gr.addColorStop(0, rgba("#e8e0f0", s.a * 0.35)); gr.addColorStop(1, rgba("#e8e0f0", 0));
          c.fillStyle = gr; c.fillRect(s.x - s.rad, s.y - s.rad, s.rad * 2, s.rad * 2);
        }
        c.globalCompositeOperation = "source-over";
        for (const [dx, col] of [[-8, "#ff0055"], [8, "#00e5ff"], [0, "#0a0a0f"]]) {
          c.save(); c.translate(x + dx, y); c.rotate(ang);
          carPath(c, 0, 0, 620, 1); c.fillStyle = dx ? rgba(col, 0.55) : col; c.fill();
          if (!dx) { c.fillStyle = "#050507"; for (const wx of [205, -195]) { c.beginPath(); c.arc(wx, -40, 44, 0, TAU); c.fill(); } }
          c.restore();
        }
        c.fillStyle = "rgba(0,0,0,0.18)"; for (let yy = 0; yy < H; yy += 4) c.fillRect(0, yy, W, 2);
        const band = ((t * 120) % (H + 200)) - 100;
        c.fillStyle = rgba("#ffffff", 0.04); c.fillRect(0, band, W, 60);
        for (let i = 0; i < 40; i++) { c.fillStyle = rgba("#ffffff", r() * 0.12); c.fillRect(r() * W, band + r() * 60, 40 + r() * 160, 2); }
        const f = dispFont();
        c.fillStyle = "#ffffff"; c.font = `600 34px ${f}`; c.textAlign = "right";
        const sec = Math.floor(t), stamp = `${String(Math.floor(sec / 3600)).padStart(2, "0")}:${String(Math.floor(sec / 60) % 60).padStart(2, "0")}:${String(sec % 60).padStart(2, "0")}`;
        c.fillText("PLAY ▶  " + stamp, W - 70, 80);
        if (Math.floor(t * 2) % 2) { c.fillStyle = "#ff2a2a"; c.beginPath(); c.arc(W - 70 - c.measureText("PLAY ▶  " + stamp).width - 24, 69, 9, 0, TAU); c.fill(); }
      };
    },
    glow(pal, r) {
      const orbs = [[pal.accent, 520], [pal.accent2, 460], [pal.bg2, 700], [pal.accent, 300]].map(([col, rad], i) =>
        ({col, rad, x: r() * W, y: r() * H, ax: 0.05 + r() * 0.08, ay: 0.04 + r() * 0.07, ph: r() * 9}));
      return (c, t) => {
        for (const o of orbs) {
          const x = W / 2 + Math.sin(t * o.ax + o.ph) * W * 0.4, y = H / 2 + Math.cos(t * o.ay + o.ph) * H * 0.35;
          const g = c.createRadialGradient(x, y, 0, x, y, o.rad);
          g.addColorStop(0, rgba(o.col, 0.30)); g.addColorStop(1, rgba(o.col, 0));
          c.fillStyle = g; c.fillRect(x - o.rad, y - o.rad, o.rad * 2, o.rad * 2);
        }
      };
    },
  };
  Object.assign(IDEAS, {
    night3d: glIdea("circuit", {mood: "night"}, true, "topo"),
    golden3d: glIdea("circuit", {mood: "golden"}, true, "topo"),
    wet3d: glIdea("circuit", {mood: "wet"}, true, "rain"),
    street3d: glIdea("circuit", {mood: "street"}, true, "synth"),
    holo3d: glIdea("hologram", {}, true, "trackmap"),
    grid3d: glIdea("grid", {}, false, "checkered"),
    arena3d: glIdea("arena", {}, false, "glow"),
    chrome: glIdea("shader", {kind: "chrome"}, false, "carbon"),
    aurora: glIdea("shader", {kind: "aurora"}, false, "glow"),
    silk: glIdea("shader", {kind: "silk"}, false, "glow"),
    mesh: glIdea("shader", {kind: "mesh"}, false, "glow"),
    waves: glIdea("shader", {kind: "waves"}, false, "glow"),
    satin: glIdea("shader", {kind: "satin"}, false, "glow"),
    orbs: glIdea("shader", {kind: "orbs"}, false, "glow"),
    lava: glIdea("shader", {kind: "lava"}, false, "glow"),
    nebula: glIdea("shader", {kind: "nebula"}, false, "glow"),
    lofi: glIdea("shader", {kind: "lofi"}, false, "glow"),
    rainglass: glIdea("shader", {kind: "rainglass"}, false, "glow"),
    foil: glIdea("shader", {kind: "foil"}, false, "glow"),
    carbonglow: glIdea("shader", {kind: "carbonglow"}, false, "glow"),
    ink: glIdea("shader", {kind: "ink"}, false, "glow"),
    dunes: glIdea("shader", {kind: "dunes"}, false, "glow"),
    ribbons: glIdea("shader", {kind: "ribbons"}, false, "glow"),
    fireflies: glIdea("shader", {kind: "fireflies"}, false, "glow"),
    embers: glIdea("shader", {kind: "embers"}, false, "glow"),
    prism: glIdea("shader", {kind: "prism"}, false, "glow"),
    flow: glIdea("shader", {kind: "flow"}, false, "glow"),
    bokeh: glIdea("shader", {kind: "bokeh"}, false, "glow"),
    plasma: glIdea("shader", {kind: "plasma"}, false, "glow"),
    caustics: glIdea("shader", {kind: "caustics"}, false, "glow"),
    // ---- SET A ideas (begin)
    vhstape: glIdea("shader", {kind: "vhstape"}, false, "glow"),
    crtterm: glIdea("shader", {kind: "crtterm"}, false, "glow"),
    outrunsun: glIdea("shader", {kind: "outrunsun"}, false, "glow"),
    pixelskies: glIdea("shader", {kind: "pixelskies"}, false, "glow"),
    pixelinvaders: glIdea("shader", {kind: "pixelinvaders"}, false, "glow"),
    pixelfire: glIdea("shader", {kind: "pixelfire"}, false, "glow"),
    vapormarble: glIdea("shader", {kind: "vapormarble"}, false, "glow"),
    halftonepop: glIdea("shader", {kind: "halftonepop"}, false, "glow"),
    memphis: glIdea("shader", {kind: "memphis"}, false, "glow"),
    risograin: glIdea("shader", {kind: "risograin"}, false, "glow"),
    // ---- SET A ideas (end)
    // ---- SET B ideas (begin)
    pcbtrace: glIdea("shader", {kind: "pcbtrace"}, false, "glow"),
    glyphrain: glIdea("shader", {kind: "glyphrain"}, false, "glow"),
    blueprintcad: glIdea("shader", {kind: "blueprintcad"}, false, "glow"),
    lissajous: glIdea("shader", {kind: "lissajous"}, false, "glow"),
    eqbars: glIdea("shader", {kind: "eqbars"}, false, "glow"),
    hexpulse: glIdea("shader", {kind: "hexpulse"}, false, "glow"),
    plexusnet: glIdea("shader", {kind: "plexusnet"}, false, "glow"),
    wireterrain: glIdea("shader", {kind: "wireterrain"}, false, "glow"),
    isocity: glIdea("shader", {kind: "isocity"}, false, "glow"),
    sonarmap: glIdea("shader", {kind: "sonarmap"}, false, "glow"),
    // ---- SET B ideas (end)
    // ---- SET C ideas (begin)
    blackhole: glIdea("shader", {kind: "blackhole"}, false, "glow"),
    ringworld: glIdea("shader", {kind: "ringworld"}, false, "glow"),
    spiralgalaxy: glIdea("shader", {kind: "spiralgalaxy"}, false, "glow"),
    greatcomet: glIdea("shader", {kind: "greatcomet"}, false, "glow"),
    hyperspace: glIdea("shader", {kind: "hyperspace"}, false, "glow"),
    eclipse: glIdea("shader", {kind: "eclipse"}, false, "glow"),
    satorbits: glIdea("shader", {kind: "satorbits"}, false, "glow"),
    earthrise: glIdea("shader", {kind: "earthrise"}, false, "glow"),
    starnursery: glIdea("shader", {kind: "starnursery"}, false, "glow"),
    pulsar: glIdea("shader", {kind: "pulsar"}, false, "glow"),
    // ---- SET C ideas (end)
    // ---- SET D ideas (begin)
    abyssrays: glIdea("shader", {kind: "abyssrays"}, false, "glow"),
    moonsea: glIdea("shader", {kind: "moonsea"}, false, "glow"),
    pinemist: glIdea("shader", {kind: "pinemist"}, false, "glow"),
    canopy: glIdea("shader", {kind: "canopy"}, false, "glow"),
    flurry: glIdea("shader", {kind: "flurry"}, false, "glow"),
    stainedglass: glIdea("shader", {kind: "stainedglass"}, false, "glow"),
    blackmarble: glIdea("shader", {kind: "blackmarble"}, false, "glow"),
    opart: glIdea("shader", {kind: "opart"}, false, "glow"),
    kaleido: glIdea("shader", {kind: "kaleido"}, false, "glow"),
    truchetflow: glIdea("shader", {kind: "truchetflow"}, false, "glow"),
    // ---- SET D ideas (end)
  });
  // live scene: the game is the background; only a light runs around the camera frame
  function LIVE_ACCENT(pal) {
    return (c, t) => {
      const cam = camRect(); if (!cam) return;
      const [x, y, w, h] = cam, per = 2 * (w + h), p = (t * 220) % per;
      const pt = (d) => d < w ? [x + d, y] : d < w + h ? [x + w, y + d - w] : d < 2 * w + h ? [x + w - (d - w - h), y + h] : [x, y + h - (d - 2 * w - h)];
      c.lineWidth = 4; c.lineCap = "round";
      for (let i = 0; i < 18; i++) {
        const [ax, ay] = pt((p + i * 6) % per), [bx, by] = pt((p + i * 6 + 6) % per);
        c.strokeStyle = rgba(pal.accent, i / 18); c.beginPath(); c.moveTo(ax, ay); c.lineTo(bx, by); c.stroke();
      }
    };
  }

  // ------------------------------------------------------------------ loop
  let last = 0, t0 = performance.now(), raf = 0, paused = false, blank = false;
  const FPS = {full: 30, light: 15, still: 15};
  const STILL_MS = 2500;  // "still": the background moves this long after a change, then the picture stays
  function frame(now) {
    raf = requestAnimationFrame(frame);
    const q = FPS[state.quality] ? state.quality : "full", fps = FPS[q];
    if (now - last < 1000 / fps - 2) return;
    if (idea && idea.ready && !idea.ready()) wakeAt = now;  // 3D background still loading
    if (q === "still" && !editing && now - wakeAt > STILL_MS) return;
    // Live without a camera frame (and own media): nothing to draw, so nothing is drawn
    const nothing = !idea || (scene === "live" && (!holes.length || q === "still"));
    if (nothing && blank) return;
    blank = nothing;
    const dt = Math.min(0.1, (now - (last || now)) / 1000);
    last = now;
    const t = (now - t0) / 1000;
    ctx.clearRect(0, 0, W, H);
    if (nothing) return;
    if (scene !== "live") {
      if (!idea.layer) ctx.drawImage(base || (base = makeBase(basePal)), 0, 0);
      else if (idea.ready && !idea.ready()) { ctx.fillStyle = basePal.bg; ctx.fillRect(0, 0, W, H); }  // 3D still loading
    }
    ctx.save(); try { idea(ctx, t, dt || 1 / fps); } catch (e) { /* never break the stream */ } ctx.restore();
    for (const r of holes) {  // camera / game stay see-through
      ctx.save(); ctx.beginPath();
      if (ctx.roundRect && holeRound) ctx.roundRect(r[0], r[1], r[2], r[3], holeRound); else ctx.rect(r[0], r[1], r[2], r[3]);
      ctx.clip(); ctx.clearRect(r[0], r[1], r[2], r[3]); ctx.restore();
    }
  }
  function loop() {  // exactly one loop, and none while the page is hidden or paused by the Studio
    cancelAnimationFrame(raf);
    if (!paused && document.visibilityState !== "hidden") { blank = false; raf = requestAnimationFrame(frame); }
  }
  document.addEventListener("visibilitychange", loop);

  // ------------------------------------------------------------------ editor: click to select, drag to move,
  // corner handles to resize, snapping to the centre / safe margins / other elements, arrow keys to nudge.
  let selId = null, selBox = null, guideBox = null, hook = null, drag = null;
  const SNAP = 10, MARGIN = 60;
  const elOf = (id) => (id ? ui.querySelector(`[data-el="${CSS.escape(id)}"]`) : null);
  const emit = (e) => { if (hook) { try { hook(e); } catch (x) { /* shell error must not break the page */ } } };
  function boxOf(el) {
    const r = el.getBoundingClientRect(), o = root.getBoundingClientRect();
    const k = o.width ? W / o.width : 1;  // page may be scaled by its host
    return {l: (r.left - o.left) * k, t: (r.top - o.top) * k, w: r.width * k, h: r.height * k};
  }
  function ensureEditorDom() {
    if (!selBox) {
      selBox = document.createElement("div"); selBox.id = "sel";
      selBox.innerHTML = '<b></b><i class="h tl" data-h="tl"></i><i class="h tr" data-h="tr"></i><i class="h bl" data-h="bl"></i><i class="h br" data-h="br"></i><i class="h l" data-h="l"></i><i class="h r" data-h="r"></i>';
      guideBox = document.createElement("div"); guideBox.id = "guides";
    }
    if (selBox.parentNode !== root) { root.appendChild(guideBox); root.appendChild(selBox); }
  }
  function drawSelection() {
    ensureEditorDom();
    const el = elOf(selId);
    if (!editing || !el) { selBox.style.display = "none"; return; }
    const b = boxOf(el);
    Object.assign(selBox.style, {display: "block", left: b.l + "px", top: b.t + "px", width: b.w + "px", height: b.h + "px"});
    selBox.classList.toggle("ov", !!wItem(selId));
    selBox.querySelector("b").textContent = elName(selId) + (el.classList.contains("hid") ? " (hidden)" : "");
  }
  function elName(id) {
    if (EL_NAMES[id]) return EL_NAMES[id];
    const ct = ((state.custom || {})[scene] || []).find((c) => c.id === id);
    return ct ? (ct.w ? (ct.name || ct.w) : "Text: " + (ct.text || "").slice(0, 18)) : id;
  }
  function select(id) {
    selId = id && elOf(id) ? id : null;
    drawSelection();
    emit({type: "select", id: selId, scene});
  }
  function curPos(id) {  // current model values of an element
    const o = lay(id);
    if (id === "cam") return {rect: camRect()};
    if (id === "game") return {rect: gameRect()};
    if (id === "chat") return {rect: chatRect()};
    const wi = wItem(id);
    if (wi) return {rect: wBox(wi)};
    if (id === "bar") { const s = +o.s || 1; return {y: o.y != null ? +o.y : ((state.bar || {}).pos === "top" ? 0 : H - 40 * s), s}; }
    const d = (DEF[scene] || {})[id] || [960, 540, .5];
    return {x: o.x != null ? +o.x : d[0], y: o.y != null ? +o.y : d[1], s: +o.s || 1};
  }
  function commit(id, patch) {
    state.layout = state.layout || {};
    const L = (state.layout[scene] = state.layout[scene] || {});
    L[id] = Object.assign({}, L[id] || {}, patch);
    build();
    drawSelection();
    emit({type: "change", id, scene});
  }
  function snapLines(b, skip) {  // candidate lines: canvas centre, safe margins, centres of the other elements
    const xs = [W / 2, MARGIN, W - MARGIN], ys = [H / 2, MARGIN, H - MARGIN];
    ui.querySelectorAll("[data-el]").forEach((el) => {
      if (el.dataset.el === skip || el.classList.contains("hid")) return;
      const o = boxOf(el);
      xs.push(o.l + o.w / 2); ys.push(o.t + o.h / 2);
    });
    return {xs, ys};
  }
  function snap(b, lines, free) {
    let dx = 0, dy = 0;
    const gx = [], gy = [];
    if (!free) {
      let best = SNAP + 1;
      for (const v of [b.l, b.l + b.w / 2, b.l + b.w]) for (const L of lines.xs) {
        const d = L - v; if (Math.abs(d) < Math.abs(best)) { best = d; }
      }
      if (Math.abs(best) <= SNAP) { dx = best; }
      best = SNAP + 1;
      for (const v of [b.t, b.t + b.h / 2, b.t + b.h]) for (const L of lines.ys) {
        const d = L - v; if (Math.abs(d) < Math.abs(best)) { best = d; }
      }
      if (Math.abs(best) <= SNAP) { dy = best; }
      const nb = {l: b.l + dx, t: b.t + dy, w: b.w, h: b.h};
      for (const v of [nb.l, nb.l + nb.w / 2, nb.l + nb.w]) for (const L of lines.xs) if (Math.abs(L - v) < 0.5) gx.push(L);
      for (const v of [nb.t, nb.t + nb.h / 2, nb.t + nb.h]) for (const L of lines.ys) if (Math.abs(L - v) < 0.5) gy.push(L);
    }
    guideBox.innerHTML = [...new Set(gx)].map((x) => `<i style="left:${x}px;top:0;width:1px;height:${H}px"></i>`).join("") +
      [...new Set(gy)].map((y) => `<i style="top:${y}px;left:0;height:1px;width:${W}px"></i>`).join("");
    return [dx, dy];
  }
  function pageXY(ev) {
    const o = root.getBoundingClientRect(), k = o.width ? W / o.width : 1;
    return [(ev.clientX - o.left) * k, (ev.clientY - o.top) * k];
  }
  root.addEventListener("pointerdown", (ev) => {
    if (!editing || ev.button !== 0) return;
    const handle = ev.target.closest && ev.target.closest("#sel .h");
    const el = handle ? elOf(selId) : ev.target.closest && ev.target.closest("[data-el]");
    if (!el) { select(null); return; }
    const id = el.dataset.el;
    if (id !== selId) select(id);
    ev.preventDefault();
    root.setPointerCapture && root.setPointerCapture(ev.pointerId);
    const p0 = pageXY(ev), box = boxOf(el);
    drag = {id, el, mode: handle ? handle.dataset.h : "move", p0, box, start: curPos(id), lines: snapLines(box, id), moved: false,
      size: wsizes.get(id)};
  });
  root.addEventListener("pointermove", (ev) => {
    if (!drag) return;
    const [px, py] = pageXY(ev);
    let dx = px - drag.p0[0], dy = py - drag.p0[1];
    if (!drag.moved && Math.hypot(dx, dy) < 3) return;
    drag.moved = true;
    const {id, el, start, box} = drag;
    if (drag.mode === "move") {
      if (id === "bar") dx = 0;
      const [sx, sy] = snap({l: box.l + dx, t: box.t + dy, w: box.w, h: box.h}, drag.lines, ev.altKey);
      dx += sx; dy += sy;
      if (start.rect) {
        const r = start.rect;
        drag.patch = {rect: [Math.round(r[0] + dx), Math.round(r[1] + dy), r[2], r[3]]};
        el.style.left = drag.patch.rect[0] + "px"; el.style.top = drag.patch.rect[1] + "px";
      } else if (id === "bar") {
        drag.patch = {y: Math.round(Math.max(0, Math.min(H - 20, start.y + dy)))};
        el.style.top = drag.patch.y + "px";
      } else {
        drag.patch = {x: Math.round(start.x + dx), y: Math.round(start.y + dy)};
        el.style.left = drag.patch.x + "px"; el.style.top = drag.patch.y + "px";
      }
    } else if (drag.mode === "l" || drag.mode === "r") {  // overlay: wider / narrower, the text keeps its size
      const r = start.rect, z = drag.size, left = drag.mode === "l";
      if (!z) return;
      const k = r[2] / z.uw, max = left ? r[0] + r[2] : W - r[0];
      const want = Math.max(k * z.um, Math.min(Math.max(max, r[2]), left ? r[0] + r[2] - px : px - r[0]));
      const lw = Math.max(z.um, Math.round(want / k / 4) * 4), w = Math.round(lw * k), x = left ? r[0] + r[2] - w : r[0];
      drag.lw = lw; drag.side = true; drag.patch = {rect: [x, r[1], w, r[3]]};
      el.style.left = x + "px"; el.style.width = w + "px";
      el.querySelector("iframe").dataset.lw = lw;
    } else if (start.rect) {  // resize a frame from the opposite corner, 16:9 unless Shift
      const r = start.rect, m = drag.mode;
      const ox = m.includes("l") ? r[0] + r[2] : r[0], oy = m.includes("t") ? r[1] + r[3] : r[1];
      const small = !!wItem(drag.id);  // overlays like the relative can be narrow
      let w = Math.max(small ? 80 : 160, Math.abs(px - ox)), h = Math.max(small ? 40 : 90, Math.abs(py - oy));
      if (drag.id === "chat" ? ev.shiftKey : small || !ev.shiftKey) { const ar = r[2] / r[3]; if (w / h > ar) h = w / ar; else w = h * ar; }
      w = Math.round(w); h = Math.round(h);
      const x = m.includes("l") ? ox - w : ox, y = m.includes("t") ? oy - h : oy;
      drag.patch = {rect: [Math.round(x), Math.round(y), w, h]};
      Object.assign(el.style, {left: x + "px", top: y + "px", width: w + "px", height: h + "px"});
    } else {  // scale around the anchor
      const ax = id === "bar" ? box.l : start.x != null ? start.x : box.l + box.w / 2;
      const ay = id === "bar" ? box.t : start.y;
      const d0 = Math.hypot(drag.p0[0] - ax, drag.p0[1] - ay) || 1, d1 = Math.hypot(px - ax, py - ay);
      const s = Math.max(0.2, Math.min(6, +(start.s * d1 / d0).toFixed(3)));
      drag.patch = {s};
      if (id === "bar") { el.style.transform = `scale(${s})`; el.style.width = W / s + "px"; }
      else el.style.transform = el.style.transform.replace(/scale\([^)]*\)/, `scale(${s})`);
    }
    drawSelection();
  });
  const endDrag = () => {
    if (!drag) return;
    const d = drag; drag = null;
    guideBox && (guideBox.innerHTML = "");
    if (d.side) {
      const it = wItem(d.id), r = d.patch.rect;
      if (it) it.lw = d.lw;
      r[3] = Math.round(parseFloat(d.el.style.height)) || r[3];
      if (d.start.rect[1] + d.start.rect[3] / 2 > H / 2) r[1] = d.start.rect[1] + d.start.rect[3] - r[3];
    }
    if (d.moved && d.patch) commit(d.id, d.patch);
  };
  root.addEventListener("pointerup", endDrag);
  root.addEventListener("pointercancel", endDrag);
  root.addEventListener("dblclick", (ev) => {
    if (!editing) return;
    const el = ev.target.closest && ev.target.closest("[data-el]");
    if (el) emit({type: "edit-text", id: el.dataset.el, scene});
  });
  document.addEventListener("keydown", (ev) => {
    if (!editing) return;
    if ((ev.ctrlKey || ev.metaKey) && /^[zy]$/i.test(ev.key)) {
      ev.preventDefault(); emit({type: ev.key.toLowerCase() === "y" || ev.shiftKey ? "redo" : "undo"}); return;
    }
    if (!selId) return;
    const step = ev.shiftKey ? 10 : 1, mv = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]}[ev.key];
    if (mv) {
      ev.preventDefault();
      const p = curPos(selId);
      if (p.rect) commit(selId, {rect: [p.rect[0] + mv[0], p.rect[1] + mv[1], p.rect[2], p.rect[3]]});
      else if (selId === "bar") commit(selId, {y: Math.max(0, p.y + mv[1])});
      else commit(selId, {x: p.x + mv[0], y: p.y + mv[1]});
    } else if (ev.key === "Delete" || ev.key === "Backspace") {
      ev.preventDefault(); emit({type: "delete", id: selId, scene});
    } else if (ev.key === "Escape") select(null);
  });
  window.addEventListener("resize", () => editing && drawSelection());

  // ------------------------------------------------------------------ scene changes (one page can follow the app's
  // current scene: /stream/program). A short wipe in the accent colour hides the swap.
  let swapping = false;
  function goScene(s, animate) {
    if (!SCENES.includes(s) || s === scene || swapping) return;  // while swapping: swap() takes the newest scene
    const swap = () => {
      swapping = false;
      if (FOLLOW && SCENES.includes(state.scene)) s = state.scene;
      if (s === scene) return;
      scene = s; ideaKey = ""; selId = null; build(); emit({type: "scene", scene});
    };
    if (!animate || editing) { swap(); return; }
    const w = document.createElement("div");
    w.className = "wipe"; w.innerHTML = "<i></i><i></i>";
    root.appendChild(w);
    swapping = true;
    setTimeout(swap, 380);
    setTimeout(() => w.remove(), 1000);
  }

  // ------------------------------------------------------------------ live settings from the app
  async function poll() {
    let v = -1;
    for (;;) {
      try {
        // only the page that follows the app holds a long request: a browser allows six at a time to one server
        const r = await fetch(`${BASE}/state.json${FOLLOW ? "?v=" + v : ""}`, {cache: "no-store"});
        const got = +(r.headers.get("X-Version") || 0);
        if (!FOLLOW || (r.status !== 200 && r.status !== 204)) await new Promise((ok) => setTimeout(ok, 2000));
        if (r.status === 200 && !(got && got === v)) {
          const s = await r.json();
          v = +(r.headers.get("X-Version") || s.version || 0);
          state = merge(JSON.parse(JSON.stringify(DEFAULT_STATE)), s);
          if (qs.get("theme")) state.theme = qs.get("theme");
          if (FOLLOW && state.scene !== scene) goScene(state.scene, true);
          build();
        }
      } catch (e) { await new Promise((ok) => setTimeout(ok, 2000)); }
    }
  }
  async function pollLive() {
    for (;;) {
      try {
        const r = await fetch(`${BASE}/live.json`, {cache: "no-store"});
        if (r.status === 200) { live = await r.json(); build(); }
      } catch (e) { /* app closed */ }
      await new Promise((ok) => setTimeout(ok, 5000));
    }
  }

  window.LTH_STREAM = {
    replace(s) {  // full state from an editor (keys may have been removed)
      state = merge(JSON.parse(JSON.stringify(DEFAULT_STATE)), JSON.parse(JSON.stringify(s || {})));
      build(); drawSelection();
    },
    pause(on) { if (paused !== !!on) { paused = !!on; loop(); } },  // the Studio's hidden editor page
    setScene(s, animate) { goScene(s, !!animate); },
    get scene() { return scene; },
    get state() { return state; },
    setEdit(on) { editing = !!on; build(); if (!on) select(null); else drawSelection(); },
    select(id) { select(id); },
    get selected() { return selId; },
    set hook(fn) { hook = fn; },
    elements() {
      return elementsFor(scene).map((id) => {
        const d = (DEF[scene] || {})[id];
        const hidden = id === "cam" ? !camRect() : id === "game" ? !gameRect() : id === "chat" ? isHidden("chat", true)
          : id === "bar" ? isHidden("bar", false) || !(state.bar || {}).show : isHidden(id, d && d[3]);
        const wi = wItem(id);
        return {id, name: elName(id), hidden: wi ? isHidden(id, false) : hidden, custom: !EL_NAMES[id], overlay: wi ? wi.w : ""};
      });
    },
    elementName: (id) => elName(id),
    defaults: () => JSON.parse(JSON.stringify(DEFAULT_STATE)),
    fonts: () => Object.keys(FONT_FILES).sort(),
    cameras,
    slWidget,
    overlaySize,  // called by the overlay pages (/w/<name>?fit=w)
    overlayInfo: (id) => { const it = wItem(id), z = wsizes.get(id); return it ? {rect: wBox(it), uw: z ? z.uw : +it.lw || 0, um: z ? z.um : 0} : null; },
    get cameraError() { return camErr; },
  };
  build();
  loop();
  if (!DEMO && !window.LTH_STATE) { poll(); pollLive(); }
})();
