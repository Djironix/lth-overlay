/* LTH Stream package: 3D and shader backgrounds (WebGL via three.js, bundled in lth3d.js).
   Every builder returns {canvas, render(t, dt) -> fade 0..1, dispose()}.
   Common opts: {pal, rng, width, height, shift: [x, y] px to move the subject away from the game frame}.
     circuit(opts + {track, mood: night|golden|wet|street})  lit circuit with elevation, cars, drone camera
     hologram(opts + {track})                                 holographic track model on a table
     grid(opts)                                               starting grid, five red lights, launch
     arena(opts + {logo, title})                              esports stage with rigs, LED wall, light beams
     shader(opts + {kind: chrome|aurora|silk})                full-screen GPU shaders */
(function () {
  "use strict";
  const TAU = Math.PI * 2;
  const smooth = (e0, e1, x) => { const t = Math.min(1, Math.max(0, (x - e0) / (e1 - e0))); return t * t * (3 - 2 * t); };

  // ------------------------------------------------------------------ shared plumbing
  function base(opts, bloomCfg, exposure) {
    const L3 = window.LTH3, THREE = L3.THREE;
    const W = opts.width || 1920, H = opts.height || 1080;
    const renderer = new THREE.WebGLRenderer({antialias: false, alpha: false, powerPreference: "high-performance"});
    renderer.setPixelRatio(1);
    renderer.setSize(W, H, false);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = exposure || 1.05;
    const scene = new THREE.Scene();
    const disposables = [];
    const keep = (x) => { disposables.push(x); return x; };
    const col = (hex) => new THREE.Color(hex);
    function canvasTex(w, h, draw, repeat) {
      const c = document.createElement("canvas"); c.width = w; c.height = h;
      draw(c.getContext("2d"), w, h);
      const t = new THREE.CanvasTexture(c);
      t.colorSpace = THREE.SRGBColorSpace;
      if (repeat) t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.anisotropy = 4;
      return keep(t);
    }
    const glowTex = canvasTex(128, 128, (g) => {
      const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
      gr.addColorStop(0, "rgba(255,255,255,1)"); gr.addColorStop(0.12, "rgba(255,244,225,0.9)");
      gr.addColorStop(0.4, "rgba(255,210,160,0.18)"); gr.addColorStop(1, "rgba(255,190,130,0)");
      g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
    });
    const softTex = canvasTex(128, 128, (g) => {
      const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
      gr.addColorStop(0, "rgba(255,255,255,0.9)"); gr.addColorStop(0.5, "rgba(255,255,255,0.25)"); gr.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
    });
    let composer = null, bloom = null, rt = null;
    function post(camera) {
      rt = new THREE.WebGLRenderTarget(W, H, {type: THREE.HalfFloatType, samples: 4});
      composer = new L3.EffectComposer(renderer, rt);
      composer.setPixelRatio(1); composer.setSize(W, H);
      composer.addPass(new L3.RenderPass(scene, camera));
      if (bloomCfg) { bloom = new L3.UnrealBloomPass(new THREE.Vector2(W / 2, H / 2), bloomCfg[0], bloomCfg[1], bloomCfg[2]); composer.addPass(bloom); }
      composer.addPass(new L3.OutputPass());
    }
    function shiftCam(cam) {
      const s = opts.shift || [0, 0];
      if (s[0] || s[1]) cam.setViewOffset(W, H, s[0], s[1], W, H);
    }
    let envRT = null;
    function env(strength) {
      if (envRT) return envRT.texture;
      const pm = new THREE.PMREMGenerator(renderer);
      envRT = pm.fromScene(new L3.RoomEnvironment(), 0.04);
      pm.dispose();
      return envRT.texture;
    }
    function dispose() {
      for (const d of disposables) { try { d.dispose(); } catch (e) { /* ignore */ } }
      try { if (rt) rt.dispose(); if (envRT) envRT.dispose(); if (bloom) bloom.dispose(); if (composer && composer.dispose) composer.dispose(); } catch (e) { /* ignore */ }
      scene.traverse((o) => { if (o.geometry) try { o.geometry.dispose(); } catch (e) { /* ignore */ } });
      renderer.dispose();
      try { renderer.forceContextLoss(); } catch (e) { /* ignore */ }
    }
    return {THREE, W, H, renderer, scene, keep, col, canvasTex, glowTex, softTex, post, shiftCam, env, dispose,
            render: (dt) => composer.render(dt), get bloom() { return bloom; }};
  }

  // GT-style car: side profile extruded to the car's width (+z forward), wheels, wing, head and tail lights
  function carKit(B, lightScale) {
    const {THREE, keep, glowTex} = B;
    const prof = [[2.32, 0.16], [2.36, 0.3], [2.1, 0.5], [1.3, 0.66], [0.55, 0.74], [-0.05, 1.12], [-0.95, 1.14],
                  [-1.75, 0.92], [-2.3, 0.88], [-2.34, 0.55], [-2.25, 0.2]];
    function extrude(pts, width, bevel) {
      const sh = new THREE.Shape(pts.map(([x, y]) => new THREE.Vector2(x, y)));
      const g = new THREE.ExtrudeGeometry(sh, {depth: width, bevelEnabled: true, bevelThickness: bevel, bevelSize: bevel, bevelSegments: 2, curveSegments: 4});
      g.translate(0, 0, -width / 2); g.rotateY(-Math.PI / 2);
      return keep(g);
    }
    const bodyGeo = extrude(prof, 1.78, 0.1);
    const glassGeo = extrude([[0.5, 0.76], [-0.05, 1.1], [-0.9, 1.12], [-1.6, 0.93], [-1.0, 0.8]], 1.52, 0.04);
    const wingGeo = keep(new THREE.BoxGeometry(1.95, 0.06, 0.42)); wingGeo.translate(0, 1.32, -2.05);
    const strutGeo = keep(new THREE.BoxGeometry(0.06, 0.4, 0.2)); strutGeo.translate(0, 1.1, -2.0);
    const wheelGeo = keep(new THREE.CylinderGeometry(0.34, 0.34, 0.3, 16)); wheelGeo.rotateZ(Math.PI / 2);
    const envT = B.env();
    const glassMat = keep(new THREE.MeshStandardMaterial({color: "#05070a", metalness: 0.9, roughness: 0.08, envMap: envT, envMapIntensity: 0.9}));
    const tyreMat = keep(new THREE.MeshStandardMaterial({color: "#0c0c0d", roughness: 0.85}));
    const darkMat = keep(new THREE.MeshStandardMaterial({color: "#111216", metalness: 0.4, roughness: 0.5, envMap: envT, envMapIntensity: 0.4}));
    const ls = lightScale == null ? 1 : lightScale;
    const headMat = keep(new THREE.PointsMaterial({map: glowTex, size: 4, color: new THREE.Color("#ffffff").multiplyScalar(2.5 * ls),
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending}));
    const tailMat = keep(new THREE.PointsMaterial({map: glowTex, size: 2.6, color: new THREE.Color("#ff1a10").multiplyScalar(3 * Math.max(0.5, ls)),
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending}));
    const headGeo = keep(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(-0.68, 0.52, 2.2), new THREE.Vector3(0.68, 0.52, 2.2)]));
    const tailGeo = keep(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(-0.72, 0.74, -2.38), new THREE.Vector3(0.72, 0.74, -2.38)]));
    return function make(color) {
      const grp = new THREE.Group();
      const mat = keep(new THREE.MeshStandardMaterial({color: new THREE.Color(color), metalness: 0.55, roughness: 0.28, envMap: envT, envMapIntensity: 0.8}));
      grp.add(new THREE.Mesh(bodyGeo, mat), new THREE.Mesh(glassGeo, glassMat), new THREE.Mesh(wingGeo, darkMat));
      for (const sx of [-0.6, 0.6]) { const st = new THREE.Mesh(strutGeo, darkMat); st.position.x = sx; grp.add(st); }
      for (const [wx, wz] of [[-0.86, 1.45], [0.86, 1.45], [-0.86, -1.42], [0.86, -1.42]]) {
        const w = new THREE.Mesh(wheelGeo, tyreMat); w.position.set(wx, 0.34, wz); grp.add(w);
      }
      grp.add(new THREE.Points(headGeo, headMat), new THREE.Points(tailGeo, tailMat));
      return grp;
    };
  }

  // closed centerline -> evenly spaced points (meters), with elevation, tangents and curvature
  function buildLine(THREE, track, r, elev) {
    let per = 0;
    const raw = track.pts;
    for (let i = 0; i < raw.length; i++) {
      const a = raw[i], b = raw[(i + 1) % raw.length];
      per += Math.hypot(b[0] - a[0], b[1] - a[1]);
    }
    const len = track.length_m || 4000, k = len / per;
    let cx = 0, cz = 0;
    for (const p of raw) { cx += p[0]; cz += p[1]; }
    cx /= raw.length; cz /= raw.length;
    const curve = new THREE.CatmullRomCurve3(raw.map((p) => new THREE.Vector3((p[0] - cx) * k, 0, (p[1] - cz) * k)), true, "centripetal");
    const N = Math.max(600, Math.round(len / 4));
    const pts = curve.getSpacedPoints(N).slice(0, N);
    const ph = [r() * TAU, r() * TAU, r() * TAU], A = (10 + len / 600) * (elev == null ? 1 : elev);
    pts.forEach((p, i) => {
      const u = i / N;
      p.y = A * (0.6 * Math.sin(TAU * u + ph[0]) + 0.3 * Math.sin(TAU * 2 * u + ph[1]) + 0.15 * Math.sin(TAU * 3 * u + ph[2]));
    });
    const tan = [], curv = [];
    for (let i = 0; i < N; i++) {
      const a = pts[(i - 1 + N) % N], b = pts[(i + 1) % N];
      tan.push(new THREE.Vector3().subVectors(b, a).normalize());
    }
    for (let i = 0; i < N; i++) {
      const a = tan[(i - 2 + N) % N], b = tan[(i + 2) % N];
      curv.push(Math.atan2(a.x * b.z - a.z * b.x, a.x * b.x + a.z * b.z) / (4 * len / N));  // signed 1/m
    }
    let ext = 0;
    for (const p of pts) ext = Math.max(ext, Math.abs(p.x), Math.abs(p.z));
    const step = len / N;
    const vmax = new Float32Array(N);  // safe speed from the curvature ahead
    for (let i = 0; i < N; i++) {
      let c = 0;
      for (let q = 0; q < Math.round(60 / step); q++) c = Math.max(c, Math.abs(curv[(i + q) % N]));
      vmax[i] = Math.min(78, Math.max(24, Math.sqrt(16 / Math.max(c, 1e-4))));
    }
    const posAt = (s, out) => {
      const f = ((s / step) % N + N) % N, i = Math.floor(f), j = (i + 1) % N;
      out.lerpVectors(pts[i], pts[j], f - i);
      return i;
    };
    return {pts, tan, curv, N, step, ext, len, vmax, posAt};
  }

  // ------------------------------------------------------------------ circuit: night / golden hour / wet / street
  function circuit(opts) {
    const mood = opts.mood || "night";
    const M = {
      night:  {bloom: [0.85, 0.55, 0.72], exp: 1.05, fog: 0.9, elev: 1, lamps: 75, lampCol: "#ffd9a0", road: 0.16, light: 1},
      golden: {bloom: [0.5, 0.6, 0.86], exp: 1.0, fog: 0.5, elev: 1, lamps: 0, lampCol: "#ffd9a0", road: 0.34, light: 0},
      wet:    {bloom: [1.0, 0.6, 0.62], exp: 1.05, fog: 1.25, elev: 0.8, lamps: 60, lampCol: "#d6e6ff", road: 0.06, light: 1.25},
      street: {bloom: [0.8, 0.55, 0.78], exp: 0.95, fog: 0.85, elev: 0.25, lamps: 48, lampCol: "#e8f0ff", road: 0.12, light: 1.05},
    }[mood];
    const B = base(opts, M.bloom, M.exp);
    const {THREE, scene, keep, col, canvasTex, glowTex} = B;
    const pal = opts.pal, r = opts.rng;
    const L = buildLine(THREE, opts.track, r, M.elev);
    // sky / background
    let bg;
    if (mood === "golden") {
      const top = col("#14203d"), mid = col("#5b3550"), hor = col(pal.accent).lerp(col("#ff8a3d"), 0.6);
      bg = hor.clone().multiplyScalar(0.55);
      const sky = new THREE.Mesh(keep(new THREE.SphereGeometry(L.ext * 9, 32, 16)), keep(new THREE.ShaderMaterial({
        side: THREE.BackSide, depthWrite: false, fog: false,
        uniforms: {uTop: {value: top}, uMid: {value: mid}, uHor: {value: hor}},
        vertexShader: "varying vec3 vP; void main(){ vP = normalize(position); gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }",
        fragmentShader: `uniform vec3 uTop; uniform vec3 uMid; uniform vec3 uHor; varying vec3 vP;
          void main(){ float y = vP.y; vec3 c = mix(uHor, uMid, smoothstep(0.0, 0.18, y)); c = mix(c, uTop, smoothstep(0.15, 0.6, y));
            if (y < 0.0) c = uHor*0.55; gl_FragColor = vec4(c,1.0); }`,
      })));
      scene.add(sky);
      const sunDir = new THREE.Vector3(Math.cos(r() * TAU), 0.06, Math.sin(r() * TAU)).normalize();
      const sun = new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints([sunDir.clone().multiplyScalar(L.ext * 8)])),
        keep(new THREE.PointsMaterial({map: glowTex, size: L.ext * 1.6, color: col("#ffd0a0").multiplyScalar(1.6), fog: false,
          transparent: true, depthWrite: false, blending: THREE.AdditiveBlending})));
      scene.add(sun);
      M.sun = sunDir;
    } else {
      bg = col(pal.bg).lerp(col(mood === "wet" ? "#04070d" : "#05070c"), mood === "wet" ? 0.5 : 0.35);
      scene.background = bg;
    }
    scene.fog = new THREE.FogExp2(bg, M.fog / L.ext);

    // lamps (their light is baked into vertex colours)
    const lamps = [];
    if (M.lamps) {
      const every = Math.max(8, Math.round(M.lamps / L.step));
      for (let i = 0; i < L.N; i += every) {
        const p = L.pts[i], t = L.tan[i], side = (i / every) % 2 ? 1 : -1;
        lamps.push({p: new THREE.Vector3(p.x - t.z * side * 13, p.y + 11, p.z + t.x * side * 13), foot: new THREE.Vector3(p.x - t.z * side * 6, p.y + 0.07, p.z + t.x * side * 6)});
      }
    }
    function lightAt(x, y, z) {
      let s = 0;
      for (const l of lamps) {
        const dx = x - l.p.x, dz = z - l.p.z, dy = y - l.p.y, d2 = dx * dx + dz * dz + dy * dy;
        if (d2 < 3600) s += 160 / (d2 + 90);
      }
      return Math.min(1.6, s * M.light);
    }

    // terrain (contour map), flat city ground for the street circuit
    const size = L.ext * 3.2, seg = mood === "street" ? 120 : 260;
    const tg = new THREE.PlaneGeometry(size, size, seg, seg);
    tg.rotateX(-Math.PI / 2);
    const pos = tg.attributes.position, tcol = new Float32Array(pos.count * 3);
    const nPh = [r() * 10, r() * 10, r() * 10];
    const far = (x, z) => mood === "street" ? -0.5 : 0.025 * L.ext * (Math.sin(x / L.ext * 3.1 + nPh[0]) * Math.cos(z / L.ext * 2.7 + nPh[1]) +
      0.5 * Math.sin((x + z) / L.ext * 6.3 + nPh[2])) + 6;
    function near(x, z, stepN) {
      let best = 1e12, by = 0;
      for (let i = 0; i < L.N; i += stepN) { const p = L.pts[i], dx = x - p.x, dz = z - p.z, d = dx * dx + dz * dz; if (d < best) { best = d; by = p.y; } }
      return [Math.sqrt(best), by];
    }
    const groundAt = (x, z) => { const [d, by] = near(x, z, 4); return by - 1.4 + (far(x, z) - by + 1.4) * smooth(22, 190, d); };
    for (let v = 0; v < pos.count; v++) {
      const x = pos.getX(v), z = pos.getZ(v), [d, by] = near(x, z, 2);
      const y = by - 1.4 + (far(x, z) - by + 1.4) * smooth(22, 190, d);
      pos.setY(v, y);
      const li = lightAt(x, y, z);
      tcol[v * 3] = li * 0.35; tcol[v * 3 + 1] = li * 0.3; tcol[v * 3 + 2] = li * 0.24;
    }
    tg.setAttribute("light", new THREE.BufferAttribute(tcol, 3));
    tg.computeVertexNormals();
    const sunDir = M.sun || new THREE.Vector3(-0.4, 1, 0.3).normalize();
    const terrainMat = keep(new THREE.ShaderMaterial({
      uniforms: {
        uBase: {value: mood === "golden" ? col("#3b2a22").lerp(col(pal.bg2), 0.3) : mood === "street" ? col("#101116") : col(pal.bg2).multiplyScalar(0.55)},
        uLine: {value: col(pal.accent)}, uFog: {value: bg}, uFogD: {value: M.fog / L.ext}, uStep: {value: 2.5},
        uMinor: {value: mood === "street" ? 0 : mood === "golden" ? 0.05 : 0.07}, uMajor: {value: mood === "street" ? 0 : mood === "golden" ? 0.12 : 0.2},
        uGrid: {value: mood === "street" ? 0.05 : 0.02}, uSun: {value: sunDir}, uSunCol: {value: mood === "golden" ? col("#ffb070") : col("#ffffff")},
        uSunA: {value: mood === "golden" ? 0.55 : 0.0},
      },
      vertexShader: `attribute vec3 light; varying vec3 vL; varying float vY; varying float vDepth; varying vec3 vN; varying vec2 vXZ;
        void main(){ vL=light; vY=position.y; vN=normal; vXZ=position.xz;
          vec4 mv=modelViewMatrix*vec4(position,1.0); vDepth=-mv.z; gl_Position=projectionMatrix*mv; }`,
      fragmentShader: `uniform vec3 uBase; uniform vec3 uLine; uniform vec3 uFog; uniform float uFogD; uniform float uStep;
        uniform float uMinor; uniform float uMajor; uniform float uGrid; uniform vec3 uSun; uniform vec3 uSunCol; uniform float uSunA;
        varying vec3 vL; varying float vY; varying float vDepth; varying vec3 vN; varying vec2 vXZ;
        void main(){
          vec3 n = normalize(vN);
          float shade = 0.55 + 0.45*clamp(dot(n, normalize(vec3(-0.4,1.0,0.3))),0.0,1.0);
          vec3 col = uBase*shade + vL*vec3(0.20,0.18,0.15) + uSunCol*uSunA*clamp(dot(n, uSun),0.0,1.0)*0.35;
          float h = vY/uStep; float w = fwidth(h);
          float line = 1.0 - smoothstep(0.0, w*1.4, abs(fract(h-0.5)-0.5));
          float major = 1.0 - smoothstep(0.0, w*1.6, abs(fract(h/5.0-0.5)-0.5)*5.0);
          col += uLine*(line*uMinor + major*uMajor);
          float g = 1.0 - smoothstep(0.0, fwidth(vXZ.x/40.0)*1.2, abs(fract(vXZ.x/40.0-0.5)-0.5));
          g = max(g, 1.0 - smoothstep(0.0, fwidth(vXZ.y/40.0)*1.2, abs(fract(vXZ.y/40.0-0.5)-0.5)));
          col += uLine*g*uGrid;
          float fd = uFogD*max(vDepth, 0.0); float f = 1.0 - exp(-fd*fd);
          gl_FragColor = vec4(mix(col, uFog, clamp(f,0.0,1.0)), 1.0);
        }`,
    }));
    scene.add(new THREE.Mesh(keep(tg), terrainMat));

    // track surface, lines, kerbs
    function ribbon(off0, off1, lift, colorFn, uvScale, y1) {
      const g = new THREE.BufferGeometry();
      const P = new Float32Array((L.N + 1) * 6), C = new Float32Array((L.N + 1) * 6), U = new Float32Array((L.N + 1) * 4), idx = [];
      for (let k = 0; k <= L.N; k++) {
        const i = k % L.N, p = L.pts[i], t = L.tan[i], nx = -t.z, nz = t.x;
        for (let s = 0; s < 2; s++) {
          const o = s ? off1 : off0, j = k * 2 + s;
          const x = p.x + nx * o, z = p.z + nz * o, y = p.y + (y1 != null && s ? y1 : lift);
          P[j * 3] = x; P[j * 3 + 1] = y; P[j * 3 + 2] = z;
          const c = colorFn(i, x, p.y, z, s);
          C[j * 3] = c[0]; C[j * 3 + 1] = c[1]; C[j * 3 + 2] = c[2];
          U[j * 2] = s; U[j * 2 + 1] = k * L.step / (uvScale || 1);
        }
        if (k < L.N) { const a = k * 2; idx.push(a, a + 2, a + 1, a + 1, a + 2, a + 3); }
      }
      g.setAttribute("position", new THREE.BufferAttribute(P, 3));
      g.setAttribute("color", new THREE.BufferAttribute(C, 3));
      g.setAttribute("uv", new THREE.BufferAttribute(U, 2));
      g.setIndex(idx);
      return keep(g);
    }
    const asphaltTex = canvasTex(256, 256, (g, w, h) => {
      g.fillStyle = "#2a2b2f"; g.fillRect(0, 0, w, h);
      const img = g.getImageData(0, 0, w, h), d = img.data;
      for (let i = 0; i < d.length; i += 4) { const n = (r() - 0.5) * 42; d[i] += n; d[i + 1] += n; d[i + 2] += n; }
      g.putImageData(img, 0, 0);
      g.fillStyle = "rgba(0,0,0,0.25)"; g.fillRect(w * 0.3, 0, w * 0.4, h);
    }, true);
    const HW = 7, sunlit = mood === "golden";
    const roadCol = (i, x, y, z) => {
      if (sunlit) { const n = 0.5 + 0.5 * Math.sin(i * 0.01); return [M.road + 0.12 * n, M.road + 0.05 * n, M.road - 0.02]; }
      const li = lightAt(x, y, z); return [M.road + li * 0.95, M.road + li * 0.88, M.road + 0.01 + li * 0.8];
    };
    const flat = {side: THREE.DoubleSide, polygonOffset: true};
    scene.add(new THREE.Mesh(ribbon(-HW, HW, 0.05, roadCol, 14),
      keep(new THREE.MeshBasicMaterial(Object.assign({map: asphaltTex, vertexColors: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2}, flat)))));
    const lineMat = keep(new THREE.MeshBasicMaterial(Object.assign({vertexColors: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3}, flat)));
    const lineCol = (i, x, y, z) => { const v = sunlit ? 0.85 : 0.42 + lightAt(x, y, z) * 0.55; return [v, v, v]; };
    scene.add(new THREE.Mesh(ribbon(-HW + 0.3, -HW + 0.7, 0.08, lineCol), lineMat));
    scene.add(new THREE.Mesh(ribbon(HW - 0.7, HW - 0.3, 0.08, lineCol), lineMat));
    const kerbTex = canvasTex(8, 64, (g) => { g.fillStyle = "#d81818"; g.fillRect(0, 0, 8, 32); g.fillStyle = "#f2f2f2"; g.fillRect(0, 32, 8, 32); }, true);
    kerbTex.magFilter = THREE.NearestFilter;
    const kerbMat = keep(new THREE.MeshBasicMaterial(Object.assign({map: kerbTex, vertexColors: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3}, flat)));
    const kCol = (i, x, y, z) => { const v = sunlit ? 0.9 : 0.3 + lightAt(x, y, z) * 0.75; return [v, v, v]; };
    if (mood !== "street") {
      for (const sgn of [1, -1]) {
        const g = ribbon(sgn > 0 ? HW : -HW - 1.6, sgn > 0 ? HW + 1.6 : -HW, 0.07, kCol, 6);
        const P = g.attributes.position.array;
        for (let k = 0; k <= L.N; k++) {
          if (L.curv[k % L.N] * -sgn > 0.004) continue;
          const a = k * 2, b = a + 1;  // collapse the kerb on straights
          P[b * 3] = P[a * 3]; P[b * 3 + 1] = P[a * 3 + 1]; P[b * 3 + 2] = P[a * 3 + 2];
        }
        scene.add(new THREE.Mesh(g, kerbMat));
      }
    }

    // street circuit: concrete walls, catch fences, buildings with lit windows, neon
    if (mood === "street") {
      const wallTex = canvasTex(16, 256, (g) => {
        for (let i = 0; i < 8; i++) { g.fillStyle = i % 2 ? "#e9e9ec" : pal.accent; g.fillRect(0, i * 32, 16, 32); }
      }, true);
      const wallMat = keep(new THREE.MeshBasicMaterial({map: wallTex, vertexColors: true, side: THREE.DoubleSide}));
      const wCol = (i, x, y, z) => { const v = 0.18 + lightAt(x, y, z) * 0.42; return [v, v, v]; };
      const fenceTex = canvasTex(64, 64, (g) => {
        g.strokeStyle = "rgba(200,210,225,0.5)"; g.lineWidth = 1.5;
        for (let i = -64; i < 128; i += 16) { g.beginPath(); g.moveTo(i, 0); g.lineTo(i + 64, 64); g.stroke(); g.beginPath(); g.moveTo(i + 64, 0); g.lineTo(i, 64); g.stroke(); }
      }, true);
      const fenceMat = keep(new THREE.MeshBasicMaterial({map: fenceTex, transparent: true, opacity: 0.22, side: THREE.DoubleSide, depthWrite: false}));
      for (const sgn of [1, -1]) {
        const off = sgn * (HW + 2.2);
        scene.add(new THREE.Mesh(ribbon(off, off, 0, wCol, 16, 1.15), wallMat));
        const fence = ribbon(off, off, 1.15, () => [1, 1, 1], 4, 4.6);
        scene.add(new THREE.Mesh(fence, fenceMat));
      }
      // buildings: instanced boxes along both sides, window pattern from a shader
      const spots = [];
      for (let i = 0; i < L.N; i += Math.max(4, Math.round(26 / L.step))) {
        for (const sgn of [1, -1]) {
          if (r() < 0.25) continue;
          const p = L.pts[i], t = L.tan[i], off = sgn * (30 + r() * 22);
          const x = p.x - t.z * off, z = p.z + t.x * off, w = 16 + r() * 18, d = 16 + r() * 18;
          const [dist] = near(x, z, 3);
          if (dist < 12 + Math.max(w, d) * 0.72) continue;
          spots.push({x, z, y: p.y - 1, w, d, h: 18 + Math.pow(r(), 1.6) * 120, rot: Math.atan2(t.x, t.z)});
        }
      }
      const bGeo = keep(new THREE.BoxGeometry(1, 1, 1)); bGeo.translate(0, 0.5, 0);
      const bMat = keep(new THREE.ShaderMaterial({
        uniforms: {uFog: {value: bg}, uFogD: {value: M.fog / L.ext}, uWarm: {value: col("#ffcf8a")}, uCool: {value: col("#bcd6ff")}},
        vertexShader: `varying vec3 vLoc; varying vec3 vScale; varying vec3 vN; varying float vDepth; varying float vSeed;
          void main(){
            vec3 sc = vec3(length(instanceMatrix[0].xyz), length(instanceMatrix[1].xyz), length(instanceMatrix[2].xyz));
            vLoc = position; vScale = sc; vN = normal; vSeed = instanceMatrix[3].x*0.131 + instanceMatrix[3].z*0.071;
            vec4 mv = modelViewMatrix * instanceMatrix * vec4(position,1.0); vDepth = -mv.z; gl_Position = projectionMatrix*mv; }`,
        fragmentShader: `uniform vec3 uFog; uniform float uFogD; uniform vec3 uWarm; uniform vec3 uCool;
          varying vec3 vLoc; varying vec3 vScale; varying vec3 vN; varying float vDepth; varying float vSeed;
          float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1,311.7)) + vSeed)*43758.5453); }
          void main(){
            vec3 col = vec3(0.025,0.028,0.035);
            if (abs(vN.y) < 0.5) {
              vec2 uv = abs(vN.x) > 0.5 ? vec2(vLoc.z*vScale.z, vLoc.y*vScale.y) : vec2(vLoc.x*vScale.x, vLoc.y*vScale.y);
              vec2 cell = floor(uv / vec2(3.2, 3.6)), f = fract(uv / vec2(3.2, 3.6));
              float win = step(0.18, f.x)*step(f.x, 0.82)*step(0.25, f.y)*step(f.y, 0.78);
              float h = hash(cell);
              vec3 wc = mix(uWarm, uCool, step(0.6, hash(cell + 7.0)));
              col += win * step(0.7, h) * wc * (0.22 + 0.3*hash(cell + 3.0));
              col += win * 0.012;
              if (vLoc.y*vScale.y < 2.5) col += vec3(0.02);
            }
            float fd = uFogD*max(vDepth, 0.0)*0.8; float fo = 1.0 - exp(-fd*fd);
            gl_FragColor = vec4(mix(col, uFog, clamp(fo,0.0,1.0)), 1.0);
          }`,
      }));
      const bInst = new THREE.InstancedMesh(bGeo, bMat, spots.length);
      const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), sv = new THREE.Vector3(), pv = new THREE.Vector3();
      spots.forEach((s, i) => {
        q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), s.rot);
        m4.compose(pv.set(s.x, s.y, s.z), q, sv.set(s.w, s.h, s.d));
        bInst.setMatrixAt(i, m4);
      });
      scene.add(bInst);
      // neon signs on some facades
      const signs = spots.filter(() => r() < 0.45);
      const sGeo = keep(new THREE.BoxGeometry(1, 1, 1));
      const sInst = new THREE.InstancedMesh(sGeo, keep(new THREE.MeshBasicMaterial({color: 0xffffff})), signs.length);
      signs.forEach((s, i) => {
        q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), s.rot);
        const vert = r() < 0.5, hgt = 6 + r() * Math.min(40, s.h - 10);
        m4.compose(pv.set(s.x, s.y + hgt, s.z), q, sv.set(vert ? 1.2 : s.w * 0.7, vert ? 8 + r() * 10 : 1.4, s.d + 0.4));
        sInst.setMatrixAt(i, m4);
        sInst.setColorAt(i, col(r() < 0.55 ? pal.accent : pal.accent2).multiplyScalar(2.2));
      });
      scene.add(sInst);
    }

    // lamp heads and poles
    if (lamps.length) {
      scene.add(new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints(lamps.map((l) => l.p))),
        keep(new THREE.PointsMaterial({map: glowTex, size: 34, color: col(M.lampCol), transparent: true, depthWrite: false,
          blending: THREE.AdditiveBlending}))));
      const poleGeo = keep(new THREE.CylinderGeometry(0.12, 0.16, 12, 6)); poleGeo.translate(0, -6.3, 0);
      const poles = new THREE.InstancedMesh(poleGeo, keep(new THREE.MeshBasicMaterial({color: "#2a2d33"})), lamps.length);
      const m4 = new THREE.Matrix4();
      lamps.forEach((l, i) => { m4.makeTranslation(l.p.x, l.p.y, l.p.z); poles.setMatrixAt(i, m4); });
      scene.add(poles);
    }
    // start / finish gantry in the accent colour
    {
      const p = L.pts[0], t = L.tan[0], nx = -t.z, nz = t.x;
      const bar = new THREE.Mesh(keep(new THREE.BoxGeometry(HW * 2 + 6, 0.6, 0.6)), keep(new THREE.MeshBasicMaterial({color: col(pal.accent).multiplyScalar(2.2)})));
      bar.position.set(p.x, p.y + 7.5, p.z); bar.rotation.y = Math.atan2(nx, nz) + Math.PI / 2;
      scene.add(bar);
      const legGeo = keep(new THREE.BoxGeometry(0.5, 7.5, 0.5)), legMat = keep(new THREE.MeshBasicMaterial({color: "#202228"}));
      for (const s of [-1, 1]) { const leg = new THREE.Mesh(legGeo, legMat); leg.position.set(p.x + nx * (HW + 3) * s, p.y + 3.75, p.z + nz * (HW + 3) * s); scene.add(leg); }
    }
    // stars (night moods)
    if (mood !== "golden") {
      const sp = [];
      for (let i = 0; i < 700; i++) { const a = r() * TAU, e = 0.08 + r() * 0.9, R = L.ext * 6; sp.push(new THREE.Vector3(Math.cos(a) * Math.cos(e) * R, Math.sin(e) * R, Math.sin(a) * Math.cos(e) * R)); }
      scene.add(new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints(sp)), keep(new THREE.PointsMaterial({color: "#c9d6ff", size: 1.6,
        sizeAttenuation: false, fog: false, transparent: true, opacity: mood === "wet" ? 0.25 : 0.7}))));
    }
    // light for the car paint
    scene.add(new THREE.HemisphereLight(sunlit ? 0xffd9b0 : 0x9fb4d8, 0x0a0a0a, sunlit ? 1.1 : 0.5));
    const key = new THREE.DirectionalLight(sunlit ? 0xffb27a : 0xffe2b8, sunlit ? 2.2 : 1.3);
    key.position.copy(sunDir).multiplyScalar(10); scene.add(key);

    // cars with light trails
    const makeCar = carKit(B, sunlit ? 0.35 : 1);
    const NC = 6, TRAIL = 26;
    const liveries = ["#e8e8ea", pal.accent, "#22252b", "#c21a1a", pal.accent2, "#2a62d8"];
    const cars = [];
    for (let c = 0; c < NC; c++) {
      const grp = makeCar(liveries[c % liveries.length]);
      scene.add(grp);
      const tgeo = keep(new THREE.BufferGeometry());
      const tp = new Float32Array(TRAIL * 6), tc = new Float32Array(TRAIL * 6), ti = [];
      for (let k = 0; k < TRAIL - 1; k++) { const a = k * 2; ti.push(a, a + 2, a + 1, a + 1, a + 2, a + 3); }
      tgeo.setAttribute("position", new THREE.BufferAttribute(tp, 3)); tgeo.setAttribute("color", new THREE.BufferAttribute(tc, 3)); tgeo.setIndex(ti);
      const trail = new THREE.Mesh(tgeo, keep(new THREE.MeshBasicMaterial({vertexColors: true, transparent: true, depthWrite: false,
        blending: THREE.AdditiveBlending, side: THREE.DoubleSide})));
      trail.frustumCulled = false;
      if (!sunlit) scene.add(trail);
      cars.push({grp, trail, tp, tc, s: c * 38 + r() * 10, lane: (r() - 0.5) * 6, hist: [], v: 50});
    }
    // wet: streaky reflections of lamps and car lights on the road, rain, spray
    let streaks = null, rain = null, spray = null;
    if (mood === "wet") {
      const stTex = canvasTex(32, 256, (g) => {
        const gr = g.createLinearGradient(0, 0, 0, 256);
        gr.addColorStop(0, "rgba(255,255,255,0)"); gr.addColorStop(0.45, "rgba(255,255,255,0.55)"); gr.addColorStop(0.5, "rgba(255,255,255,0.9)");
        gr.addColorStop(1, "rgba(255,255,255,0)");
        g.fillStyle = gr; g.fillRect(0, 0, 32, 256);
        const h = g.createLinearGradient(0, 0, 32, 0);
        h.addColorStop(0, "rgba(0,0,0,1)"); h.addColorStop(0.5, "rgba(0,0,0,0)"); h.addColorStop(1, "rgba(0,0,0,1)");
        g.globalCompositeOperation = "destination-out"; g.fillStyle = h; g.fillRect(0, 0, 32, 256);
      });
      const sGeo = keep(new THREE.PlaneGeometry(1, 1)); sGeo.rotateX(-Math.PI / 2);
      const n = lamps.length + NC * 2;
      streaks = new THREE.InstancedMesh(sGeo, keep(new THREE.MeshBasicMaterial({map: stTex, transparent: true, depthWrite: false,
        blending: THREE.AdditiveBlending, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4})), n);
      for (let i = 0; i < n; i++) streaks.setColorAt(i, i < lamps.length ? col(M.lampCol).multiplyScalar(0.8) : (i - lamps.length) % 2 ? col("#ff2010").multiplyScalar(1.2) : col("#ffffff").multiplyScalar(0.7));
      streaks.frustumCulled = false;
      scene.add(streaks);
      const RN = 2600, rp = new Float32Array(RN * 6);
      for (let i = 0; i < RN; i++) { const x = (r() - 0.5) * 140, y = r() * 60, z = (r() - 0.5) * 140; rp.set([x, y, z, x + 0.15, y - 1.6, z], i * 6); }
      const rg = keep(new THREE.BufferGeometry()); rg.setAttribute("position", new THREE.BufferAttribute(rp, 3));
      rain = new THREE.LineSegments(rg, keep(new THREE.LineBasicMaterial({color: col("#b9cbe6"), transparent: true, opacity: 0.32,
        depthWrite: false, blending: THREE.AdditiveBlending})));
      rain.frustumCulled = false;
      scene.add(rain);
      const SN = NC * 40, sp = new Float32Array(SN * 3), sc = new Float32Array(SN * 3);
      const sg = keep(new THREE.BufferGeometry());
      sg.setAttribute("position", new THREE.BufferAttribute(sp, 3)); sg.setAttribute("color", new THREE.BufferAttribute(sc, 3));
      spray = {pts: new THREE.Points(sg, keep(new THREE.PointsMaterial({map: B.softTex, size: 3.2, vertexColors: true, transparent: true,
        depthWrite: false, blending: THREE.AdditiveBlending}))), sp, sc, life: new Float32Array(SN), vel: new Float32Array(SN * 3), next: 0};
      spray.pts.frustumCulled = false;
      scene.add(spray.pts);
    }

    const tmp = new THREE.Vector3(), tmp2 = new THREE.Vector3();
    function moveCars(dt) {
      for (const car of cars) {
        const i = L.posAt(car.s, tmp);
        car.v += Math.max(-18, Math.min(9, (L.vmax[i] - car.v) * 2)) * dt;
        car.s += car.v * dt;
        const t = L.tan[i], nx = -t.z, nz = t.x;
        L.posAt(car.s + 3, tmp2); L.posAt(car.s, tmp);
        tmp.x += nx * car.lane; tmp.z += nz * car.lane; tmp2.x += nx * car.lane; tmp2.z += nz * car.lane;
        car.grp.position.copy(tmp); car.grp.lookAt(tmp2);
        car.fx = t.x; car.fz = t.z;
        car.hist.unshift([tmp.x - t.x * 2.4, tmp.y + 0.74, tmp.z - t.z * 2.4]);
        if (car.hist.length > TRAIL) car.hist.length = TRAIL;
        const h = car.hist;
        for (let k = 0; k < TRAIL; k++) {
          const e = h[Math.min(k, h.length - 1)], w = 0.09 * (1 - k / TRAIL), fade = Math.pow(1 - k / TRAIL, 2.2);
          for (let s = 0; s < 2; s++) {
            const j = (k * 2 + s) * 3;
            car.tp[j] = e[0]; car.tp[j + 1] = e[1] + (s ? w : -w); car.tp[j + 2] = e[2];
            car.tc[j] = 0.75 * fade; car.tc[j + 1] = 0.03 * fade; car.tc[j + 2] = 0.02 * fade;
          }
        }
        car.trail.geometry.attributes.position.needsUpdate = true;
        car.trail.geometry.attributes.color.needsUpdate = true;
        if (spray) for (let q = 0; q < 2; q++) {  // spray from the rear tyres
          const k = spray.next; spray.next = (k + 1) % spray.life.length;
          spray.life[k] = 1;
          spray.sp.set([tmp.x - t.x * 2.6 + (r() - 0.5) * 1.6, tmp.y + 0.3, tmp.z - t.z * 2.6 + (r() - 0.5) * 1.6], k * 3);
          spray.vel.set([-t.x * car.v * 0.25 + (r() - 0.5) * 3, 1.5 + r() * 2, -t.z * car.v * 0.25 + (r() - 0.5) * 3], k * 3);
        }
      }
      if (spray) {
        for (let k = 0; k < spray.life.length; k++) {
          if (spray.life[k] <= 0) { spray.sc[k * 3] = spray.sc[k * 3 + 1] = spray.sc[k * 3 + 2] = 0; continue; }
          spray.life[k] -= dt * 1.3;
          for (let a = 0; a < 3; a++) spray.sp[k * 3 + a] += spray.vel[k * 3 + a] * dt;
          const v = Math.max(0, spray.life[k]) * 0.16;
          spray.sc[k * 3] = v; spray.sc[k * 3 + 1] = v * 1.05; spray.sc[k * 3 + 2] = v * 1.15;
        }
        spray.pts.geometry.attributes.position.needsUpdate = true; spray.pts.geometry.attributes.color.needsUpdate = true;
      }
    }
    const m4 = new THREE.Matrix4(), qq = new THREE.Quaternion(), sv = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0);
    function wetFrame(dt) {
      if (!streaks) return;
      let i = 0;
      const place = (x, y, z, len, wid) => {
        const a = Math.atan2(cam.position.x - x, cam.position.z - z);
        qq.setFromAxisAngle(up, a);
        m4.compose(tmp2.set(x + Math.sin(a) * len * 0.35, y, z + Math.cos(a) * len * 0.35), qq, sv.set(wid, 1, len));
        streaks.setMatrixAt(i++, m4);
      };
      for (const l of lamps) place(l.foot.x, l.foot.y, l.foot.z, 30, 2.4);
      for (const c of cars) {
        const p = c.grp.position;
        place(p.x + c.fx * 3, p.y + 0.08, p.z + c.fz * 3, 9, 1.2);
        place(p.x - c.fx * 3, p.y + 0.08, p.z - c.fz * 3, 7, 1.1);
      }
      streaks.instanceMatrix.needsUpdate = true;
      const rp = rain.geometry.attributes.position.array;
      for (let k = 0; k < rp.length; k += 6) {
        rp[k + 1] -= 38 * dt; rp[k + 4] -= 38 * dt;
        if (rp[k + 4] < 0) { rp[k + 1] += 60; rp[k + 4] += 60; }
      }
      rain.geometry.attributes.position.needsUpdate = true;
      rain.position.set(cam.position.x, cam.position.y - 30, cam.position.z);
    }

    // camera: drone chase, high orbit, low tracking shot
    const cam = new THREE.PerspectiveCamera(42, B.W / B.H, 0.5, L.ext * 14);
    B.shiftCam(cam);
    const SHOT = 11, camPos = new THREE.Vector3(), camLook = new THREE.Vector3();
    let shotIdx = -1, side = 1;
    function shot(t, dt, first) {
      const n = Math.floor(t / SHOT), kind = n % 3, u = (t % SHOT) / SHOT;
      if (n !== shotIdx) { shotIdx = n; side = -side; first = true; }
      const lead = cars[shotIdx % NC];
      let px, lx;
      if (kind === 0) {
        const i = L.posAt(lead.s, tmp), t2 = L.tan[i];
        px = tmp.clone().addScaledVector(t2, -26).add(new THREE.Vector3(-t2.z * 7 * side, 9, t2.x * 7 * side));
        px.y = Math.max(px.y, groundAt(px.x, px.z) + 2.5);
        L.posAt(lead.s + 32, tmp2); lx = tmp2.clone();
      } else if (kind === 1) {
        const a = shotIdx * 1.7 + u * 0.45, R = L.ext * 0.8;
        px = new THREE.Vector3(Math.cos(a) * R, L.ext * (mood === "street" ? 0.38 : 0.3), Math.sin(a) * R);
        lx = new THREE.Vector3(0, 0, 0);
      } else {
        const i = L.posAt(lead.s, tmp), t2 = L.tan[i];
        px = tmp.clone().addScaledVector(t2, 10 - u * 20).add(new THREE.Vector3(-t2.z * 26 * side, 3.6, t2.x * 26 * side));
        px.y = Math.max(px.y, groundAt(px.x, px.z) + 1.6);
        lx = tmp.clone().addScaledVector(t2, 4).add(new THREE.Vector3(0, 0.8, 0));
      }
      if (first) { camPos.copy(px); camLook.copy(lx); }
      const k = 1 - Math.exp(-dt * (kind === 2 ? 8 : 3));
      camPos.lerp(px, k); camLook.lerp(lx, k);
      cam.position.copy(camPos); cam.lookAt(camLook);
      cam.fov = kind === 2 ? 30 : 42; cam.updateProjectionMatrix();
      return Math.min(1, Math.min(u * SHOT, (1 - u) * SHOT) / 0.45);
    }
    B.post(cam);
    for (let i = 0; i < 90; i++) moveCars(1 / 30);
    let first = true;
    return {
      canvas: B.renderer.domElement,
      render(t, dt) {
        dt = Math.min(0.05, dt);
        moveCars(dt);
        const f = shot(t, dt, first); first = false;
        wetFrame(dt);
        B.render(dt);
        return f;
      },
      dispose: B.dispose,
    };
  }

  // ------------------------------------------------------------------ hologram: the track as a glowing model on a table
  function hologram(opts) {
    const B = base(opts, [1.1, 0.5, 0.25], 1.0);
    const {THREE, scene, keep, col, glowTex} = B;
    const pal = opts.pal, r = opts.rng;
    const L = buildLine(THREE, opts.track, r, 1);
    const S = 1 / L.ext;  // normalise to about +-1
    scene.background = col(pal.bg).lerp(col("#000000"), 0.5);
    const lift = 0.14, ex = 3.2;
    const P = L.pts.map((p) => new THREE.Vector3(p.x * S, lift + p.y * S * ex, p.z * S));
    // table: polar grid and a sweeping scan
    const table = new THREE.Mesh(keep(new THREE.CircleGeometry(1.45, 96)), keep(new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      uniforms: {uC: {value: col(pal.accent)}, uT: {value: 0}},
      vertexShader: "varying vec2 vP; void main(){ vP = position.xy; gl_Position = projectionMatrix*modelViewMatrix*vec4(position,1.0); }",
      fragmentShader: `uniform vec3 uC; uniform float uT; varying vec2 vP;
        void main(){ float r = length(vP), a = atan(vP.y, vP.x);
          float ring = 1.0 - smoothstep(0.0, fwidth(r*8.0)*1.5, abs(fract(r*8.0-0.5)-0.5));
          float rad = 1.0 - smoothstep(0.0, fwidth(a*12.0/6.2832)*1.5, abs(fract(a*12.0/6.2832-0.5)-0.5));
          float edge = smoothstep(1.45, 1.38, r);
          float sweep = pow(max(0.0, cos(mod(a - uT*0.8, 6.2832)*0.5)), 40.0);
          float v = (ring*0.22 + rad*0.1)*edge + sweep*0.18*edge + smoothstep(1.43, 1.45, r)*smoothstep(1.46, 1.45, r)*0.8;
          gl_FragColor = vec4(uC*v, 1.0); }`,
    })));
    table.rotation.x = -Math.PI / 2;
    scene.add(table);
    // track as three sector tubes
    const sectCols = [col(pal.accent).multiplyScalar(1.6), col(pal.accent2).multiplyScalar(1.4), col(pal.fg).multiplyScalar(1.2)];
    for (let s = 0; s < 3; s++) {
      const a = Math.floor(L.N * s / 3), b = Math.floor(L.N * (s + 1) / 3);
      const seg = P.slice(a, b + 1);
      if (s === 2) seg.push(P[0]);
      const curve = new THREE.CatmullRomCurve3(seg);
      scene.add(new THREE.Mesh(keep(new THREE.TubeGeometry(curve, seg.length * 2, 0.0065, 6, false)), keep(new THREE.MeshBasicMaterial({color: sectCols[s]}))));
    }
    // shadow on the table and drop lines
    const shadow = P.map((p) => new THREE.Vector3(p.x, 0.002, p.z));
    scene.add(new THREE.LineLoop(keep(new THREE.BufferGeometry().setFromPoints(shadow)), keep(new THREE.LineBasicMaterial({color: col(pal.accent), transparent: true, opacity: 0.35}))));
    const drops = [];
    for (let i = 0; i < L.N; i += Math.max(3, Math.round(L.N / 140))) drops.push(new THREE.Vector3(P[i].x, 0, P[i].z), P[i]);
    scene.add(new THREE.LineSegments(keep(new THREE.BufferGeometry().setFromPoints(drops)), keep(new THREE.LineBasicMaterial({color: col(pal.accent),
      transparent: true, opacity: 0.18, blending: THREE.AdditiveBlending}))));
    // start line marker
    const sm = new THREE.Mesh(keep(new THREE.BoxGeometry(0.004, 0.09, 0.004)), keep(new THREE.MeshBasicMaterial({color: col("#ffffff").multiplyScalar(2)})));
    sm.position.set(P[0].x, P[0].y + 0.045, P[0].z); scene.add(sm);
    // cars: glowing dots with short trails
    const NC = 8, TR = 40;
    const cars = [];
    for (let c = 0; c < NC; c++) {
      const cc = c === 0 ? col(pal.accent2).multiplyScalar(3) : col(pal.fg).multiplyScalar(1.5 + r());
      const dot = new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3()])),
        keep(new THREE.PointsMaterial({map: glowTex, size: c === 0 ? 0.09 : 0.06, color: cc, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending})));
      const tg = keep(new THREE.BufferGeometry());
      const tp = new Float32Array(TR * 3), tc = new Float32Array(TR * 3);
      tg.setAttribute("position", new THREE.BufferAttribute(tp, 3)); tg.setAttribute("color", new THREE.BufferAttribute(tc, 3));
      const line = new THREE.Line(tg, keep(new THREE.LineBasicMaterial({vertexColors: true, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false})));
      line.frustumCulled = false;
      scene.add(dot, line);
      cars.push({dot, line, tp, tc, cc, s: c * L.len / NC * 0.35 + r() * 30, v: 50, hist: []});
    }
    // floating dust
    const dust = [];
    for (let i = 0; i < 400; i++) dust.push(new THREE.Vector3((r() - 0.5) * 3.4, r() * 1.2, (r() - 0.5) * 3.4));
    const dustP = new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints(dust)), keep(new THREE.PointsMaterial({color: col(pal.accent),
      size: 2, sizeAttenuation: false, transparent: true, opacity: 0.35, depthWrite: false, blending: THREE.AdditiveBlending})));
    scene.add(dustP);
    const tmp = new THREE.Vector3();
    const cam = new THREE.PerspectiveCamera(36, B.W / B.H, 0.01, 50);
    B.shiftCam(cam);
    B.post(cam);
    return {
      canvas: B.renderer.domElement,
      render(t, dt) {
        dt = Math.min(0.05, dt);
        table.material.uniforms.uT.value = t;
        for (const c of cars) {
          const i = L.posAt(c.s, tmp);
          c.v += Math.max(-18, Math.min(9, (L.vmax[i] - c.v) * 2)) * dt;
          c.s += c.v * dt * 1.0;
          const q = P[i], q2 = P[(i + 1) % L.N], f = ((c.s / L.step) % L.N + L.N) % L.N - i;
          const x = q.x + (q2.x - q.x) * f, y = q.y + (q2.y - q.y) * f, z = q.z + (q2.z - q.z) * f;
          c.dot.position.set(0, 0, 0);
          c.dot.geometry.attributes.position.setXYZ(0, x, y + 0.006, z); c.dot.geometry.attributes.position.needsUpdate = true;
          c.hist.unshift([x, y + 0.006, z]); if (c.hist.length > TR) c.hist.length = TR;
          for (let k = 0; k < TR; k++) {
            const e = c.hist[Math.min(k, c.hist.length - 1)], fd = Math.pow(1 - k / TR, 2);
            c.tp.set(e, k * 3); c.tc.set([c.cc.r * fd * 0.6, c.cc.g * fd * 0.6, c.cc.b * fd * 0.6], k * 3);
          }
          c.line.geometry.attributes.position.needsUpdate = true; c.line.geometry.attributes.color.needsUpdate = true;
        }
        dustP.rotation.y = t * 0.02;
        const a = t * 0.08, R = 2.45 + Math.sin(t * 0.05) * 0.25;
        cam.position.set(Math.cos(a) * R, 1.25 + Math.sin(t * 0.07) * 0.15, Math.sin(a) * R);
        cam.lookAt(0, 0.12, 0);
        B.render(dt);
        return 1;
      },
      dispose: B.dispose,
    };
  }

  // ------------------------------------------------------------------ starting grid: lights on one by one, lights out, launch
  function grid(opts) {
    const B = base(opts, [0.9, 0.5, 0.7], 1.05);
    const {THREE, scene, keep, col, canvasTex, glowTex} = B;
    const pal = opts.pal, r = opts.rng;
    const bg = col(pal.bg).lerp(col("#05070c"), 0.4);
    scene.background = bg;
    scene.fog = new THREE.FogExp2(bg, 0.0026);
    // straight: road, lines, grid slots, start line
    const roadTex = canvasTex(256, 256, (g, w, h) => {
      g.fillStyle = "#2b2c30"; g.fillRect(0, 0, w, h);
      const img = g.getImageData(0, 0, w, h), d = img.data;
      for (let i = 0; i < d.length; i += 4) { const n = (r() - 0.5) * 40; d[i] += n; d[i + 1] += n; d[i + 2] += n; }
      g.putImageData(img, 0, 0);
    }, true);
    roadTex.repeat.set(4, 120);
    const road = new THREE.Mesh(keep(new THREE.PlaneGeometry(18, 900)), keep(new THREE.MeshStandardMaterial({map: roadTex, roughness: 0.55, metalness: 0.1, color: "#9a9a9e"})));
    road.rotation.x = -Math.PI / 2; road.position.z = 300; scene.add(road);
    const ground = new THREE.Mesh(keep(new THREE.PlaneGeometry(1200, 1400)), keep(new THREE.MeshStandardMaterial({color: col(pal.bg2).multiplyScalar(0.6), roughness: 1})));
    ground.rotation.x = -Math.PI / 2; ground.position.set(0, -0.02, 300); scene.add(ground);
    const white = keep(new THREE.MeshBasicMaterial({color: "#e8e8ea"}));
    const addBox = (w, d, x, z, mat) => { const m = new THREE.Mesh(keep(new THREE.PlaneGeometry(w, d)), mat || white); m.rotation.x = -Math.PI / 2; m.position.set(x, 0.02, z); scene.add(m); return m; };
    addBox(0.35, 900, -8.6, 300); addBox(0.35, 900, 8.6, 300);
    const checker = canvasTex(64, 16, (g) => { for (let i = 0; i < 16; i++) for (let j = 0; j < 4; j++) { g.fillStyle = (i + j) % 2 ? "#111" : "#eee"; g.fillRect(i * 4, j * 4, 4, 4); } });
    checker.magFilter = THREE.NearestFilter;
    addBox(17, 1.6, 0, 8, keep(new THREE.MeshBasicMaterial({map: checker})));
    const SLOTS = [];
    for (let k = 0; k < 8; k++) {
      const x = k % 2 ? 3.2 : -3.2, z = -k * 8 - (k % 2 ? 4 : 0);
      SLOTS.push([x, z]);
      addBox(2.6, 0.25, x, z + 2.6); addBox(0.25, 1.2, x - 1.18, z + 2.0); addBox(0.25, 1.2, x + 1.18, z + 2.0);
    }
    // pit wall with lights, grandstand with crowd specks
    const wall = new THREE.Mesh(keep(new THREE.BoxGeometry(0.6, 1.2, 900)), keep(new THREE.MeshStandardMaterial({color: "#cfd2d8", roughness: 0.8})));
    wall.position.set(-11, 0.6, 300); scene.add(wall);
    const stand = new THREE.Mesh(keep(new THREE.BoxGeometry(14, 12, 260)), keep(new THREE.MeshStandardMaterial({color: "#16181d", roughness: 0.9})));
    stand.position.set(26, 6, 40); stand.rotation.z = 0.35; scene.add(stand);
    const crowd = [];
    for (let i = 0; i < 1400; i++) { const z = -90 + r() * 260, y = 1 + r() * 10; crowd.push(new THREE.Vector3(19.5 + y * 0.36 + r() * 0.5, y + 0.8, z)); }
    const crowdP = new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints(crowd)), keep(new THREE.PointsMaterial({color: col(pal.fg).multiplyScalar(0.6),
      size: 0.35, transparent: true, opacity: 0.8})));
    scene.add(crowdP);
    // floodlight towers
    const flood = [];
    for (let z = -120; z < 500; z += 70) for (const x of [-30, 34]) flood.push(new THREE.Vector3(x, 26, z));
    scene.add(new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints(flood)), keep(new THREE.PointsMaterial({map: glowTex, size: 40,
      color: col("#eaf1ff").multiplyScalar(1.4), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending}))));
    scene.add(new THREE.HemisphereLight(0xb8c8e8, 0x101010, 0.55));
    const key = new THREE.DirectionalLight(0xffffff, 1.0); key.position.set(-3, 10, 4); scene.add(key);
    // gantry with five pairs of red lights
    const gantry = new THREE.Group();
    gantry.add(new THREE.Mesh(keep(new THREE.BoxGeometry(18, 0.8, 0.8)), keep(new THREE.MeshStandardMaterial({color: "#1c1e23", roughness: 0.6}))));
    const lampOff = keep(new THREE.MeshBasicMaterial({color: "#2a0606"}));
    const lampOn = keep(new THREE.MeshBasicMaterial({color: col("#ff1a12").multiplyScalar(4)}));
    const housing = keep(new THREE.BoxGeometry(1.25, 2.9, 0.7)), bulb = keep(new THREE.CircleGeometry(0.46, 24));
    const bulbs = [];
    for (let i = 0; i < 5; i++) {
      const hx = (i - 2) * 1.6;
      const h = new THREE.Mesh(housing, keep(new THREE.MeshStandardMaterial({color: "#0d0e10", roughness: 0.7}))); h.position.set(hx, -1.5, 0); gantry.add(h);
      const pair = [];
      for (const by of [-0.9, -2.0]) { const b = new THREE.Mesh(bulb, lampOff); b.position.set(hx, by, -0.36); b.rotation.y = Math.PI; gantry.add(b); pair.push(b); }
      bulbs.push(pair);
    }
    for (const s of [-1, 1]) { const leg = new THREE.Mesh(keep(new THREE.BoxGeometry(0.6, 9, 0.6)), keep(new THREE.MeshStandardMaterial({color: "#1c1e23"}))); leg.position.set(s * 9.3, -4.1, 0); gantry.add(leg); }
    gantry.position.set(0, 8.6, 12); scene.add(gantry);
    const glowPts = [];
    for (let i = 0; i < 5; i++) for (const by of [-0.9, -2.0]) glowPts.push(new THREE.Vector3((i - 2) * 1.6, 8.6 + by, 11.5));
    const glowGeo = keep(new THREE.BufferGeometry().setFromPoints(glowPts));
    const glowCol = new Float32Array(glowPts.length * 3);
    glowGeo.setAttribute("color", new THREE.BufferAttribute(glowCol, 3));
    scene.add(new THREE.Points(glowGeo, keep(new THREE.PointsMaterial({map: glowTex, size: 3.2, vertexColors: true, transparent: true,
      depthWrite: false, blending: THREE.AdditiveBlending}))));
    // cars on the grid
    const makeCar = carKit(B, 0.25);
    const liveries = ["#e8e8ea", pal.accent, "#c21a1a", "#22252b", pal.accent2, "#2a62d8", "#e8e8ea", "#f39c12", "#16a085", "#8e44ad"];
    const cars = SLOTS.map(([x, z], k) => { const g = makeCar(liveries[k]); g.position.set(x, 0, z); scene.add(g); return {g, x, z, react: 0.12 + r() * 0.25, a: 10 + r() * 2.5}; });
    // launch smoke
    const SN = 300, sp = new Float32Array(SN * 3), sc = new Float32Array(SN * 3), life = new Float32Array(SN), vel = new Float32Array(SN * 3);
    const sg = keep(new THREE.BufferGeometry());
    sg.setAttribute("position", new THREE.BufferAttribute(sp, 3)); sg.setAttribute("color", new THREE.BufferAttribute(sc, 3));
    const smoke = new THREE.Points(sg, keep(new THREE.PointsMaterial({map: B.softTex, size: 3, vertexColors: true, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending})));
    smoke.frustumCulled = false; scene.add(smoke);
    let sn = 0;
    const cam = new THREE.PerspectiveCamera(34, B.W / B.H, 0.3, 1500);
    B.shiftCam(cam);
    B.post(cam);
    const LOOP = 15;
    let loopN = -1, hold = 1;
    return {
      canvas: B.renderer.domElement,
      render(t, dt) {
        dt = Math.min(0.05, dt);
        const n = Math.floor(t / LOOP), u = t % LOOP;
        if (n !== loopN) { loopN = n; hold = 0.4 + r() * 1.4; for (let i = 0; i < SN; i++) life[i] = 0; }
        const out = 6 + hold;
        for (let i = 0; i < 5; i++) {
          const on = u >= 2 + i && u < out;
          for (const b of bulbs[i]) b.material = on ? lampOn : lampOff;
          for (let k = 0; k < 2; k++) glowCol.set(on ? [2.2, 0.15, 0.1] : [0, 0, 0], (i * 2 + k) * 3);
        }
        glowGeo.attributes.color.needsUpdate = true;
        for (const c of cars) {
          const go = Math.max(0, u - out - c.react);
          c.g.position.z = c.z + 0.5 * c.a * go * go * (go < 4 ? 1 : 1);
          if (go > 0 && go < 0.8) for (let q = 0; q < 2; q++) {
            const k = sn; sn = (sn + 1) % SN; life[k] = 1;
            sp.set([c.x + (r() < 0.5 ? -0.86 : 0.86), 0.3, c.g.position.z - 1.5], k * 3);
            vel.set([(r() - 0.5) * 2, 0.8 + r(), -2 - r() * 2], k * 3);
          }
        }
        for (let k = 0; k < SN; k++) {
          if (life[k] <= 0) { sc[k * 3] = sc[k * 3 + 1] = sc[k * 3 + 2] = 0; continue; }
          life[k] -= dt * 0.5;
          for (let a = 0; a < 3; a++) sp[k * 3 + a] += vel[k * 3 + a] * dt;
          const v = Math.max(0, life[k]) * 0.12; sc[k * 3] = sc[k * 3 + 1] = sc[k * 3 + 2] = v;
        }
        sg.attributes.position.needsUpdate = true; sg.attributes.color.needsUpdate = true;
        // camera: low behind the grid, slow push; after the launch it lifts and follows the pack
        const after = Math.max(0, u - out);
        const z = -78 + Math.min(u, 7) * 0.9 + after * after * 0.5, y = 1.5 + after * 0.45;
        cam.position.set(1.4 + Math.sin(t * 0.25) * 0.4, y, z);
        cam.lookAt(0, 5.2 + after * 0.1, 12 + after * after * 2.0);
        B.render(dt);
        return Math.min(1, Math.min(u, LOOP - u) / 0.5);
      },
      dispose: B.dispose,
    };
  }

  // ------------------------------------------------------------------ esports arena: stage, sim rigs, LED wall, beams, crowd
  function arena(opts) {
    const B = base(opts, [0.95, 0.6, 0.66], 1.0);
    const {THREE, scene, keep, col, canvasTex, glowTex} = B;
    const pal = opts.pal, r = opts.rng;
    scene.background = col(pal.bg).lerp(col("#000000"), 0.55);
    scene.fog = new THREE.FogExp2(scene.background, 0.012);
    // LED wall with the logo and title
    const ledC = document.createElement("canvas"); ledC.width = 1600; ledC.height = 480;
    const ledTex = keep(new THREE.CanvasTexture(ledC)); ledTex.colorSpace = THREE.SRGBColorSpace;
    function drawLed(img) {
      const g = ledC.getContext("2d");
      const gr = g.createLinearGradient(0, 0, 1600, 480);
      gr.addColorStop(0, pal.bg2); gr.addColorStop(1, pal.bg);
      g.fillStyle = gr; g.fillRect(0, 0, 1600, 480);
      g.strokeStyle = pal.accent; g.globalAlpha = 0.25; g.lineWidth = 3;
      for (let i = -480; i < 1600; i += 60) { g.beginPath(); g.moveTo(i, 480); g.lineTo(i + 480, 0); g.stroke(); }
      g.globalAlpha = 1;
      if (img && img.width) { const h = 220, w = img.width * h / img.height; g.drawImage(img, 800 - w / 2, 60, w, h); }
      g.fillStyle = pal.fg; g.font = "700 96px Barlow, sans-serif"; g.textAlign = "center";
      g.fillText(String(opts.title || "").toUpperCase(), 800, img && img.width ? 410 : 280);
      g.fillStyle = "rgba(0,0,0,0.35)";  // LED pixel grid
      for (let y = 0; y < 480; y += 6) g.fillRect(0, y, 1600, 2);
      ledTex.needsUpdate = true;
    }
    drawLed(null);
    if (opts.logo) { const im = new Image(); im.onload = () => drawLed(im); im.src = opts.logo; }
    const led = new THREE.Mesh(keep(new THREE.PlaneGeometry(26, 7.8)), keep(new THREE.MeshBasicMaterial({map: ledTex, color: new THREE.Color(1.25, 1.25, 1.25)})));
    led.position.set(0, 7.4, -12); scene.add(led);
    // stage with an accent edge
    const stage = new THREE.Mesh(keep(new THREE.BoxGeometry(36, 1.4, 14)), keep(new THREE.MeshStandardMaterial({color: "#121317", roughness: 0.35, metalness: 0.4, envMap: B.env(), envMapIntensity: 0.4})));
    stage.position.set(0, 0.7, -6); scene.add(stage);
    const edge = new THREE.Mesh(keep(new THREE.BoxGeometry(36, 0.1, 0.1)), keep(new THREE.MeshBasicMaterial({color: col(pal.accent).multiplyScalar(1.6)})));
    edge.position.set(0, 1.42, 1.02); scene.add(edge);
    const floor = new THREE.Mesh(keep(new THREE.PlaneGeometry(200, 200)), keep(new THREE.MeshStandardMaterial({color: "#07080a", roughness: 0.25, metalness: 0.6, envMap: B.env(), envMapIntensity: 0.25})));
    floor.rotation.x = -Math.PI / 2; scene.add(floor);
    // six sim rigs: seat, wheel, triple screens
    const scrC = document.createElement("canvas"); scrC.width = 256; scrC.height = 96;
    { const g = scrC.getContext("2d"); const gr = g.createLinearGradient(0, 0, 0, 96); gr.addColorStop(0, "#5f86c4"); gr.addColorStop(0.5, "#c9d6e8"); gr.addColorStop(0.52, "#3c4048"); gr.addColorStop(1, "#24272c");
      g.fillStyle = gr; g.fillRect(0, 0, 256, 96); g.fillStyle = "#e8e8e8"; g.beginPath(); g.moveTo(100, 96); g.lineTo(124, 50); g.lineTo(132, 50); g.lineTo(156, 96); g.fill(); }
    const scrTex = keep(new THREE.CanvasTexture(scrC)); scrTex.colorSpace = THREE.SRGBColorSpace;
    const scrMat = keep(new THREE.MeshBasicMaterial({map: scrTex, color: new THREE.Color(1.3, 1.3, 1.3)}));
    const rigMat = keep(new THREE.MeshStandardMaterial({color: "#1a1b20", roughness: 0.5, metalness: 0.5}));
    const seatMat = keep(new THREE.MeshStandardMaterial({color: col(pal.accent).multiplyScalar(0.5), roughness: 0.6}));
    for (let i = 0; i < 6; i++) {
      const g = new THREE.Group(), x = (i - 2.5) * 5.4;
      const base = new THREE.Mesh(keep(new THREE.BoxGeometry(1.6, 0.25, 3.2)), rigMat); base.position.y = 0.12; g.add(base);
      const seat = new THREE.Mesh(keep(new THREE.BoxGeometry(1.0, 1.2, 0.35)), seatMat); seat.position.set(0, 0.9, 0.9); seat.rotation.x = -0.35; g.add(seat);
      const wheel = new THREE.Mesh(keep(new THREE.TorusGeometry(0.22, 0.04, 8, 24)), rigMat); wheel.position.set(0, 1.05, -0.6); wheel.rotation.x = -0.4; g.add(wheel);
      for (const a of [-1, 0, 1]) {
        const s = new THREE.Mesh(keep(new THREE.PlaneGeometry(1.25, 0.72)), scrMat);
        s.position.set(Math.sin(a * 0.75) * 1.25, 1.45, -1.3 + (1 - Math.cos(a * 0.75)) * 1.25); s.rotation.y = -a * 0.75;
        s.rotation.order = "YXZ"; g.add(s);
      }
      g.position.set(x, 1.4, -4.5); g.rotation.y = Math.PI; g.scale.setScalar(1.35); scene.add(g);
    }
    // light beams from the truss
    const beamGeo = keep(new THREE.ConeGeometry(1.7, 30, 32, 1, true)); beamGeo.translate(0, -15, 0);
    const beamMat = (c) => keep(new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
      uniforms: {uC: {value: c}},
      vertexShader: "varying float vY; varying vec3 vN; varying vec3 vV; void main(){ vY = position.y; vec4 mv = modelViewMatrix*vec4(position,1.0); vN = normalize(normalMatrix*normal); vV = normalize(-mv.xyz); gl_Position = projectionMatrix*mv; }",
      fragmentShader: "uniform vec3 uC; varying float vY; varying vec3 vN; varying vec3 vV; void main(){ float a = smoothstep(-30.0, 0.0, vY)*0.085; float rim = pow(clamp(1.0 - abs(dot(vN, vV)), 0.0, 1.0), 1.5); gl_FragColor = vec4(uC*a*(0.35 + rim), 1.0); }",
    }));
    const beams = [];
    const bc = [col(pal.accent), col(pal.accent2), col("#ffffff"), col(pal.accent), col(pal.accent2), col("#ffffff"), col(pal.accent), col(pal.accent2)];
    for (let i = 0; i < 8; i++) {
      const m = new THREE.Mesh(beamGeo, beamMat(bc[i].multiplyScalar(1.4)));
      m.position.set((i - 3.5) * 4.6, 22, -2 + (i % 2) * 3); scene.add(m);
      beams.push({m, ph: r() * TAU, sp: 0.25 + r() * 0.3});
    }
    const heads = beams.map((b) => b.m.position.clone());
    scene.add(new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints(heads)), keep(new THREE.PointsMaterial({map: glowTex, size: 3.2,
      color: new THREE.Color(2, 2, 2), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending}))));
    const truss = new THREE.Mesh(keep(new THREE.BoxGeometry(40, 0.5, 0.5)), rigMat); truss.position.set(0, 22.4, -0.5); scene.add(truss);
    // crowd silhouettes and phone lights
    const crowdGeo = keep(new THREE.CapsuleGeometry(0.28, 0.9, 4, 8)); crowdGeo.translate(0, 0.75, 0);
    const NCR = 420, crowd = new THREE.InstancedMesh(crowdGeo, keep(new THREE.MeshStandardMaterial({color: "#050506", roughness: 1})), NCR);
    const m4 = new THREE.Matrix4(), phones = [];
    for (let i = 0; i < NCR; i++) {
      const row = Math.floor(i / 42), x = (i % 42 - 21) * 0.95 + (r() - 0.5) * 0.4, z = 6 + row * 1.25 + r() * 0.3;
      m4.makeTranslation(x, row * 0.35, z); crowd.setMatrixAt(i, m4);
      if (r() < 0.06) phones.push(new THREE.Vector3(x + 0.2, row * 0.35 + 2.0, z - 0.2));
    }
    scene.add(crowd);
    const phoneP = new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints(phones)), keep(new THREE.PointsMaterial({map: glowTex, size: 0.7,
      color: new THREE.Color(1.6, 1.6, 1.8), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending})));
    scene.add(phoneP);
    // haze
    const haze = [];
    for (let i = 0; i < 60; i++) haze.push(new THREE.Vector3((r() - 0.5) * 40, 2 + r() * 14, -8 + r() * 14));
    scene.add(new THREE.Points(keep(new THREE.BufferGeometry().setFromPoints(haze)), keep(new THREE.PointsMaterial({map: B.softTex, size: 14,
      color: col(pal.accent).lerp(col("#ffffff"), 0.6).multiplyScalar(0.05), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending}))));
    scene.add(new THREE.HemisphereLight(0x8090b0, 0x050505, 0.6));
    const key = new THREE.DirectionalLight(col(pal.accent2).lerp(col("#ffffff"), 0.6), 1.2); key.position.set(4, 10, 8); scene.add(key);
    const cam = new THREE.PerspectiveCamera(40, B.W / B.H, 0.1, 400);
    B.shiftCam(cam);
    B.post(cam);
    const SHOT = 12;
    return {
      canvas: B.renderer.domElement,
      render(t, dt) {
        for (const b of beams) { b.m.rotation.z = Math.sin(t * b.sp + b.ph) * 0.55; b.m.rotation.x = Math.cos(t * b.sp * 0.8 + b.ph) * 0.35; }
        phoneP.material.opacity = 0.75 + Math.sin(t * 3) * 0.25;
        const n = Math.floor(t / SHOT), u = (t % SHOT) / SHOT;
        if (n % 2 === 0) { cam.position.set(-5 + u * 10, 8.5 + u * 1.0, 31 - u * 7); cam.lookAt(0, 5.5, -8); }
        else { cam.position.set(17 - u * 5, 4.2, 12 - u * 3); cam.lookAt(-3, 4.5, -8); }
        B.render(dt);
        return Math.min(1, Math.min(u * SHOT, (1 - u) * SHOT) / 0.45);
      },
      dispose: B.dispose,
    };
  }

  // ------------------------------------------------------------------ full-screen shaders
  const NOISE = `
    float sq(float x){ return x*x; }
    float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7)))*43758.5453); }
    float noise(vec2 p){ vec2 i = floor(p), f = fract(p); vec2 u = f*f*(3.0-2.0*f);
      return mix(mix(hash(i), hash(i+vec2(1,0)), u.x), mix(hash(i+vec2(0,1)), hash(i+vec2(1,1)), u.x), u.y); }
    float fbm(vec2 p){ float v = 0.0, a = 0.5; mat2 m = mat2(1.6, 1.2, -1.2, 1.6); for (int i = 0; i < 5; i++){ v += a*noise(p); p = m*p; a *= 0.5; } return v; }`;
  const FRAG = {
    chrome: `
      float height(vec2 p, float t){
        vec2 q = vec2(fbm(p + vec2(0.0, t)), fbm(p + vec2(5.2, 1.3) - t*0.8));
        return fbm(p + 1.6*q + vec2(t*0.3, -t*0.2)); }
      void main(){
        vec2 uv = gl_FragCoord.xy / uRes;
        vec2 p = uv * vec2(uRes.x/uRes.y, 1.0) * 0.55; float t = uT*0.035;
        float e = 0.012, h = height(p, t);
        float hx = height(p + vec2(e, 0.0), t), hy = height(p + vec2(0.0, e), t);
        vec3 n = normalize(vec3((h - hx)/e*0.4, (h - hy)/e*0.4, 1.0));
        vec3 rf = reflect(vec3(0.0, 0.0, -1.0), n);
        // studio environment: dark room, two soft-box strips, coloured rim lights
        float y = rf.y;
        vec3 envc = mix(uBg2*0.5, uFg*0.5, smoothstep(-0.6, 0.7, y));
        envc += uFg * 0.35 * smoothstep(0.12, 0.0, abs(y - 0.02));
        envc += uFg * 1.1 * smoothstep(0.08, 0.0, abs(y - 0.38));
        envc += uFg * 0.45 * smoothstep(0.05, 0.0, abs(y + 0.3));
        envc += uAc * 0.9 * pow(max(0.0, rf.x), 5.0);
        envc += uAc2 * 0.6 * pow(max(0.0, -rf.x), 6.0);
        float fres = pow(clamp(1.0 - n.z, 0.0, 1.0), 2.0);
        vec3 c = envc * (0.65 + 0.5*fres);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*1.2;
        gl_FragColor = vec4(c, 1.0); }`,
    aurora: `
      float ridge(float x, float s, float o){ return 1.0 - abs(fbm(vec2(x*s + o, o))*2.0 - 1.0); }
      void main(){
        vec2 uv = gl_FragCoord.xy / uRes; float t = uT;
        float asp = uRes.x / uRes.y;
        float waterY = 0.2;
        bool lake = uv.y < waterY;
        vec2 s = lake ? vec2(uv.x + 0.006*sin(uv.y*300.0 + t*1.5)*(waterY - uv.y)*5.0, 2.0*waterY - uv.y) : uv;
        vec3 sky = mix(uBg2*1.1, uBg*0.5, smoothstep(0.2, 1.0, s.y));
        vec2 sp = floor(s*uRes/1.5);
        float st = step(0.9965, hash(sp)) * smoothstep(0.35, 0.9, s.y) * (0.5 + 0.5*sin(t*2.0 + hash(sp + 3.0)*40.0));
        sky += vec3(st);
        vec3 au = vec3(0.0);
        for (int i = 0; i < 4; i++){
          float fi = float(i);
          float x = s.x*asp;
          float base = 0.5 + fi*0.07 + 0.16*(fbm(vec2(x*0.35 + t*0.02 + fi*3.1, fi*1.7)) - 0.5)*2.0 + 0.04*sin(x*1.3 + t*0.1 + fi);
          float d = s.y - base;
          float body = exp(-max(d, 0.0)*(5.0 + fi)) * smoothstep(-0.015, 0.0, d);
          float rays = pow(0.5 + 0.5*fbm(vec2(x*18.0 + fi*11.0, t*0.12 + fi)), 2.0);
          float mask = smoothstep(0.25, 0.75, fbm(vec2(x*0.6 - t*0.03 + fi*5.0, fi*2.3)));
          vec3 c = mix(uAc, uAc2, smoothstep(0.02, 0.28, d));
          au += c * body * (0.35 + 1.1*rays) * mask * (0.8 - fi*0.12);
        }
        vec3 c = sky + au;
        // mountain layers
        float m1 = waterY + 0.10 + 0.12*ridge(s.x*asp, 0.9, 1.3);
        float m2 = waterY + 0.03 + 0.07*ridge(s.x*asp, 1.8, 7.1);
        if (s.y < m1) c = mix(uBg*0.35, uBg2*0.4, 0.3) + au*0.05;
        if (s.y < m2) c = uBg*0.18;
        if (lake) { c *= 0.5; c += au*0.05; }
        gl_FragColor = vec4(c, 1.0); }`,
    silk: `
      float H(vec2 p, float t){
        return sin(p.x*1.6 + sin(p.y*1.2 + t)*1.8 + t*0.6)*0.55
             + sin(p.y*2.1 - p.x*0.8 + sin(p.x*1.1 - t*0.7)*1.5)*0.3
             + sin((p.x + p.y)*3.3 + t*0.9)*0.08; }
      void main(){
        vec2 uv = gl_FragCoord.xy / uRes;
        vec2 p = uv * vec2(uRes.x/uRes.y, 1.0) * 2.0; float t = uT*0.12;
        float e = 0.004, h = H(p, t);
        vec3 n = normalize(vec3((h - H(p + vec2(e, 0.0), t))/e*0.45, (h - H(p + vec2(0.0, e), t))/e*0.45, 1.0));
        vec3 l = normalize(vec3(-0.45, 0.55, 0.7));
        float dif = clamp(dot(n, l), 0.0, 1.0);
        float spec = pow(clamp(dot(reflect(-l, n), vec3(0.0, 0.0, 1.0)), 0.0, 1.0), 24.0);
        float sheen = pow(clamp(1.0 - n.z, 0.0, 1.0), 1.6);
        vec3 c = mix(uBg*0.6, uBg2*2.2, pow(dif, 1.4));
        c += uAc * sheen * 1.4 + uFg * spec * 0.55 + uAc2 * 0.12 * smoothstep(0.2, 0.9, h*0.5 + 0.5);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*1.0;
        gl_FragColor = vec4(c, 1.0); }`,
    // ---------------- ambient themes (calm, colourful, made to run for hours)
    mesh: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        p += 0.08*vec2(fbm(p*1.8 + t*0.04), fbm(p*1.8 - t*0.035 + 4.0));
        vec3 cols[5] = vec3[](uBg2*1.4, uAc, uAc2, uX1, uX2);
        vec3 c = vec3(0.0); float ws = 0.0;
        for (int i = 0; i < 5; i++){ float fi = float(i);
          vec2 q = vec2(0.5*asp + 0.46*asp*sin(t*0.06*(1.0 + fi*0.31) + fi*2.1), 0.5 + 0.44*cos(t*0.05*(1.0 + fi*0.27) + fi*1.3));
          float d = length(p - q); float w = 1.0/(d*d*d + 0.015); c += cols[i]*w; ws += w; }
        c /= ws;
        c = mix(c, uBg, 0.18 + 0.25*(1.0 - uv.y));
        c += (hash(gl_FragCoord.xy + fract(t)*91.0) - 0.5)*0.025;
        gl_FragColor = vec4(c, 1.0); }`,
    waves: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float x = uv.x*asp; float t = uT;
        vec3 c = mix(uBg, uBg2, uv.y);
        vec3 cols[6] = vec3[](uX3, uAc2*0.8, uX2, uAc, uX1, uAc2);
        for (int i = 0; i < 6; i++){ float fi = float(i);
          float y = 0.84 - fi*0.125 + 0.05*sin(x*(1.1 + fi*0.22) + t*(0.22 + fi*0.04) + fi*1.7) + 0.018*sin(x*3.3 - t*0.35 + fi*2.3);
          float m = smoothstep(y + 0.0025, y - 0.0025, uv.y);
          float shade = 0.62 + 0.38*smoothstep(y - 0.16, y, uv.y);
          vec3 lc = cols[i]*(0.55 + fi*0.08);
          c = mix(c, lc*shade, m);
          c += cols[i]*0.55*smoothstep(0.004, 0.0, abs(uv.y - y));
        }
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.6;
        gl_FragColor = vec4(c, 1.0); }`,
    satin: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 p = uv*vec2(uRes.x/uRes.y, 1.0); float t = uT;
        float a = p.x*1.25 + p.y*0.85;
        float w = a*5.5 + sin(p.y*2.0 + t*0.22)*1.9 + sin(p.x*1.1 - t*0.17)*1.5;
        float s = sin(w), sh = clamp(cos(w - 0.6), 0.0, 1.0);
        vec3 base = mix(uBg2*0.9, uBg2*2.0, 0.5 + 0.5*s);
        vec3 tint = mix(uAc, uX1, 0.5 + 0.5*sin(a*0.8 + t*0.05));
        tint = mix(tint, uAc2, 0.5 + 0.5*sin(a*0.35 - t*0.04));
        vec3 c = base + tint*(pow(sh, 2.5)*0.55 + pow(sh, 8.0)*0.45) + uFg*pow(sh, 40.0)*0.2;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.9;
        gl_FragColor = vec4(c, 1.0); }`,
    orbs: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        vec3 c = mix(uBg, uBg2, uv.y*0.8);
        vec3 cols[6] = vec3[](uAc, uAc2, uX1, uX2, uX3, uAc);
        for (int i = 0; i < 6; i++){ float fi = float(i);
          vec2 q = vec2(0.5*asp + 0.42*asp*sin(t*0.045*(1.0 + fi*0.21) + fi*1.9), 0.5 + 0.38*sin(t*0.037*(1.0 + fi*0.17) + fi*2.7));
          float r = 0.22 + 0.08*sin(t*0.1 + fi);
          float d = length(p - q);
          c += cols[i]*exp(-d*d/(r*r))*0.55; }
        c += (hash(gl_FragCoord.xy + fract(t)*37.0) - 0.5)*0.02;
        gl_FragColor = vec4(c, 1.0); }`,
    lava: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        float f = 0.0;
        for (int i = 0; i < 9; i++){ float fi = float(i);
          vec2 q = vec2(asp*(0.12 + 0.76*fract(fi*0.618 + 0.07*sin(t*0.05 + fi))), 0.5 + 0.55*sin(t*(0.05 + 0.017*fi) + fi*1.7));
          float r = 0.09 + 0.05*fract(fi*0.37);
          vec2 d = p - q; f += r*r/(dot(d, d) + 1e-4); }
        vec3 bg = mix(uBg, uBg2, uv.y);
        vec3 blob = mix(uAc, uX1, uv.y); blob = mix(blob, uAc2, smoothstep(1.4, 3.0, f)*0.6);
        float m = smoothstep(0.92, 1.08, f);
        vec3 c = mix(bg, blob, m) + blob*0.25*smoothstep(0.5, 1.0, f)*(1.0 - m);
        gl_FragColor = vec4(c, 1.0); }`,
    nebula: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 p = uv*vec2(uRes.x/uRes.y, 1.0)*1.4; float t = uT*0.02;
        vec2 q = vec2(fbm(p + t), fbm(p + vec2(3.1, 7.3) - t));
        float n = fbm(p + 2.2*q + vec2(t*2.0, -t));
        float n2 = fbm(p*2.3 - 1.4*q + 9.0);
        vec3 c = uBg;
        c = mix(c, uX3*1.5, smoothstep(0.25, 0.75, n));
        c = mix(c, uAc, smoothstep(0.5, 0.95, n)*0.75);
        c = mix(c, uAc2, smoothstep(0.55, 0.9, n2)*0.45);
        c += uX1*pow(clamp(n*n2*1.6, 0.0, 1.0), 3.0)*0.6;
        vec2 sp = floor(gl_FragCoord.xy/1.5);
        float st = step(0.997, hash(sp))*(0.6 + 0.4*sin(uT*2.0 + hash(sp + 1.0)*50.0));
        c += vec3(st)*0.9;
        gl_FragColor = vec4(c, 1.0); }`,
    lofi: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        vec3 c = mix(uX3*0.9, uBg, smoothstep(0.1, 1.0, uv.y));
        c = mix(c, uAc*0.55, smoothstep(0.5, 0.0, uv.y)*0.35);
        vec2 sp = floor(gl_FragCoord.xy/2.0);
        float st = step(0.996, hash(sp))*smoothstep(0.3, 0.8, uv.y)*(0.5 + 0.5*sin(t*1.5 + hash(sp + 2.0)*60.0));
        c += uAc2*st;
        vec2 mc = vec2(asp*0.78, 0.74); float d = length(p - mc), d2 = length(p - mc - vec2(0.035, 0.02));
        float moon = smoothstep(0.072, 0.068, d)*smoothstep(0.066, 0.07, d2);
        c += uAc2*exp(-d*7.0)*0.25; c = mix(c, uAc2*1.15, moon);
        for (int i = 0; i < 3; i++){ float fi = float(i);
          float cy = 0.62 - fi*0.13; float cl = fbm(vec2(p.x*1.6 + t*0.012*(fi + 1.0) + fi*5.0, fi*3.0));
          float band = smoothstep(0.09, 0.0, abs(uv.y - cy - (cl - 0.5)*0.12))*smoothstep(0.35, 0.7, cl);
          c = mix(c, mix(uX1, uAc, 0.4)*0.7 + 0.1, band*0.35); }
        float h1 = 0.2 + 0.07*fbm(vec2(p.x*1.2, 1.0)), h2 = 0.12 + 0.05*fbm(vec2(p.x*2.1 + 4.0, 2.0));
        if (uv.y < h1) c = mix(uX3*0.45, uBg*0.9, 0.5);
        if (uv.y < h2) { c = uBg*0.55; float w = step(0.985, hash(floor(gl_FragCoord.xy/4.0)))*step(uv.y, h2 - 0.01); c += uAc2*w*0.9; }
        gl_FragColor = vec4(c, 1.0); }`,
    rainglass: `
      vec3 lights(vec2 uv){
        float asp = uRes.x/uRes.y; vec3 c = mix(uBg, uBg2, uv.y);
        for (int i = 0; i < 3; i++){ float fi = float(i);
          vec2 g = uv*vec2(asp, 1.0)*(1.6 + fi*1.4) + vec2(uT*0.015*(fi + 1.0), 0.0);
          vec2 id = floor(g), f = fract(g) - 0.5; float h = hash(id + fi*7.3);
          vec2 o = vec2(hash(id + 3.1), hash(id + 5.7)) - 0.5;
          float d = length(f - o*0.5), r = 0.18 + 0.22*h;
          vec3 lc = h < 0.5 ? uAc : h < 0.75 ? uX1 : h < 0.9 ? uAc2 : uX2;
          c += lc*smoothstep(r, r*0.1, d)*step(0.5, h)*(0.3 + 0.1*fi); }
        return c; }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float t = uT;
        vec2 off = vec2(0.0); float wet = 0.0;
        vec2 g = uv*vec2(asp, 1.0)*14.0; vec2 id = floor(g), f = fract(g) - 0.5;
        float h = hash(id);
        if (h > 0.55) { vec2 cc = (vec2(hash(id + 1.3), hash(id + 2.7)) - 0.5)*0.5; float r = 0.1 + 0.18*hash(id + 4.1);
          vec2 d = f - cc; float l = length(d); if (l < r) { off = d/r*0.025; wet = 1.0; } }
        vec2 g2 = vec2(uv.x*asp*5.0, uv.y); float col = floor(g2.x); float hc = hash(vec2(col, 7.0));
        if (hc > 0.45) {
          float yy = fract(hc*13.0 - t*(0.04 + 0.06*hc)); float x = fract(g2.x) - 0.5 + 0.08*sin(uv.y*30.0 + hc*20.0);
          vec2 d = vec2(x*0.9, (uv.y - yy)*asp*5.0*0.9); float l = length(d);
          if (l < 0.22) { off = d/0.22*0.04; wet = 1.0; }
          float trail = smoothstep(0.06, 0.0, abs(x))*step(yy, uv.y)*smoothstep(yy + 0.25, yy, uv.y);
          wet = max(wet, trail*0.6);
        }
        vec3 c = lights(uv + off);
        c = mix(c*0.82, c*1.18 + 0.02, wet);
        gl_FragColor = vec4(c, 1.0); }`,
    foil: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 p = uv*vec2(uRes.x/uRes.y, 1.0); float t = uT;
        float crinkle = fbm(p*1.1 + vec2(t*0.03, -t*0.02));
        float h = fract(crinkle*1.6 + p.x*0.22 + p.y*0.12 + t*0.015);
        vec3 c4[4] = vec3[](uAc, uX1, uAc2, uX2);
        float k = h*4.0; int i0 = int(floor(k)) % 4; int i1 = (i0 + 1) % 4;
        vec3 irid = mix(c4[i0], c4[i1], smoothstep(0.0, 1.0, fract(k)));
        float sweep = exp(-sq((p.x - p.y*0.6) - mod(t*0.08, 3.0) + 0.6)*18.0);
        float sheen = 0.5 + 0.5*sin(crinkle*18.0 + t*0.2);
        vec3 c = mix(uBg*0.8, irid*0.65, 0.2 + 0.25*sheen) + irid*sweep*0.45;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.8;
        gl_FragColor = vec4(c, 1.0); }`,
    carbonglow: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        vec2 g = gl_FragCoord.xy/18.0; vec2 id = floor(g), f = fract(g);
        float tw = mod(id.x + id.y, 4.0) < 2.0 ? 1.0 : 0.0;
        float fib = tw > 0.5 ? sin(f.x*3.1416) : sin(f.y*3.1416);
        float gap = smoothstep(0.0, 0.08, min(min(f.x, 1.0 - f.x), min(f.y, 1.0 - f.y)));
        float lx = mod(t*0.07, 1.6) - 0.3;
        float light = exp(-sq((uv.x - uv.y*0.4) - lx)*14.0);
        float spec = (tw > 0.5 ? 0.6 : 1.0)*light;
        vec3 c = uBg2*(0.55 + 0.45*fib)*gap;
        c += uFg*spec*0.22*fib*gap;
        c += uAc*exp(-uv.y*5.0)*0.35 + uX1*exp(-(1.0 - uv.y)*7.0)*0.08;
        c = mix(c, uBg, 0.15);
        gl_FragColor = vec4(c, 1.0); }`,
    ink: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 p = uv*vec2(uRes.x/uRes.y, 1.0)*1.2; float t = uT*0.03;
        vec2 q = vec2(fbm(p + t), fbm(p + vec2(4.2, 1.7) - t));
        vec2 r = vec2(fbm(p + 3.5*q + vec2(1.7, 9.2) + t), fbm(p + 3.5*q + vec2(8.3, 2.8) - t));
        float n = fbm(p + 3.0*r);
        vec3 c = mix(uBg, uX3, smoothstep(0.2, 0.6, n));
        c = mix(c, uAc, smoothstep(0.62, 0.9, length(q))*0.55);
        c = mix(c, uAc2, smoothstep(0.55, 0.85, r.x)*0.6);
        c = mix(c, uX1, smoothstep(0.62, 0.9, n*r.y*1.6)*0.5);
        c *= 0.35 + 0.55*n;
        gl_FragColor = vec4(c, 1.0); }`,
    dunes: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float x = uv.x*asp; float t = uT;
        vec3 c = mix(uAc*0.9, uBg2*0.8, smoothstep(0.35, 1.0, uv.y));
        vec2 sun = vec2(asp*0.3, 0.62); c += uAc2*exp(-length(vec2(x, uv.y) - sun)*5.0)*0.5;
        vec3 cols[5] = vec3[](uX3*1.2, uX2, uX1, uAc*0.8, uX3*0.7);
        for (int i = 0; i < 5; i++){ float fi = float(i);
          float y = 0.55 - fi*0.1 + 0.06*sin(x*(0.8 + fi*0.3) + t*(0.03 + fi*0.012) + fi*2.0) + 0.03*sin(x*2.1 + fi);
          float slope = cos(x*(0.8 + fi*0.3) + t*(0.03 + fi*0.012) + fi*2.0);
          float m = smoothstep(y + 0.002, y - 0.002, uv.y);
          vec3 lc = cols[i]*(0.75 + 0.35*slope*smoothstep(y - 0.2, y, uv.y));
          c = mix(c, lc, m);
        }
        c += (hash(gl_FragCoord.xy + fract(t)*13.0) - 0.5)*0.03;
        gl_FragColor = vec4(c, 1.0); }`,
    ribbons: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float x = uv.x*asp; float t = uT;
        vec3 c = mix(uBg, uBg2, uv.y);
        vec3 cols[4] = vec3[](uAc, uX1, uAc2, uX2);
        for (int i = 0; i < 4; i++){ float fi = float(i);
          float y = 0.5 + 0.18*sin(x*(0.9 + fi*0.2) + t*(0.18 + fi*0.05) + fi*1.6) + 0.07*sin(x*2.3 - t*0.3 + fi*3.0);
          float wdt = 0.012 + 0.03*(0.5 + 0.5*sin(x*1.7 + t*0.25 + fi*2.0));
          float d = abs(uv.y - y);
          c += cols[i]*(exp(-d/wdt)*0.5 + exp(-d/(wdt*0.15))*0.6);
        }
        gl_FragColor = vec4(c, 1.0); }`,
    fireflies: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float t = uT;
        vec3 c = mix(uX3*1.3, uBg, smoothstep(0.0, 0.9, uv.y));
        c = mix(c, uX2*0.6, smoothstep(0.35, 0.0, uv.y)*0.6);
        for (int i = 0; i < 3; i++){ float fi = float(i);
          vec2 g = uv*vec2(asp, 1.0)*(5.0 + fi*3.0); vec2 id = floor(g), f = fract(g);
          float h = hash(id + fi*11.0); if (h < 0.4) continue;
          vec2 o = vec2(0.5 + 0.35*sin(t*(0.2 + h*0.3) + h*40.0), 0.5 + 0.35*cos(t*(0.17 + h*0.25) + h*23.0));
          float d = length(f - o); float pulse = 0.4 + 0.6*pow(0.5 + 0.5*sin(t*(0.8 + h) + h*60.0), 3.0);
          vec3 fc = h > 0.8 ? uAc2 : h > 0.6 ? uX1 : uAc;
          c += fc*(exp(-d*d*(260.0 - fi*60.0))*1.1 + exp(-d*d*70.0)*0.08)*pulse*(1.0 - fi*0.25); }
        gl_FragColor = vec4(c, 1.0); }`,
    embers: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float t = uT;
        vec3 c = mix(uBg2*1.2, uBg, smoothstep(0.0, 0.8, uv.y));
        c += uAc*exp(-uv.y*3.5)*0.45 + uX1*exp(-uv.y*8.0)*0.3;
        c += uX3*0.4*fbm(vec2(uv.x*3.0, uv.y*2.0 - t*0.08));
        for (int i = 0; i < 3; i++){ float fi = float(i);
          vec2 g = vec2(uv.x*asp*(6.0 + fi*4.0), uv.y*(3.0 + fi*2.0) - t*(0.25 + fi*0.12));
          vec2 id = floor(g), f = fract(g); float h = hash(id + fi*5.0); if (h < 0.55) continue;
          vec2 o = vec2(0.5 + 0.3*sin(t*1.3 + h*40.0 + uv.y*6.0), 0.5);
          float d = length((f - o)*vec2(1.0, 0.7));
          float life = smoothstep(1.0, 0.2, uv.y);
          vec3 ec = mix(uAc2, uX1, h);
          c += ec*exp(-d*d*(320.0 - fi*80.0))*1.3*life*(0.6 + 0.4*sin(t*7.0 + h*30.0)); }
        gl_FragColor = vec4(c, 1.0); }`,
    prism: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        vec3 c = mix(uBg, uBg2, uv.y*0.7);
        vec3 spec[5] = vec3[](uAc, uX1, uX2, uAc2, uX3);
        for (int i = 0; i < 3; i++){ float fi = float(i);
          float a = 0.6 + fi*0.45 + 0.15*sin(t*0.05 + fi*2.0);
          vec2 dir = vec2(cos(a), sin(a));
          float s = dot(p - vec2(asp*(0.2 + fi*0.3), 0.5), vec2(-dir.y, dir.x));
          for (int k = 0; k < 5; k++){ float fk = float(k);
            float off = (fk - 2.0)*0.018*(1.0 + 0.5*sin(t*0.1 + fi));
            c += spec[k]*exp(-sq((s - off)*14.0))*0.16; }
        }
        c += uFg*0.04*fbm(p*3.0 + t*0.02);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.7;
        gl_FragColor = vec4(c, 1.0); }`,
    flow: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 p = uv*vec2(uRes.x/uRes.y, 1.0)*1.3; float t = uT*0.04;
        float n = fbm(p + vec2(fbm(p + t), fbm(p - t + 3.0)));
        float v = n*14.0; float w = fwidth(v);
        float line = clamp(1.0 - abs(fract(v) - 0.5)*2.0/max(w*4.0, 1e-3), 0.0, 1.0);
        vec3 lc = mix(uAc, uAc2, smoothstep(0.3, 0.7, n)); lc = mix(lc, uX1, smoothstep(0.65, 0.85, n));
        vec3 c = mix(uBg, uBg2, uv.y*0.6) + lc*line*1.1;
        gl_FragColor = vec4(c, 1.0); }`,
    bokeh: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float t = uT;
        vec3 c = mix(uBg, uBg2, uv.y);
        vec3 cols[5] = vec3[](uAc, uAc2, uX1, uX2, uX3);
        for (int i = 0; i < 4; i++){ float fi = float(i);
          vec2 g = uv*vec2(asp, 1.0)*(2.2 + fi*1.4) + vec2(t*0.01*(fi + 1.0), t*0.018*(fi + 1.0));
          vec2 id = floor(g), f = fract(g) - 0.5; float h = hash(id + fi*9.1); if (h < 0.35) continue;
          vec2 o = (vec2(hash(id + 1.7), hash(id + 6.3)) - 0.5)*0.5;
          float d = length(f - o), r = 0.12 + 0.2*h;
          float disc = smoothstep(r, r - 0.015, d);
          float rim = smoothstep(r - 0.05, r - 0.01, d)*disc;
          vec3 bc = cols[int(h*5.0) % 5];
          c += bc*(disc*0.18 + rim*0.22)*(0.6 + 0.4*sin(t*0.3 + h*20.0))*(1.0 - fi*0.15); }
        gl_FragColor = vec4(c, 1.0); }`,
    plasma: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 p = uv*vec2(uRes.x/uRes.y, 1.0)*3.0; float t = uT*0.15;
        float v = sin(p.x + t) + sin(p.y*1.3 - t*0.8) + sin((p.x + p.y)*0.7 + t*1.1) + sin(length(p - vec2(2.5, 1.5))*1.6 - t*1.3);
        float k = (v + 4.0)/8.0;
        vec3 c4[4] = vec3[](uAc, uX1, uAc2, uX2);
        float s = k*4.0; int i0 = int(floor(s)) % 4; int i1 = (i0 + 1) % 4;
        vec3 c = mix(c4[i0], c4[i1], smoothstep(0.0, 1.0, fract(s)));
        c = mix(uBg, c, 0.72);
        vec2 q = uv - 0.5; c *= 1.0 - dot(q, q)*0.8;
        gl_FragColor = vec4(c, 1.0); }`,
    caustics: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 p = mod(uv*vec2(uRes.x/uRes.y, 1.0)*6.2832*0.45, 6.2832) - 250.0; float t = uT*0.25;
        vec2 i = p; float cc = 1.0, inten = 0.005;
        for (int n = 0; n < 5; n++){ float tt = t*(1.0 - 3.5/float(n + 1));
          i = p + vec2(cos(tt - i.x) + sin(tt + i.y), sin(tt - i.y) + cos(tt + i.x));
          cc += 1.0/length(vec2(p.x/(sin(i.x + tt)/inten), p.y/(cos(i.y + tt)/inten))); }
        cc /= 5.0; cc = 1.17 - pow(cc, 1.4);
        float l = pow(abs(cc), 8.0);
        float k = clamp(l, 0.0, 1.0);
        vec3 c = mix(uBg, uBg2*1.2, uv.y) + mix(uAc, uAc2, uv.y)*k*0.45 + uX1*k*0.08;
        gl_FragColor = vec4(c, 1.0); }`,
  };
  function shader(opts) {
    const kind = FRAG[opts.kind] ? opts.kind : "silk";
    const BLOOM = {aurora: [0.8, 0.6, 0.55], chrome: [0.35, 0.5, 0.85], ribbons: [0.7, 0.6, 0.45], fireflies: [0.8, 0.5, 0.4], embers: [0.8, 0.5, 0.45]};
    const B = base(opts, BLOOM[kind] || null, 1.0);
    const {THREE, scene, keep, col} = B;
    const pal = opts.pal;
    const mat = keep(new THREE.ShaderMaterial({
      uniforms: {uT: {value: 0}, uRes: {value: new THREE.Vector2(B.W, B.H)}, uBg: {value: col(pal.bg)}, uBg2: {value: col(pal.bg2)},
        uFg: {value: col(pal.fg)}, uAc: {value: col(pal.accent)}, uAc2: {value: col(pal.accent2)},
        uX1: {value: col(pal.x1 || pal.accent)}, uX2: {value: col(pal.x2 || pal.accent2)}, uX3: {value: col(pal.x3 || pal.bg2)}},
      vertexShader: "void main(){ gl_Position = vec4(position.xy, 0.0, 1.0); }",
      fragmentShader: "uniform float uT; uniform vec2 uRes; uniform vec3 uBg; uniform vec3 uBg2; uniform vec3 uFg; uniform vec3 uAc; uniform vec3 uAc2; uniform vec3 uX1; uniform vec3 uX2; uniform vec3 uX3;\n" + NOISE + FRAG[kind],
      depthTest: false, depthWrite: false,
    }));
    const quad = new THREE.Mesh(keep(new THREE.PlaneGeometry(2, 2)), mat);
    quad.frustumCulled = false;
    scene.add(quad);
    const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    B.post(cam);
    return {
      canvas: B.renderer.domElement,
      render(t, dt) { mat.uniforms.uT.value = t; B.render(dt); return 1; },
      dispose: B.dispose,
    };
  }

  window.LTH_SCENE3D = {circuit, night: circuit, hologram, grid, arena, shader};
})();
