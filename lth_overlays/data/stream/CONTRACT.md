# LTH Stream package — contract between the scene pages (JS) and the app (Python)

Scenes are HTML pages served by the app's existing local server (lth_overlays/obs.py, 127.0.0.1:<port>)
and added to OBS as Browser Sources, 1920x1080, transparent background.

## Files (lth_overlays/data/stream/)
- scene.html      one page for every scene; the scene comes from the URL (/stream/program follows state.scene)
- studio.html     the editor inside the app (Stream > Studio, Qt WebEngine): loads the state below, sends its changes
- logic.js        rules without DOM shared by both pages (state changes, undo, rectangles, links); tests/js runs it with
                  Node, tests/test_v093_stream.py checks that it agrees with the Python side
- engine.js       drawing + animations (canvas 2D) + DOM text + the on-screen editor + camera capture
- scene3d.js, lth3d.js   WebGL backgrounds (three.js bundle, MIT, licence at the end of lth3d.js)
- themes.js       108 themes: `window.LTH_THEMES = [{id, name, idea, palette:{..., x1, x2, x3}, font, frame, cat}]`
- layout.json     fixed rectangles (1920x1080 coords) the app needs for OBS automation (see below)
- tracks/*.json   track outlines for animations: {"name": "...", "pts": [[x,y],...]} normalised 0..1
- thumbs/<theme>.jpg   480x270 preview of the "starting" scene per theme (for the Stream tab gallery)

## URLs the app must serve (GET)
Requests made by other web pages (Sec-Fetch-Site cross-site / same-site, or a foreign Origin) get 403; opening a page in a
tab from a link is fine, putting it in a frame isn't (CSP frame-ancestors 'self', Cross-Origin-Resource-Policy same-origin).
- /stream/program            -> scene.html, follows state.scene with a wipe (the one browser source in OBS)
- /stream/studio?k=<key>     -> studio.html; the key is new on every start and only the app knows it, a browser gets 403
- /stream/preview            -> /stream/program?preview=1 scaled down to the window (Stream Control)
- /stream/media/<scene>      -> the streamer's own image / video for that scene (HTTP Range supported)
- /stream/<scene>            -> scene.html   scene in: intro | starting | live | brb | outro
                                (query passthrough; ?theme=<id> forces a theme, ?demo=1 sample data)
- /stream/assets/<file>      -> any file from data/stream (js, json, jpg, png); 404 outside it
- /stream/fonts/<file>       -> file from lth_overlays/data/fonts
- /stream/logo               -> user logo file (brand.logo) or placeholder-logo.png; PNG, JPG, GIF or WEBP
- /stream/state.json?v=<n>   -> current state (below). Long-poll: if v == current version, hold up to 25 s
                                and return as soon as it changes (or 204 on timeout). Header X-Version.
- /stream/live.json          -> live stream info for header/footer bars (below), poll every 5 s
- /stream/feed.json          -> Studio, Live: live.json + {"chat": {configured, status, messages: [{id, t, p, a, c, x, k}]},
                                "events": [newest first, up to 40], "has_token"}
- /stream/widgets.json       -> LTH overlays that can be put on a screen: [{name, title, cat, w, h}]
- /w/<widget>?fit=w          -> one LTH overlay (iframe in a scene), as wide as the frame; /f/<widget>.png its picture

## State (config.data["stream_pkg"], defaults filled by the app)
{
  "version": 12,                    // bumped by the app on every change
  "theme": "trackmap-gold",
  "scene": "starting",              // scene currently on air (the Stream tab's buttons)
  "brand": {"title": "LTH Racing", "subtitle": "iRacing", "logo": "", "accent": "", "accent2": "",
            "socials": ["twitch.tv/lthracing", "youtube.com/@lthracing", "discord.gg/..."]},
  "texts": {"intro": "", "starting": "Starting soon", "brb": "Be right back", "outro": "Thanks for watching",
            "live_tag": "LIVE"},
  "camera": {"show": true, "name": "Ignas", "corner": "br", "size": "m"},   // corner tl|tr|bl|br, size s|m|l
  "countdown": {"end_ms": 0},       // epoch ms when "starting" countdown ends; 0 = no countdown
  "bar": {"show": true, "pos": "bottom", "items": ["viewers", "last_donation", "top_donor", "last_follow"]},
  "streamlabs": {"alert_set", "alert_bad", "chat_set", "chat_bad"},  // is there a link / is it a wrong one. The links
                                    // and the socket token are secret and never leave the app (OBS gets them by websocket)
  "layout": {scene: {elementId: {x, y, s, hidden} | {rect: [x, y, w, h], hidden}}},   // editor overrides
  "style": {elementId: {color, accent, panel, panelA, font, opacity, dir}},
  "custom": {scene: [{id, text} |           // free text added in the studio
                     {id, w, name, lw}]},   // LTH overlay: box = its width, height follows the content, lw = width in app units
  "goal": {"title", "target", "raised", "currency", "raised_edit"},   // element id "goal", hidden by default
  "game_frame": "ui" | "screen",            // what OBS shows in the game frame off air
  "quality": "full" | "light" | "still",    // animated background
  "media": {scene: {file, kind: image|video, fit: cover|contain, loop, sound, volume, graphics}},
}
camera also has source ("lth" = the page opens the webcam, OBS must run with --enable-media-stream; "obs" = OBS
camera source), device (browser deviceId) and mirror. brand.palette overrides bg, bg2, fg, dim, accent, accent2, x1..x3.
Element ids: logo title sub msg socials brand headline count bug game cam bar chat alerts, plus custom text ids.

## POST (Host/Origin must be this server; header X-LTH-Studio: the key from the Studio's address)
- /stream/state.json   what changed, as a JSON merge patch (RFC 7396: null removes a key, lists are whole)
                       -> {ok, version, state}. The Studio never sends its whole state: a save or an Undo must not put
                       back what the app changed. On-air keys (scene, countdown, game_frame) go only when pressed.
                       {"streamlabs": {"alert_url" | "chat_url": "..."}} replaces a link, "" removes it.
- /stream/logo         PNG/JPEG/GIF/WEBP bytes -> {ok, logo}
- /stream/media?scene=<s>[&clear=1]   image or MP4/WEBM bytes, up to 300 MB -> {ok, media}
- /stream/devices      {"cameras": [{id, name}]} from the page after it opened the camera; no key (OBS sends it too), JSON only
accent / accent2 empty = theme colours.

## Live info (/stream/live.json)
{"viewers": 37 | null, "viewers_by": {"twitch", "youtube"}, "last_donation": {"name": "...", "amount": "5.00 EUR"} | null,
 "top_donor": {"name": "...", "amount": "..."} | null, "last_follow": "name" | null,
 "last_sub": "name" | null, "live": true|false}
Sources: Twitch viewers via https://decapi.me/twitch/viewercount/<channel> (same service chat.py already uses);
donations / follows / subs via the Streamlabs Socket API token (official: Streamlabs > Settings > API Settings >
API Tokens > Socket API Token), socket.io at sockets.streamlabs.com. They stay for the next stream (config "stream_live").
Nothing here is invented: missing data = null, the page hides that item.

## layout.json (camera and game holes; the page leaves them transparent and frames them)
{
  "canvas": [1920, 1080],
  "camera": {"s": [384, 216], "m": [480, 270], "l": [640, 360], "margin": 40},   // corner from state.camera
  "scenes": {
    "starting": {"game": [560, 300, 800, 450]},      // small framed game preview in the middle
    "brb":      {"game": [560, 300, 800, 450]},
    "live":     {"game": null},                       // full screen game under the overlay
    "intro":    {"game": null}, "outro": {"game": null}
  }
}
The app's OBS automation places the camera source and the game capture exactly into these rectangles.
