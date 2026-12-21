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
    // ---- SET A (begin)
    // retro / pop themes (set A)
    vhstape: `
      vec3 vhsScene(vec2 p, float t, float asp){
        vec3 c = mix(uBg2*0.8, uBg*0.6, smoothstep(0.0, 1.0, p.y));
        vec2 q1 = vec2(asp*(0.5 + 0.40*sin(t*0.05)), 0.24 + 0.08*sin(t*0.07));
        vec2 q2 = vec2(asp*(0.5 + 0.44*sin(t*0.04 + 2.0)), 0.80 + 0.08*cos(t*0.05));
        vec2 q3 = vec2(asp*(0.5 + 0.46*cos(t*0.033 + 1.0)), 0.5 + 0.25*sin(t*0.045 + 4.0));
        vec2 q4 = vec2(asp*(0.5 + 0.45*cos(t*0.027 + 3.0)), 0.45 + 0.3*cos(t*0.038 + 1.5));
        c += uAc*0.42*exp(-dot(p - q1, p - q1)*5.0);
        c += uAc2*0.34*exp(-dot(p - q2, p - q2)*6.0);
        c += uX1*0.26*exp(-dot(p - q3, p - q3)*7.0);
        c += uX2*0.32*exp(-dot(p - q4, p - q4)*6.0);
        // soft neon streaks near top and bottom edges
        c += uAc2*0.35*exp(-sq((p.y - 0.93)*60.0))*smoothstep(0.2, 0.9, sin(p.x*1.7 + t*0.08)*0.5 + 0.5);
        c += uAc*0.35*exp(-sq((p.y - 0.09)*55.0))*smoothstep(0.2, 0.9, sin(p.x*1.3 - t*0.06 + 2.0)*0.5 + 0.5);
        // on-screen display: play triangle top right
        vec2 o = p - vec2(asp - 0.11, 0.905);
        float tri = smoothstep(0.002, 0.0, max(abs(o.y) - (0.018 - o.x)*0.55, -o.x - 0.018))*step(o.x, 0.018);
        float bar = smoothstep(0.002, 0.0, max(abs(o.x + 0.06) - 0.022, abs(o.y) - 0.004));
        c = mix(c, uFg*1.1, (tri + bar*0.8)*0.85);
        return c; }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float t = uT;
        float line = floor(gl_FragCoord.y/3.0);
        float by = mix(-0.15, 1.15, fract(t*0.032));
        float band = exp(-sq((uv.y - by)/0.045));
        float dx = (noise(vec2(line*0.31, t*0.9)) - 0.5)*0.0028;
        dx += band*(noise(vec2(line*0.8, t*2.0)) - 0.5)*0.045;
        float hs = smoothstep(0.035, 0.0, uv.y);
        dx += hs*0.035*noise(vec2(line*0.6, t*1.5));
        dx += 0.0016*sin(uv.y*11.0 + t*0.7);
        vec2 p = vec2((uv.x + dx)*asp, uv.y);
        float ch = 0.007 + band*0.012;
        vec3 cR = vhsScene(p + vec2(ch, 0.0), t, asp);
        vec3 cG = vhsScene(p, t, asp);
        vec3 cB = vhsScene(p - vec2(ch*1.4, 0.0), t, asp);
        vec3 c = vec3(cR.r, cG.g, cB.b);
        // chroma smear: luma kept sharp, colour softened
        float Y = dot(c, vec3(0.299, 0.587, 0.114));
        vec3 avg = (cR + cG + cB)/3.0;
        c = mix(c, avg + (Y - dot(avg, vec3(0.299, 0.587, 0.114))), 0.35);
        // tracking noise streaks inside the rolling band
        float st = smoothstep(0.62, 0.8, noise(vec2(uv.x*9.0 + t*0.6, line*1.3)))*band;
        c += uFg*st*0.35;
        c = mix(c, c*0.7 + uFg*0.05, hs);
        // tape grain, scan lines, vignette
        c += (hash(gl_FragCoord.xy*0.5 + fract(t*0.37)*71.0) - 0.5)*0.035;
        c *= 0.86 + 0.14*sin(gl_FragCoord.y*2.0944);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*1.25;
        c *= 0.5 + 0.5*smoothstep(0.08, 0.5, length(v*vec2(1.0, 1.25)));
        gl_FragColor = vec4(c, 1.0); }`,
    crtterm: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        vec2 cc = uv - 0.5; float r2 = dot(cc, cc);
        vec2 d = cc*(1.0 + 0.07*r2 + 0.06*r2*r2);
        vec2 s = d + 0.5;
        float box = length(max(abs(d) - vec2(0.468, 0.455), 0.0)) - 0.022;
        float screen = smoothstep(0.003, -0.001, box);
        vec2 px = s*uRes;
        // text grid, scrolling up slowly
        float cw = 15.0, chh = 26.0;
        vec2 g = vec2(px.x/cw, (px.y + t*13.0)/chh);
        vec2 id = floor(g), f = fract(g);
        float rh = hash(vec2(id.y, 3.7));
        float pane = id.x < 62.0 ? 0.0 : 1.0;
        float x0 = pane < 0.5 ? 4.0 : 76.0;
        float indent = floor(hash(vec2(id.y, 9.1 + pane))*4.0)*2.0;
        float len = 5.0 + floor(hash(vec2(id.y, 4.4 + pane))*(pane < 0.5 ? 46.0 : 40.0));
        float colx = id.x - x0;
        float present = step(indent, colx)*step(colx, indent + len)*step(0.14, hash(id + 0.31))*step(0.12, rh);
        vec2 gq = f*vec2(7.0, 9.0); vec2 di = floor(gq);
        float valid = step(1.0, di.x)*step(di.x, 5.0)*step(1.0, di.y)*step(di.y, 7.0);
        float on = step(0.48, hash(id*vec2(1.3, 7.1) + di*vec2(13.1, 3.7)))*valid*present;
        float dotv = smoothstep(0.62, 0.15, length(fract(gq) - 0.5));
        float kind = hash(vec2(id.y, 21.0));
        vec3 tc = kind < 0.12 ? uX1 : kind < 0.3 ? uAc2 : uAc;
        float calm = mix(0.1, 1.0, smoothstep(0.17, 0.4, abs(s.x - 0.5)));
        calm = max(calm, smoothstep(0.1, 0.02, s.y)*0.6);
        // a few lines highlight and fade like fresh output
        float fresh = 0.75 + 0.25*sin(id.y*1.7 + t*0.4);
        vec3 c = uBg2*0.9 + uX2*0.25*exp(-r2*5.0);
        c += tc*on*dotv*1.1*calm*fresh;
        c += tc*present*0.05*calm;
        // phosphor scan lines and slow refresh roll
        c *= 0.78 + 0.22*sin(px.y*2.0944);
        c += uAc*0.06*exp(-sq((s.y - (1.0 - fract(t*0.05)))*7.0));
        c *= 1.0 - r2*1.4;
        // bezel
        vec3 bez = uBg*0.6 + uAc*0.03*smoothstep(0.06, 0.0, box);
        c = mix(bez, c, screen);
        gl_FragColor = vec4(c, 1.0); }`,
    outrunsun: `
      float ridgeA(float x, float o){ float n = noise(vec2(x*2.2 + o, o))*0.55 + noise(vec2(x*5.1 + o*1.3, o + 4.0))*0.3 + noise(vec2(x*11.0 + o*2.1, o + 9.0))*0.15;
        return 1.0 - abs(n*2.0 - 1.0); }
      vec3 outrunSky(vec2 p, float asp, float t, float hz, bool refl){
        vec3 c = mix(uAc*0.7, uX3*0.9, smoothstep(hz, hz + 0.22, p.y));
        c = mix(c, uBg, smoothstep(hz + 0.18, 0.95, p.y));
        vec2 sc = vec2(asp*0.2, hz + 0.11); float R = 0.22;
        float d = length(p - sc);
        vec3 sunc = mix(uAc*1.3, uX1*1.5, smoothstep(sc.y - R*0.3, sc.y + R*0.9, p.y));
        float yy = (sc.y + R*0.4 - p.y)/R;
        float stripe = fract(yy*6.0 - t*0.1);
        float gap = clamp(0.1 + yy*0.45, 0.0, 0.75);
        float slit = yy > 0.0 ? smoothstep(gap - 0.03, gap + 0.03, stripe) : 1.0;
        float sun = smoothstep(R, R - 0.003, d)*slit;
        c += uAc*0.5*exp(-max(d - R, 0.0)*7.0) + uX1*0.12*exp(-max(d - R, 0.0)*2.5);
        c = mix(c, sunc, sun);
        // mountains: far haze ridge and near dark ridge with neon rim
        float x = p.x/asp;
        float side = 0.45 + 0.55*smoothstep(0.08, 0.45, abs(x - 0.5));
        float m1 = hz + (0.02 + 0.13*ridgeA(x, 1.7))*side;
        float m2 = hz + (0.008 + 0.07*ridgeA(x + 0.37, 6.3))*side;
        vec3 far = mix(uX2*0.45, uBg2*0.5, 0.4);
        if (p.y < m1) c = mix(far, far*1.6 + uAc*0.1, smoothstep(m1 - 0.08, m1, p.y));
        c += uAc*0.5*exp(-abs(p.y - m1)*600.0)*step(hz, p.y);
        if (p.y < m2) c = uBg*0.55 + uX3*0.15*smoothstep(hz, m2, p.y);
        c += uAc2*0.9*exp(-abs(p.y - m2)*700.0)*step(hz, p.y);
        if (!refl){ vec2 sp = floor(p*uRes.y/1.5);
          c += vec3(step(0.9972, hash(sp))*smoothstep(hz + 0.25, 0.8, p.y)*(0.55 + 0.45*sin(t*1.3 + hash(sp + 2.0)*40.0))); }
        return c; }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float t = uT; float hz = 0.34;
        vec2 p = vec2(uv.x*asp, uv.y);
        vec3 c;
        if (uv.y >= hz) c = outrunSky(p, asp, t, hz, false);
        else {
          float dz = hz - uv.y; float z = 0.09/(dz + 0.004);
          float rip = sin(z*9.0 - t*1.4)*0.5 + 0.5;
          vec2 rp = vec2(p.x + 0.006*sin(z*5.0 + t*0.6)*(1.0 - dz*2.0), hz + dz*(1.0 + 0.6*rip*dz));
          vec3 r = outrunSky(rp, asp, t, hz, true);
          float fade = exp(-dz*8.0);
          c = mix(uBg*0.7, r*(0.2 + 0.7*rip*rip*rip), fade);
          c += uAc*0.18*exp(-dz*30.0);
          // chrome floor sheen lines
          c += uAc2*0.12*smoothstep(0.85, 1.0, rip)*fade;
        }
        c += uAc*0.25*exp(-abs(uv.y - hz)*90.0);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.9;
        c *= 0.82 + 0.18*smoothstep(0.1, 0.45, length(v*vec2(1.3, 1.0)));
        gl_FragColor = vec4(c, 1.0); }`,
    pixelskies: `
      float bayer4(vec2 p){ vec2 a = mod(p, 2.0), b = mod(floor(p/2.0), 2.0);
        return (4.0*mod(2.0*a.x + 3.0*a.y, 4.0) + mod(2.0*b.x + 3.0*b.y, 4.0) + 0.5)/16.0; }
      void main(){
        float P = 6.0; vec2 pix = floor(gl_FragCoord.xy/P); vec2 vr = floor(uRes/P);
        vec2 uv = (pix + 0.5)/vr; float asp = uRes.x/uRes.y; float t = uT; float bd = bayer4(pix);
        // dithered sky bands
        vec3 sk[5] = vec3[](uAc*0.6, uX3*0.85, uBg2*0.95, uBg*1.1, uBg*0.8);
        float s = clamp((uv.y - 0.12)/0.8, 0.0, 1.0)*4.0;
        float i0 = floor(s); float fr = fract(s);
        int ia = int(min(i0, 4.0)); int ib = int(min(i0 + 1.0, 4.0));
        vec3 c = fr > bd ? sk[ib] : sk[ia];
        // pixel stars and moon
        float st = step(0.993, hash(pix))*smoothstep(0.6, 0.85, uv.y);
        c += uFg*st*(0.4 + 0.3*step(0.5, fract(hash(pix + 1.0)*7.0 + t*0.15)));
        vec2 mp = (pix - vec2(vr.x*0.88, vr.y*0.82))*vec2(1.0, 1.0);
        float md = length(mp), md2 = length(mp - vec2(3.0, 2.0));
        if (md < 9.0) c = md2 < 8.0 ? c : uAc2*1.1;
        if (md >= 9.0 && md < 13.0 && bd < 0.25) c += uAc2*0.12;
        // drifting pixel cumulus at the sides (three circles, flat base)
        vec2 qp = vec2(uv.x*asp, uv.y);
        for (int i = 0; i < 2; i++){ float fi = float(i);
          float spd = 2.0 + fi*2.0;
          float x = qp.x + floor(t*spd)/vr.y + fi*0.37;
          float cwid = 0.62; float cid = floor(x/cwid); float lx = x - (cid + 0.5)*cwid;
          float hh = hash(vec2(cid, fi + 4.0));
          float cy = 0.58 + fi*0.2 + (hh - 0.5)*0.06; float sz = 0.8 + 0.4*hh;
          vec2 l = vec2(lx, uv.y - cy)/sz;
          float d1 = length(l - vec2(-0.075, 0.0)) - 0.04, d2 = length(l - vec2(0.0, 0.025)) - 0.058, d3 = length(l - vec2(0.08, 0.0)) - 0.036;
          float dd = min(min(d1, d2), d3);
          float inside = step(dd, 0.0)*step(-0.03, l.y)*step(0.3, hh);
          float side = step(bd, smoothstep(0.27, 0.38, abs(uv.x - 0.5)));
          float lit = smoothstep(-0.01, 0.05, l.y + 0.012);
          vec3 pc = mix(uX2*0.55, uX1*0.75, step(bd, lit));
          pc = dd > -0.006 && l.y > 0.0 ? uAc2*0.85 : pc;
          c = mix(c, pc, inside*side);
        }
        // parallax cloud sea: far, mid, near
        vec3 lc[3] = vec3[](uX3*0.9, uX2*0.7, uX1*0.3);
        vec3 rc[3] = vec3[](uAc*0.45, uAc*0.6, uAc2*0.65);
        for (int i = 0; i < 3; i++){ float fi = float(i);
          float base = 0.33 - fi*0.09;
          float x = (pix.x + floor(t*(2.0 + fi*4.0)))/vr.y;
          float h = noise(vec2(x*(2.0 + fi), fi*5.0))*0.65 + noise(vec2(x*(6.0 + fi*2.0), fi*9.0 + 3.0))*0.35;
          float top = base + h*0.09;
          if (uv.y < top){
            float dpt = top - uv.y;
            vec3 cc = dpt < 0.012 ? rc[i] : lc[i]*(0.9 - 0.5*step(bd, smoothstep(0.02, 0.2, dpt)));
            c = cc;
          }
        }
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.5;
        gl_FragColor = vec4(c, 1.0); }`,
    pixelinvaders: `
      float invSprite(vec2 q, float seed, float frame){
        // q: integer pixel inside an 11x8 sprite; mirrored random pattern, legs alternate
        float x = q.x < 5.5 ? q.x : 10.0 - q.x;
        float rowp = hash(vec2(x + seed*13.0, q.y + seed*7.0));
        float body = step(0.42, rowp);
        if (q.y >= 6.0) body = step(0.35, hash(vec2(x + seed*13.0 + frame*3.0, q.y + seed*7.0 + frame*11.0)));
        float core = step(abs(x - 5.0), 1.6 + q.y*0.35)*step(1.0, q.y)*step(q.y, 5.0);
        float eye = step(abs(x - 3.0), 0.4)*step(abs(q.y - 3.0), 0.4);
        return clamp(max(body, core) - eye, 0.0, 1.0)*step(0.0, q.x)*step(q.x, 10.0)*step(0.0, q.y)*step(q.y, 7.0); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float t = uT;
        float PX = 7.0;
        vec2 drift = vec2(sin(t*0.07)*90.0, -t*9.0);
        vec2 gp = gl_FragCoord.xy + drift;
        vec2 cell = vec2(16.0, 13.0)*PX;
        vec2 id = floor(gp/cell); vec2 f = gp - id*cell;
        vec2 q = floor(f/PX) - vec2(2.0, 2.0);
        q.y = 7.0 - q.y;
        float seed = floor(hash(vec2(id.y, 2.0))*5.0);
        float frame = step(0.5, fract(t*0.6 + hash(id)*0.0));
        float alive = step(0.4, hash(id + 5.3));
        float m = invSprite(q, seed, frame)*alive;
        vec2 cc = (id + 0.5)*cell - drift;
        vec2 cuv = cc/uRes;
        float calm = smoothstep(0.17, 0.42, abs(cuv.x - 0.5));
        calm = max(calm, smoothstep(0.14, 0.04, cuv.y))*0.95 + 0.05;
        vec3 cols[4] = vec3[](uAc, uAc2, uX1, uX2);
        vec3 sc = cols[int(mod(id.y, 4.0))];
        vec2 pf = fract(f/PX) - 0.5;
        float px = smoothstep(0.5, 0.38, max(abs(pf.x), abs(pf.y)));
        vec3 c = mix(uBg, uBg2, uv.y);
        float gd = length((f - cell*0.5)/cell);
        c += sc*exp(-gd*gd*9.0)*0.10*alive*calm;
        c += sc*m*px*1.15*calm;
        // ground line and bunkers at the bottom edge
        c += uAc*0.5*exp(-abs(uv.y - 0.055)*500.0);
        c *= 0.85 + 0.15*sin(gl_FragCoord.y*2.0944);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.9;
        gl_FragColor = vec4(c, 1.0); }`,
    pixelfire: `
      float bayer4f(vec2 p){ vec2 a = mod(p, 2.0), b = mod(floor(p/2.0), 2.0);
        return (4.0*mod(2.0*a.x + 3.0*a.y, 4.0) + mod(2.0*b.x + 3.0*b.y, 4.0) + 0.5)/16.0; }
      void main(){
        float P = 8.0; vec2 pix = floor(gl_FragCoord.xy/P); vec2 vr = floor(uRes/P);
        vec2 uv = (pix + 0.5)/vr; float asp = uRes.x/uRes.y; float t = uT;
        float side = smoothstep(0.12, 0.48, abs(uv.x - 0.5));
        float H = 0.16 + 0.34*side;
        vec2 fp = vec2(uv.x*asp*5.0, uv.y*3.2 - t*0.55);
        float n = fbm(fp + vec2(0.0, noise(fp*0.6 + t*0.1)*0.8));
        float tongue = noise(vec2(uv.x*asp*13.0, uv.y*1.6 - t*0.8));
        float heat = (1.0 - uv.y/H)*1.15 + (n - 0.5)*0.9 + (tongue - 0.5)*0.45*(uv.y/H);
        heat += (bayer4f(pix) - 0.5)*0.16;
        vec3 c = mix(uBg, uBg2, smoothstep(0.0, 0.6, uv.y));
        c += uX2*0.25*exp(-uv.y*4.0)*(0.6 + 0.4*side);
        vec3 fc[5] = vec3[](uX3, uX2*1.2, uAc, uAc2, uX1);
        float k = clamp(heat, 0.0, 1.2)*4.2;
        if (k > 0.6){ int i = int(min(floor(k - 0.6), 4.0)); c = fc[i]*(i < 2 ? 1.0 : 1.15); }
        // rising pixel sparks
        vec2 sg = vec2(pix.x/3.0, pix.y/3.0 - t*2.2);
        vec2 sid = floor(sg); float sh = hash(sid);
        float spark = step(0.99, sh)*step(fract(sg.x), 0.34)*step(fract(sg.y), 0.34);
        float life = smoothstep(H + 0.18, H - 0.05, uv.y)*(0.3 + 0.7*side);
        c += mix(uAc, uAc2, fract(sh*31.0))*spark*life*1.3;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.6;
        gl_FragColor = vec4(c, 1.0); }`,
    vapormarble: `
      float marbleV(vec2 p){ float n = fbm(p*2.2); return pow(1.0 - abs(sin(p.x*3.0 + p.y*1.2 + n*7.0)), 6.0); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = vec2(uv.x*asp, uv.y); float t = uT;
        float hz = 0.36;
        vec3 c = mix(uBg2*1.2, uBg, smoothstep(hz, 1.0, uv.y));
        c += uAc*0.35*exp(-sq((uv.y - hz)*7.0));
        // big soft gradient disc behind the scene (pink to teal)
        vec2 dc = vec2(asp*0.5, 0.6); float dd = length(p - dc);
        vec3 dcol = mix(uAc2, uAc, smoothstep(0.25, 0.95, uv.y));
        c += dcol*0.16*smoothstep(0.48, 0.44, dd)*smoothstep(0.0, 0.48, dd);
        c += dcol*0.12*exp(-abs(dd - 0.46)*80.0);
        // checker floor in perspective
        if (uv.y < hz){
          float dz = hz - uv.y; float z = 0.12/dz;
          float fx = (uv.x - 0.5)*z*3.0;
          float ch = mod(floor(fx) + floor(z*1.5), 2.0);
          vec3 fl = mix(uX2*0.5, uBg*1.3, ch);
          float fw = fwidth(fx) + fwidth(z*1.5);
          fl *= 0.75 + 0.25*smoothstep(0.0, 1.0, 1.0 - fw*2.0);
          c = mix(uBg2, fl, smoothstep(0.0, 0.04, dz));
          c += uAc2*0.25*exp(-dz*12.0)*(0.6 + 0.4*sin(fx*0.5 + t*0.3));
          c *= 0.55 + 0.45*smoothstep(0.0, 0.35, uv.y);
        }
        // marble columns (fake cylinder shading, flutes, capital and base)
        float cx[4] = float[](0.07, 0.2, 0.8, 0.93);
        float cw[4] = float[](0.045, 0.034, 0.034, 0.045);
        float cb[4] = float[](0.06, 0.2, 0.2, 0.06);
        for (int i = 0; i < 4; i++){
          float x = (uv.x - cx[i])*asp; float w = cw[i];
          float top = 0.78 - float(i == 1 || i == 2)*0.08;
          if (abs(x) < w*1.45 && uv.y > cb[i] - 0.03 && uv.y < top + 0.05){
            float u = clamp(x/w, -1.0, 1.0);
            float shaft = step(abs(x), w)*step(cb[i], uv.y)*step(uv.y, top);
            float cap = step(abs(x), w*1.4)*step(top, uv.y)*step(uv.y, top + 0.045);
            float base = step(abs(x), w*1.35)*step(cb[i] - 0.03, uv.y)*step(uv.y, cb[i]);
            float m = max(shaft, max(cap, base));
            if (m > 0.5){
              float nz = sqrt(max(1.0 - u*u, 0.0));
              float flute = shaft > 0.5 ? 0.8 + 0.2*cos(u*3.1416*5.0) : 1.0;
              float lp = clamp(u*0.5 + 0.5, 0.0, 1.0);
              vec3 mc = uX1*(0.22 + 0.36*nz)*flute;
              mc = mix(mc, mc*0.6, marbleV(vec2(x*8.0 + float(i)*5.0, uv.y*5.0))*0.6);
              mc += uAc*pow(1.0 - lp, 3.0)*0.55 + uAc2*pow(lp, 3.0)*0.55;
              if (cap > 0.5) mc *= 0.95 + 0.1*step(0.5, fract((uv.y - top)*60.0));
              float dim = float(i == 1 || i == 2)*0.25;
              c = mc*(1.0 - dim);
            }
          }
        }
        // floating wireframe pyramids
        for (int i = 0; i < 2; i++){ float fi = float(i);
          vec2 o = vec2(asp*(fi < 0.5 ? 0.14 : 0.86), 0.62 + 0.03*sin(t*0.4 + fi*2.0)) ;
          vec2 q = p - o; float a = t*0.15 + fi; q *= mat2(cos(a), -sin(a), sin(a), cos(a));
          float tri = max(abs(q.x)*0.866 + q.y*0.5, -q.y) - 0.04;
          c += mix(uAc2, uX3, fi)*0.8*smoothstep(0.003, 0.0, abs(tri));
        }
        c *= 1.0 - smoothstep(0.35, 0.0, length((uv - vec2(0.5, 0.6))*vec2(1.0, 1.4)))*0.18;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.7;
        gl_FragColor = vec4(c, 1.0); }`,
    halftonepop: `
      float dots(vec2 px, float ang, float cell, float val){
        vec2 q = mat2(cos(ang), -sin(ang), sin(ang), cos(ang))*px/cell;
        vec2 f = fract(q) - 0.5; float r = sqrt(clamp(val, 0.0, 1.0))*0.62;
        return smoothstep(r + 0.06, r - 0.06, length(f)); }
      float burstD(vec2 p, float r, float n, float rot){
        float a = atan(p.y, p.x) + rot; float z = abs(fract(a*n/6.2832) - 0.5)*2.0;
        return length(p) - r*(0.78 + 0.32*z*z); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = vec2(uv.x*asp, uv.y); float t = uT;
        vec3 c = mix(uBg, uBg2, uv.y*0.7);
        float edge = smoothstep(0.3, 0.95, length((uv - vec2(0.5, 0.56))*vec2(1.0, 1.3)));
        // background Ben-Day screen: diagonal waves of dot size, strongest in the corners
        float diag = uv.x*1.4 - uv.y;
        float bgv = edge*(0.35 + 0.35*sin(diag*5.0 - t*0.12));
        c = mix(c, uAc2*0.75, dots(gl_FragCoord.xy, 0.26, 20.0, bgv));
        // comic bursts: jagged stars filled with a dot gradient, bold outline and offset shadow
        vec2 cA = vec2(asp*0.09, 0.5 + 0.015*sin(t*0.3)); float rA = 0.23*(1.0 + 0.02*sin(t*0.7));
        vec2 cB = vec2(asp*0.915, 0.69 + 0.015*cos(t*0.27)); float rB = 0.19*(1.0 + 0.02*cos(t*0.6));
        float dA = burstD(p - cA, rA, 13.0, t*0.04), dB = burstD(p - cB, rB, 11.0, -t*0.05);
        float sA = burstD(p - cA - vec2(0.018, -0.018), rA, 13.0, t*0.04), sB = burstD(p - cB - vec2(0.018, -0.018), rB, 11.0, -t*0.05);
        c = mix(c, uBg*0.4, smoothstep(0.002, -0.002, min(sA, sB)));
        float fA = smoothstep(0.002, -0.002, dA), fB = smoothstep(0.002, -0.002, dB);
        vec3 inA = mix(uX1*0.35, uX1, dots(gl_FragCoord.xy, 0.79, 13.0, 0.25 + 0.7*clamp(length(p - cA)/rA, 0.0, 1.0)));
        vec3 inB = mix(uAc*0.35, uAc, dots(gl_FragCoord.xy, 0.79, 13.0, 0.25 + 0.7*clamp(length(p - cB)/rB, 0.0, 1.0)));
        c = mix(c, inA, fA); c = mix(c, inB, fB);
        c = mix(c, uAc*0.9, smoothstep(0.004, 0.0, abs(dA) - 0.005));
        c = mix(c, uX1*0.9, smoothstep(0.004, 0.0, abs(dB) - 0.005));
        // pink dot band sweeping along the bottom
        float band = smoothstep(0.16, 0.0, uv.y)*(0.5 + 0.4*sin(uv.x*9.0 + t*0.2));
        c = mix(c, uAc*0.8, dots(gl_FragCoord.xy + 5.0, 1.31, 16.0, band*0.8));
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.4;
        gl_FragColor = vec4(c, 1.0); }`,
    memphis: `
      float sdTri(vec2 p, float r){ return max(abs(p.x)*0.866 + p.y*0.5, -p.y) - r*0.5; }
      float sdSeg(vec2 p, vec2 a, vec2 b){ vec2 pa = p - a, ba = b - a; float h = clamp(dot(pa, ba)/dot(ba, ba), 0.0, 1.0); return length(pa - ba*h); }
      float shapeD(vec2 q, float k){
        if (k < 1.0) return length(q) - 0.2;
        if (k < 2.0) return abs(length(q) - 0.18) - 0.035;
        if (k < 3.0) return abs(sdTri(q, 0.3)) - 0.03;
        if (k < 4.0) { float y = q.y - 0.07*sin(q.x*20.0); return max(abs(y) - 0.03, abs(q.x) - 0.3); }
        if (k < 5.0) { float x = q.x; float z = abs(fract(x*6.0) - 0.5)*0.16 - 0.04; return max(abs(q.y - z) - 0.025, abs(q.x) - 0.28); }
        if (k < 6.0) { vec2 g = fract(q*9.0) - 0.5; return max(length(g)/9.0 - 0.018, max(abs(q.x), abs(q.y)) - 0.2); }
        if (k < 7.0) return max(length(q) - 0.2, -q.y);
        return sdSeg(q, vec2(-0.2, -0.08), vec2(0.2, 0.08)) - 0.035; }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; float t = uT;
        vec2 p = vec2(uv.x*asp, uv.y)*5.0;
        vec3 c = mix(uBg, uBg2, uv.y*0.7);
        // faint dot grid paper
        vec2 gg = fract(gl_FragCoord.xy/28.0) - 0.5;
        c += uFg*0.025*smoothstep(0.09, 0.05, length(gg));
        vec3 cols[5] = vec3[](uAc, uAc2, uX1, uX2, uX3);
        for (int j = 0; j < 2; j++){
          vec2 off = j == 0 ? vec2(0.0) : vec2(0.5, 0.5);
          vec2 g = p + off; vec2 id = floor(g); vec2 f = fract(g) - 0.5;
          float h = hash(id + float(j)*17.0);
          vec2 cpos = (id + 0.5 - off)/5.0; cpos.x /= asp;
          float calm = smoothstep(0.2, 0.36, abs(cpos.x - 0.5)) + smoothstep(0.25, 0.12, cpos.y) + smoothstep(0.9, 0.97, cpos.y);
          if (h < 0.25 || calm < 0.5) continue;
          float k = floor(hash(id + 3.3 + float(j))*8.0);
          vec2 bob = 0.08*vec2(sin(t*0.3 + h*20.0), cos(t*0.25 + h*13.0));
          float a = t*(0.12 + 0.1*h)*(h > 0.6 ? 1.0 : -1.0) + h*6.28;
          mat2 R = mat2(cos(a), -sin(a), sin(a), cos(a));
          vec2 q = R*(f - bob);
          vec2 qs = R*(f - bob - vec2(0.045, -0.045));
          float sc = 0.8 + 0.4*hash(id + 9.0);
          float dsh = shapeD(qs/sc, k)*sc, ds = shapeD(q/sc, k)*sc;
          float aa = 2.5/uRes.y*5.0;
          c = mix(c, uBg*0.45, smoothstep(aa, -aa, dsh)*0.85);
          vec3 sc3 = cols[int(mod(floor(h*97.0), 5.0))];
          c = mix(c, sc3*1.05, smoothstep(aa, -aa, ds));
        }
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.5;
        gl_FragColor = vec4(c, 1.0); }`,
    risograin: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = vec2(uv.x*asp, uv.y); float t = uT;
        vec2 gp = floor(gl_FragCoord.xy/2.0);
        float g1 = hash(gp), g2 = hash(gp + 31.7);
        // paper with fibres
        vec3 c = uBg2*(0.9 + 0.12*noise(gl_FragCoord.xy*vec2(0.004, 0.06))) + (g1 - 0.5)*0.02;
        // ink A (pink): big sun disc with vertical gradient, and a soft wave band
        vec2 ca = vec2(asp*(0.84 + 0.02*sin(t*0.07)), 0.7 + 0.03*cos(t*0.06));
        float discA = smoothstep(0.31, 0.305, length(p - ca));
        float gA = discA*smoothstep(ca.y - 0.32, ca.y + 0.3, p.y);
        float wave = uv.y - (0.14 + 0.05*sin(p.x*2.2 + t*0.12) + 0.025*sin(p.x*5.0 - t*0.1));
        float bandA = smoothstep(0.003, -0.003, wave)*smoothstep(-0.2, 0.0, wave);
        float inkA = max(gA, bandA*0.85);
        // ink B (blue): arch bottom left and gradient rising from the bottom right, misregistered
        vec2 pb = p + vec2(0.006, -0.004);
        vec2 cb = vec2(asp*0.13, 0.0);
        float r = length(pb - cb);
        float arch = smoothstep(0.52, 0.515, r)*smoothstep(0.3, 0.305, r);
        float gB = arch*(0.25 + 0.75*smoothstep(0.3, 0.52, r));
        float rise = smoothstep(0.55, 0.0, uv.y)*smoothstep(0.55, 1.0, uv.x)*0.85;
        vec2 cb2 = vec2(asp*(0.17 + 0.02*cos(t*0.05)), 0.86);
        float discB = smoothstep(0.12, 0.115, length(pb - cb2))*smoothstep(cb2.y + 0.12, cb2.y - 0.12, pb.y);
        float inkB = max(max(gB, rise), discB);
        // grainy stochastic screening
        float a = step(g1, inkA*0.92);
        float b = step(g2, inkB*0.9);
        vec3 A = uAc*0.95, B = uAc2*1.1;
        c = mix(c, A, a*0.9);
        c = mix(c, B, b*0.85);
        c = mix(c, (A + B)*0.62 + uX2*0.05, a*b*0.6);
        // keep the middle calm
        c = mix(c, uBg2*0.9, smoothstep(0.36, 0.1, length((uv - vec2(0.5, 0.56))*vec2(1.1, 1.3)))*0.55);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.5;
        gl_FragColor = vec4(c, 1.0); }`,
    // ---- SET A (end)
    // ---- SET B (begin)
    pcbtrace: `
      float seg(vec2 p, vec2 a, vec2 b){ vec2 pa = p - a, ba = b - a; float h = clamp(dot(pa, ba)/dot(ba, ba), 0.0, 1.0); return length(pa - ba*h); }
      float bias(vec2 c){ return smoothstep(0.3, 0.7, noise(c*0.09 + 3.7)); }
      float eH(vec2 c){ return step(1.0 - (0.08 + 0.8*bias(c)), hash(c + vec2(11.3, 2.9))); }
      float eV(vec2 c){ return step(1.0 - (0.08 + 0.8*(1.0 - bias(c))), hash(c + vec2(5.1, 17.7))); }
      float eD(vec2 c){ return step(0.9, hash(c + vec2(23.9, 8.3))); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        vec2 g = gl_FragCoord.xy/34.0; vec2 id = floor(g), f = fract(g) - 0.5;
        float r = eH(id), l = eH(id - vec2(1.0, 0.0)), u = eV(id), d = eV(id - vec2(0.0, 1.0));
        float dg = eD(id), dg2 = eD(id - vec2(1.0));
        float tr = 1e3, pu = 0.0;
        if (r + l > 0.5){ float dd = seg(f, vec2(l > 0.5 ? -0.5 : 0.0, 0.0), vec2(r > 0.5 ? 0.5 : 0.0, 0.0)); tr = min(tr, dd);
          float ph = fract(g.x*0.04 - t*(0.06 + 0.08*hash(vec2(id.y, 5.0))) + hash(vec2(id.y, 9.0)));
          pu = max(pu, pow(ph, 14.0)*exp(-dd*14.0)); }
        if (u + d > 0.5){ float dd = seg(f, vec2(0.0, d > 0.5 ? -0.5 : 0.0), vec2(0.0, u > 0.5 ? 0.5 : 0.0)); tr = min(tr, dd);
          float ph = fract(g.y*0.05 - t*(0.05 + 0.07*hash(vec2(id.x, 3.0))) + hash(vec2(id.x, 7.0)));
          pu = max(pu, pow(ph, 14.0)*exp(-dd*14.0)); }
        if (dg > 0.5) tr = min(tr, seg(f, vec2(0.0), vec2(0.5)));
        if (dg2 > 0.5) tr = min(tr, seg(f, vec2(0.0), vec2(-0.5)));
        float deg = r + l + u + d + dg + dg2;
        float aa = 34.0;
        float trace = clamp((0.075 - tr)*aa + 0.5, 0.0, 1.0);
        float lc = length(f);
        float pad = (deg > 0.5 && deg < 1.5 && hash(id + 61.0) > 0.35) ? 1.0 : 0.0;
        float via = (deg > 2.5) ? 1.0 : 0.0;
        float padRing = pad*clamp((0.2 - lc)*aa + 0.5, 0.0, 1.0) + via*clamp((0.13 - lc)*aa + 0.5, 0.0, 1.0)*0.7;
        float padHole = pad*clamp((0.08 - lc)*aa + 0.5, 0.0, 1.0);
        vec3 c = mix(uBg, uBg2, 0.55 + 0.45*fbm(uv*vec2(6.0, 3.4)));
        c *= 0.92 + 0.08*hash(floor(gl_FragCoord.xy/2.0));
        vec2 G = gl_FragCoord.xy/204.0; vec2 cid = floor(G), cf = (fract(G) - 0.5)*204.0;
        float hc = hash(cid + 41.0);
        float chip = 0.0, pins = 0.0, led = 0.0;
        if (hc > 0.68){
          vec2 sz = vec2(52.0 + 30.0*hash(cid + 1.0), 34.0 + 26.0*hash(cid + 2.0));
          vec2 q = abs(cf) - sz; float bx = max(q.x, q.y);
          chip = clamp(0.5 - bx, 0.0, 1.0);
          float px = step(0.5, fract(cf.x/9.0))*step(abs(cf.x), sz.x - 5.0)*step(q.y, 9.0)*step(0.0, q.y);
          float py = step(0.5, fract(cf.y/9.0))*step(abs(cf.y), sz.y - 5.0)*step(q.x, 9.0)*step(0.0, q.x);
          pins = max(px, py);
          float hide = clamp(0.5 - (bx - 12.0), 0.0, 1.0);
          trace *= 1.0 - hide; pu *= 1.0 - hide; padRing *= 1.0 - hide; padHole *= 1.0 - hide;
          led = exp(-length(cf - vec2(sz.x - 12.0, sz.y - 12.0))*0.35)*(0.5 + 0.5*sin(t*0.8 + hc*40.0));
        }
        float calm = mix(0.2, 1.0, smoothstep(0.18, 0.6, length((uv - vec2(0.5, 0.6))*vec2(1.15, 1.25))));
        c = mix(c, uX1*0.75, trace*calm);
        c = mix(c, uAc2*0.6, padRing*calm);
        c = mix(c, uBg*0.6, padHole);
        c = mix(c, uAc2*0.55, pins*calm);
        c = mix(c, mix(uBg*0.35, uX3*0.5, 0.25 + 0.2*(cf.y + 60.0)/120.0), chip);
        c += uAc*led*chip*0.9*calm;
        c += uAc*pu*1.4*calm + uFg*pu*pu*0.3*calm;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.9;
        gl_FragColor = vec4(c, 1.0); }`,
    glyphrain: `
      float seg(vec2 p, vec2 a, vec2 b){ vec2 pa = p - a, ba = b - a; float h = clamp(dot(pa, ba)/dot(ba, ba), 0.0, 1.0); return length(pa - ba*h); }
      float glyph(vec2 q, vec2 id){
        vec4 S[10] = vec4[](vec4(0.0, 1.0, 1.0, 1.0), vec4(0.0, 0.5, 1.0, 0.5), vec4(0.0, 0.0, 1.0, 0.0),
          vec4(0.0, 0.5, 0.0, 1.0), vec4(0.0, 0.0, 0.0, 0.5), vec4(0.5, 0.5, 0.5, 1.0), vec4(0.5, 0.0, 0.5, 0.5),
          vec4(1.0, 0.5, 1.0, 1.0), vec4(1.0, 0.0, 1.0, 0.5), vec4(0.0, 0.0, 1.0, 0.75));
        float d = 1e3;
        for (int k = 0; k < 10; k++){ if (hash(id + float(k)*3.17) > 0.58) d = min(d, seg(q, S[k].xy, S[k].zw)); }
        return d; }
      vec3 layer(vec2 P, vec2 cs, float spd, float seed, float t, out float glow){
        vec2 cell = vec2(floor(P.x/cs.x), floor((uRes.y - P.y)/cs.y));
        vec2 q = vec2(fract(P.x/cs.x), 1.0 - fract((uRes.y - P.y)/cs.y));
        q = (q - vec2(0.2, 0.14))/vec2(0.6, 0.72);
        float rows = uRes.y/cs.y;
        float b = 0.0, head = 0.0;
        for (int k = 0; k < 2; k++){ float fk = float(k);
          float h = hash(vec2(cell.x + fk*31.0, seed + 2.0));
          float L = 8.0 + 18.0*hash(vec2(cell.x, seed + fk*5.0 + 4.0));
          float v = spd*(0.55 + 0.9*h);
          float hr = mod(t*v + h*97.0 + fk*43.0, rows + L + 14.0) - 2.0;
          float dd = hr - cell.y - 0.5;
          if (dd > -0.5 && dd < L){ b = max(b, pow(clamp(1.0 - dd/L, 0.0, 1.0), 1.6)); head = max(head, smoothstep(1.6, 0.0, abs(dd))); }
        }
        float ch = floor(t*(0.15 + 0.5*hash(cell + seed)) + hash(cell*1.3 + seed)*10.0);
        float d = glyph(q, cell + vec2(ch*7.31, ch*1.93) + seed);
        float stroke = clamp((0.075 - d)*cs.y*0.7 + 0.5, 0.0, 1.0);
        glow = b*exp(-d*6.0);
        return vec3(stroke*b, stroke*head, 0.0); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        vec3 c = mix(uBg, uBg2, 0.35 + 0.65*uv.y);
        float calm = mix(0.12, 1.0, smoothstep(0.18, 0.6, length((uv - vec2(0.5, 0.6))*vec2(1.15, 1.25))));
        float g0, g1;
        vec3 L1 = layer(gl_FragCoord.xy + vec2(9.0, 0.0), vec2(16.0, 21.0), 3.0, 17.0, t, g1);
        vec3 L0 = layer(gl_FragCoord.xy, vec2(26.0, 34.0), 2.4, 3.0, t, g0);
        c += uX1*(L1.x*0.38 + g1*0.05)*calm + uAc2*L1.y*0.25*calm;
        c += uAc*(L0.x*0.95 + g0*0.12)*calm + uAc2*L0.y*0.85*calm;
        c *= 0.94 + 0.06*sin(gl_FragCoord.y*1.5708);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.7;
        gl_FragColor = vec4(c, 1.0); }`,
    blueprintcad: `
      float seg(vec2 p, vec2 a, vec2 b){ vec2 pa = p - a, ba = b - a; float h = clamp(dot(pa, ba)/dot(ba, ba), 0.0, 1.0); return length(pa - ba*h); }
      float segk(vec2 p, vec2 a, vec2 b, float k){ return k <= 0.0 ? 1e3 : seg(p, a, mix(a, b, clamp(k, 0.0, 1.0))); }
      float arck(vec2 p, vec2 c, float r, float a0, float k){ vec2 d = p - c; float a = fract((atan(d.y, d.x) - a0)/6.28318);
        return a <= clamp(k, 0.0, 1.0) ? abs(length(d) - r) : 1e3; }
      float ink(float d, float w){ return clamp(w - d + 0.5, 0.0, 1.0); }
      float dash(float x, float on){ return step(fract(x/on), 0.62); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 P = gl_FragCoord.xy; float t = uT;
        vec3 c = mix(uBg, uBg2, 0.3 + 0.7*uv.y);
        c *= 0.92 + 0.12*fbm(uv*vec2(5.0, 3.0) + 2.0);
        vec2 gm = abs(fract(P/24.0 + 0.5) - 0.5)*24.0; vec2 gM = abs(fract(P/120.0 + 0.5) - 0.5)*120.0;
        c += uFg*0.045*ink(min(gm.x, gm.y), 0.5) + uFg*0.09*ink(min(gM.x, gM.y), 0.7);
        float L = 0.0, D = 0.0, pen = 0.0;
        { float ph = fract(t/17.0 + 0.05); float k = smoothstep(0.0, 0.5, ph); float al = 1.0 - smoothstep(0.82, 1.0, ph);
          vec2 C = vec2(250.0, 790.0);
          float d = arck(P, C, 160.0, 1.2, k);
          d = min(d, arck(P, C, 92.0, 2.4, k*1.6 - 0.4));
          d = min(d, arck(P, C, 34.0, 0.0, k*2.0 - 0.8));
          for (int i = 0; i < 6; i++){ float fi = float(i); float ai = fi*1.0472 + 0.3;
            if (k*7.0 - 1.0 > fi) d = min(d, abs(length(P - C - 126.0*vec2(cos(ai), sin(ai))) - 13.0)); }
          L += ink(d, 0.9)*al;
          float dc = min(abs(P.y - C.y) + step(205.0, abs(P.x - C.x))*1e3, abs(P.x - C.x) + step(205.0, abs(P.y - C.y))*1e3);
          D += ink(dc, 0.5)*dash(P.x + P.y, 18.0)*smoothstep(0.0, 0.08, ph)*al;
          float pa = 1.2 + k*6.28318; pen += exp(-length(P - C - 160.0*vec2(cos(pa), sin(pa)))*0.25)*step(k, 0.999)*al; }
        { float ph = fract(t/17.0 + 0.42); float k = smoothstep(0.0, 0.5, ph); float al = 1.0 - smoothstep(0.82, 1.0, ph);
          vec2 C = vec2(1690.0, 820.0); float d = 1e3;
          for (int i = 0; i < 6; i++){ float fi = float(i); float a0 = fi*1.0472 + 0.5236, a1 = a0 + 1.0472;
            d = min(d, segk(P, C + 130.0*vec2(cos(a0), sin(a0)), C + 130.0*vec2(cos(a1), sin(a1)), k*7.0 - fi)); }
          d = min(d, arck(P, C, 112.0, 0.0, k*1.5 - 0.5));
          d = min(d, arck(P, C, 62.0, 3.1, k*2.0 - 1.0));
          L += ink(d, 0.9)*al;
          float dl = seg(P, C + vec2(-130.0, -165.0), C + vec2(130.0, -165.0));
          dl = min(dl, min(seg(P, C + vec2(-130.0, -175.0), C + vec2(-130.0, -120.0)), seg(P, C + vec2(130.0, -175.0), C + vec2(130.0, -120.0))));
          vec2 qa = P - C - vec2(-130.0, -165.0), qb = C + vec2(130.0, -165.0) - P;
          float ar = min(max(abs(qa.y) - qa.x*0.3, qa.x - 14.0), max(abs(qb.y) - qb.x*0.3, qb.x - 14.0));
          D += (ink(dl, 0.5) + clamp(0.5 - ar, 0.0, 1.0))*smoothstep(0.35, 0.5, ph)*al;
          float s6 = clamp(k*7.0, 0.0, 5.999); float si = floor(s6); float b0 = si*1.0472 + 0.5236;
          vec2 pp = mix(C + 130.0*vec2(cos(b0), sin(b0)), C + 130.0*vec2(cos(b0 + 1.0472), sin(b0 + 1.0472)), fract(s6));
          pen += exp(-length(P - pp)*0.25)*step(k, 0.85)*al; }
        { float ph = fract(t/17.0 + 0.71); float k = smoothstep(0.0, 0.55, ph); float al = 1.0 - smoothstep(0.82, 1.0, ph);
          vec2 A = vec2(70.0, 160.0), B = vec2(470.0, 360.0);
          float d = segk(P, A, vec2(B.x, A.y), k*4.0);
          d = min(d, segk(P, vec2(B.x, A.y), B, k*4.0 - 1.0));
          d = min(d, segk(P, B, vec2(A.x, B.y), k*4.0 - 2.0));
          d = min(d, segk(P, vec2(A.x, B.y), A, k*4.0 - 3.0));
          d = min(d, arck(P, vec2(150.0, 260.0), 40.0, 0.0, k*3.0 - 1.5));
          d = min(d, arck(P, vec2(390.0, 260.0), 40.0, 3.14, k*3.0 - 1.8));
          d = min(d, segk(P, vec2(230.0, 230.0), vec2(310.0, 230.0), k*3.0 - 1.6));
          d = min(d, segk(P, vec2(230.0, 290.0), vec2(310.0, 290.0), k*3.0 - 1.6));
          L += ink(d, 0.9)*al;
          float dl = seg(P, vec2(A.x, 115.0), vec2(B.x, 115.0));
          dl = min(dl, min(seg(P, vec2(A.x, 105.0), vec2(A.x, 150.0)), seg(P, vec2(B.x, 105.0), vec2(B.x, 150.0))));
          dl = min(dl, seg(P, vec2(500.0, A.y), vec2(500.0, B.y)));
          D += ink(dl, 0.5)*smoothstep(0.45, 0.6, ph)*al;
          vec2 pp = k < 0.25 ? mix(A, vec2(B.x, A.y), k*4.0) : k < 0.5 ? mix(vec2(B.x, A.y), B, k*4.0 - 1.0) : k < 0.75 ? mix(B, vec2(A.x, B.y), k*4.0 - 2.0) : mix(vec2(A.x, B.y), A, k*4.0 - 3.0);
          pen += exp(-length(P - pp)*0.25)*step(k, 0.999)*al; }
        { float ph = fract(t/17.0 + 0.24); float k = smoothstep(0.0, 0.45, ph); float al = 1.0 - smoothstep(0.82, 1.0, ph);
          vec2 C1 = vec2(1560.0, 560.0), C2 = vec2(1800.0, 560.0);
          float d = segk(P, C1 + vec2(0.0, 48.0), C2 + vec2(0.0, 48.0), k*4.0);
          d = min(d, arck(P, C2, 48.0, -1.5708, k*4.0 - 1.0));
          d = min(d, segk(P, C2 - vec2(0.0, 48.0), C1 - vec2(0.0, 48.0), k*4.0 - 2.0));
          d = min(d, arck(P, C1, 48.0, 1.5708, k*4.0 - 3.0));
          d = min(d, arck(P, C1, 16.0, 0.0, k*3.0 - 1.5)); d = min(d, arck(P, C2, 16.0, 0.0, k*3.0 - 1.5));
          L += ink(d, 0.9)*al;
          float dc = abs(P.y - 560.0) + step(170.0, abs(P.x - 1680.0))*1e3;
          D += ink(dc, 0.5)*dash(P.x, 22.0)*smoothstep(0.0, 0.1, ph)*al; }
        float calm = mix(0.45, 1.0, smoothstep(0.15, 0.5, length((uv - vec2(0.5, 0.56))*vec2(1.25, 1.0))));
        c += uFg*L*0.75*calm + uX1*D*0.5*calm + uAc*pen*0.9;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.8;
        gl_FragColor = vec4(c, 1.0); }`,
    lissajous: `
      float curveDist(vec2 p, vec2 A, float a, float b, float dl, float head, out float bright){
        // x = A.x sin(a s + dl), y = A.y sin(b s); exact vertical and horizontal distance, combined
        float dv = 1e3, dh = 1e3, sv = 0.0, sh = 0.0;
        float as = asin(clamp(p.x/A.x, -1.0, 1.0));
        for (int k = 0; k < 5; k++){ float fk = float(k); if (fk >= a) break;
          float s1 = (as - dl + 6.28318*fk)/a, s2 = (3.14159 - as - dl + 6.28318*fk)/a;
          float e1 = abs(p.y - A.y*sin(b*s1)), e2 = abs(p.y - A.y*sin(b*s2));
          if (e1 < dv){ dv = e1; sv = s1; } if (e2 < dv){ dv = e2; sv = s2; } }
        float bs = asin(clamp(p.y/A.y, -1.0, 1.0));
        for (int k = 0; k < 5; k++){ float fk = float(k); if (fk >= b) break;
          float s1 = (bs + 6.28318*fk)/b, s2 = (3.14159 - bs + 6.28318*fk)/b;
          float e1 = abs(p.x - A.x*sin(a*s1 + dl)), e2 = abs(p.x - A.x*sin(a*s2 + dl));
          if (e1 < dh){ dh = e1; sh = s1; } if (e2 < dh){ dh = e2; sh = s2; } }
        dv += step(A.x, abs(p.x))*(abs(p.x) - A.x); dh += step(A.y, abs(p.y))*(abs(p.y) - A.y);
        float bv = 0.22 + 0.78*exp(-fract((head - sv)/6.28318)*3.5);
        float bh2 = 0.22 + 0.78*exp(-fract((head - sh)/6.28318)*3.5);
        bright = mix(bh2, bv, dh*dh/max(dv*dv + dh*dh, 1e-4));
        return dv*dh/max(sqrt(dv*dv + dh*dh), 1e-4); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 P = gl_FragCoord.xy; float t = uT;
        vec3 c = mix(uBg, uBg2, 0.6*exp(-dot(uv - vec2(0.5), uv - vec2(0.5))*3.0));
        vec2 gq = abs(fract((P - uRes*0.5)/vec2(192.0, 135.0) + 0.5) - 0.5)*vec2(192.0, 135.0);
        float grid = clamp(0.8 - min(gq.x, gq.y), 0.0, 1.0);
        vec2 sq5 = abs(fract((P - uRes*0.5)/vec2(38.4, 27.0) + 0.5) - 0.5)*vec2(38.4, 27.0);
        float ticks = clamp(0.8 - sq5.x, 0.0, 1.0)*step(abs(P.y - uRes.y*0.5), 6.0) + clamp(0.8 - sq5.y, 0.0, 1.0)*step(abs(P.x - uRes.x*0.5), 6.0);
        float dotg = clamp(1.6 - length(sq5), 0.0, 1.0);
        c += uX3*(grid*0.9 + ticks*0.8 + dotg*0.3);
        float b1, b2;
        float d1 = curveDist(P - vec2(275.0, 600.0), vec2(215.0, 215.0), 3.0, 2.0, t*0.21, t*0.9, b1);
        float d2 = curveDist(P - vec2(1650.0, 620.0), vec2(205.0, 205.0), 5.0, 4.0, 0.7 - t*0.13, t*0.7, b2);
        c += uAc*(exp(-d1*d1*0.5)*0.95 + exp(-d1*0.12)*0.22)*b1;
        c += uAc2*(exp(-d2*d2*0.5)*0.95 + exp(-d2*0.12)*0.22)*b2;
        float calm = mix(0.4, 1.0, smoothstep(0.18, 0.6, length((uv - vec2(0.5, 0.6))*vec2(1.15, 1.25))));
        c = mix(uBg*0.8, c, calm);
        c *= 0.95 + 0.05*sin(P.y*2.0944);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*1.1;
        gl_FragColor = vec4(c, 1.0); }`,
    eqbars: `
      float level(float i, float t){
        float f = i/63.0;
        float n = noise(vec2(i*0.23, t*0.55))*0.65 + noise(vec2(i*0.71 + 7.0, t*1.05))*0.35;
        float kick = pow(0.5 + 0.5*sin(t*1.9), 5.0)*(1.0 - f)*0.25;
        return clamp(0.1 + (n*1.15 - 0.1)*(1.0 - 0.5*f) + kick, 0.04, 1.0); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; vec2 P = gl_FragCoord.xy; float t = uT;
        vec3 c = mix(uBg2, uBg, smoothstep(0.0, 0.8, uv.y));
        float y0 = 150.0, Hm = 400.0;
        float side = smoothstep(0.05, 0.36, abs(uv.x - 0.5));
        float sc = mix(0.55, 1.0, side);
        float cen = mix(0.35, 1.0, side);
        // smooth envelope behind
        float fi = P.x/uRes.x*63.0;
        float env = mix(level(floor(fi), t), level(floor(fi) + 1.0, t), smoothstep(0.0, 1.0, fract(fi)));
        float ey = y0 + env*Hm*sc*1.12 + 30.0;
        float below = smoothstep(ey + 2.0, ey - 2.0, P.y)*step(y0 - 30.0, P.y);
        c += mix(uX2, uX1, (P.y - y0)/Hm)*below*0.10*smoothstep(y0 - 30.0, ey, P.y);
        c += uX1*exp(-abs(P.y - ey)*0.35)*0.45*cen*step(y0 - 30.0, P.y);
        // LED bars
        float bw = uRes.x/64.0; float i = floor(P.x/bw); float lx = fract(P.x/bw);
        float lv = level(i, t);
        float pk = max(lv, max(level(i, t - 0.4) - 0.05, level(i, t - 0.8) - 0.16));
        float bh = lv*Hm*sc;
        float yy = P.y - y0;
        float colm = step(0.12, lx)*step(lx, 0.88);
        float segm = step(fract(yy/14.0), 0.7);
        float on = colm*segm*step(0.0, yy)*step(yy, bh);
        float hn = clamp(yy/Hm, 0.0, 1.0);
        vec3 bc = mix(uAc, uAc2, smoothstep(0.15, 0.6, hn)); bc = mix(bc, uX3, smoothstep(0.62, 0.95, hn));
        float off = colm*segm*step(0.0, yy)*step(yy, Hm*sc);
        c += bc*0.035*off*cen;
        c += bc*on*0.8*cen;
        float py = pk*Hm*sc + 8.0;
        c += uFg*colm*smoothstep(3.0, 1.0, abs(yy - py))*0.7*cen*step(0.0, yy);
        // reflection on the floor line
        float ry = -yy; float ron = colm*step(fract(ry/14.0), 0.7)*step(0.0, ry)*step(ry, bh*0.5);
        c += bc*ron*0.1*cen*smoothstep(90.0, 0.0, ry);
        // hanging mirror spectrum at the top edge, faint
        float ty = uRes.y - P.y;
        float tb = level(63.0 - i, t + 3.0)*150.0*side;
        c += mix(uAc2, uAc, 0.5)*colm*step(fract(ty/10.0), 0.6)*step(ty, tb)*0.16*smoothstep(150.0, 0.0, ty);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.6;
        gl_FragColor = vec4(c, 1.0); }`,
    hexpulse: `
      vec4 hexc(vec2 p){ const vec2 s = vec2(1.0, 1.7320508);
        vec4 hC = floor(vec4(p, p - vec2(0.5, 1.0))/s.xyxy) + 0.5;
        vec4 h = vec4(p - hC.xy*s, p - (hC.zw + 0.5)*s);
        return dot(h.xy, h.xy) < dot(h.zw, h.zw) ? vec4(h.xy, hC.xy) : vec4(h.zw, hC.zw + 0.5); }
      float hexd(vec2 p){ p = abs(p); return max(dot(p, vec2(0.5, 0.8660254)), p.x); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        vec2 p = gl_FragCoord.xy/52.0;
        vec4 h = hexc(p); vec2 lp = h.xy; vec2 cc = p - lp;
        float e = 0.5 - hexd(lp);
        float w = 0.0;
        vec3 wc = vec3(0.0);
        vec3 cols[3] = vec3[](uAc, uAc2, uX1);
        for (int i = 0; i < 3; i++){ float fi = float(i);
          float per = 9.0 + fi*2.5; float ph = fract(t/per + fi*0.37); float cyc = floor(t/per + fi*0.37);
          vec2 src = vec2(hash(vec2(cyc, fi))*36.0, hash(vec2(fi, cyc + 3.0))*20.0);
          float r = ph*30.0;
          float dr = length(cc - src) - r; float k = (exp(-dr*dr*1.4) + 0.2*exp(-max(-dr, 0.0)*0.6)*step(dr, 0.0))*(1.0 - ph)*smoothstep(0.0, 0.08, ph);
          w += k; wc += cols[i]*k; }
        float hb = hash(cc*1.37 + 0.5);
        float breathe = pow(0.5 + 0.5*sin(t*0.45 + hb*40.0), 6.0)*step(0.9, hb);
        float lift = clamp(w, 0.0, 1.0);
        vec2 n2 = lp/max(hexd(lp), 1e-3);
        float bevel = smoothstep(0.1, 0.0, e);
        float shade = dot(normalize(lp + 1e-4), vec2(-0.55, 0.83));
        vec3 face = mix(uBg2, uBg2*1.6, 0.5 + 0.5*(hash(cc) - 0.5));
        face += wc*0.22 + uX2*breathe*0.07;
        face *= 1.0 + bevel*shade*(0.35 + 0.6*lift);
        float gap = smoothstep(0.035, 0.015, e);
        vec3 c = mix(face, uBg*0.6 + wc*1.0 + uX2*breathe*0.45, gap);
        c += wc*exp(-e*22.0)*0.4;
        float calm = mix(0.18, 1.0, smoothstep(0.18, 0.62, length((uv - vec2(0.5, 0.6))*vec2(1.15, 1.25))));
        c = mix(uBg, c, calm);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.8;
        gl_FragColor = vec4(c, 1.0); }`,
    plexusnet: `
      vec2 node(vec2 id, float t){ vec2 h = vec2(hash(id + 0.31), hash(id + 7.7));
        return id + 0.5 + 0.36*vec2(sin(t*(0.11 + 0.12*h.x) + h.y*6.2832), cos(t*(0.09 + 0.12*h.y) + h.x*6.2832)); }
      vec3 net(vec2 p, float t, float px){
        vec2 id = floor(p);
        vec2 n[9];
        for (int y = 0; y < 3; y++) for (int x = 0; x < 3; x++) n[y*3 + x] = node(id + vec2(float(x) - 1.0, float(y) - 1.0), t);
        ivec2 L[12] = ivec2[](ivec2(4, 0), ivec2(4, 1), ivec2(4, 2), ivec2(4, 3), ivec2(4, 5), ivec2(4, 6), ivec2(4, 7), ivec2(4, 8),
          ivec2(1, 3), ivec2(1, 5), ivec2(7, 3), ivec2(7, 5));
        float ln = 0.0, pk = 0.0, nd = 0.0;
        for (int i = 0; i < 12; i++){
          vec2 a = n[L[i].x], b = n[L[i].y];
          vec2 ka = floor(a), kb = floor(b);
          if (dot(ka, vec2(1.0, 157.0)) > dot(kb, vec2(1.0, 157.0))){ vec2 tmp = a; a = b; b = tmp; vec2 tk = ka; ka = kb; kb = tk; }
          vec2 key = ka*1.31 + kb*2.17;
          float len = length(b - a);
          float al = smoothstep(1.42, 0.95, len)*step(0.3, hash(key + 4.0));
          if (al <= 0.0) continue;
          vec2 pa = p - a, ba = b - a; float h = clamp(dot(pa, ba)/dot(ba, ba), 0.0, 1.0);
          float d = length(pa - ba*h)/px;
          ln += clamp(1.1 - d, 0.0, 1.0)*al*0.5 + exp(-d*0.25)*al*0.05;
          float hp = hash(key + 9.0);
          if (hp > 0.45){ float sp = (0.08 + 0.12*hash(key + 2.0))/max(len, 0.3);
            float u = fract(t*sp + hp*7.0); float dir = hp > 0.72 ? 1.0 : -1.0; u = dir > 0.0 ? u : 1.0 - u;
            float dp = length(p - mix(a, b, u))/px;
            float tail = clamp((h - u)*dir*-1.0, 0.0, 1.0);
            pk += al*(exp(-dp*dp*0.08) + 0.6*exp(-d*0.7)*exp(-tail*len/px*0.025)*step(0.0, (u - h)*dir));
          }
        }
        for (int i = 0; i < 9; i++){ float d = length(p - n[i])/px; float hs = hash(floor(n[i]) + 3.3);
          nd += clamp(2.6 + 2.0*hs - d, 0.0, 1.0) + exp(-d*0.18)*0.12; }
        return vec3(ln, pk, nd); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        vec3 c = mix(uBg, uBg2, 0.25 + 0.75*uv.y);
        c += uX3*0.5*exp(-dot(uv - vec2(0.15, 0.85), uv - vec2(0.15, 0.85))*6.0) + uX2*0.35*exp(-dot(uv - vec2(0.9, 0.2), uv - vec2(0.9, 0.2))*5.0);
        vec3 far = net(gl_FragCoord.xy/230.0 + vec2(t*0.006, 0.0) + 40.0, t*0.7, 1.0/230.0);
        vec3 near = net(gl_FragCoord.xy/150.0 + vec2(-t*0.01, t*0.004), t, 1.0/150.0);
        float calm = mix(0.25, 1.0, smoothstep(0.18, 0.6, length((uv - vec2(0.5, 0.6))*vec2(1.15, 1.25))));
        c += (uX1*far.x*0.35 + uX1*far.z*0.25 + uAc*far.y*0.35)*calm;
        c += (uX1*near.x*0.8 + uFg*near.z*0.6 + uAc*near.y*0.9 + uAc2*near.y*near.y*0.25)*calm;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.7;
        gl_FragColor = vec4(c, 1.0); }`,
    wireterrain: `
      float H(float x, float z){
        float amp = 0.28 + 1.6*smoothstep(0.5, 3.2, abs(x));
        float r = 1.0 - abs(sin(x*0.9 + z*0.45 + sin(z*0.21)*1.7));
        return amp*(0.45*r + 0.35*(0.5 + 0.5*sin(x*0.43 - z*0.62)) + 0.2*(0.5 + 0.5*sin(x*2.1 + z*1.3))); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        float X = (gl_FragCoord.x - uRes.x*0.5)/uRes.y, Y = gl_FragCoord.y/uRes.y;
        float hy = 0.5, f = 0.9, Hc = 1.05, dz = 0.26, z0 = 0.35;
        float sc = t*0.55; float o = floor(sc/dz), fr = fract(sc/dz);
        vec3 sky = mix(uBg2, uBg, smoothstep(hy, 1.0, Y));
        sky += uAc2*exp(-abs(Y - hy)*18.0)*0.18;
        vec2 sp = floor(gl_FragCoord.xy/2.0);
        sky += uFg*step(0.9975, hash(sp))*smoothstep(hy + 0.05, 0.9, Y)*0.6;
        vec3 c = sky;
        float pyPrev = -10.0, zPrev = z0 - dz;
        float wpx = 1.0/uRes.y;
        for (int i = 0; i < 44; i++){ float fi = float(i);
          float zi = z0 + (fi - fr)*dz;
          float Z = (o + fi)*dz;
          float wx = X*zi/f;
          float yi = hy + (H(wx, Z) - Hc)*f/zi;
          if (Y < yi){
            float v = clamp((Y - pyPrev)/max(yi - pyPrev, 1e-4), 0.0, 1.0);
            float zz = mix(zPrev, zi, v);
            float fog = exp(-zz*0.2)*smoothstep(z0 + 43.0*dz, z0 + 30.0*dz, zz);
            float gx = X*zz/f*2.2;
            float lx = abs(fract(gx) - 0.5)*(f/zz)/2.2;
            float lineH = min(yi - Y, i > 0 ? Y - pyPrev : 1.0);
            float ln = max(smoothstep(1.6*wpx, 0.3*wpx, lineH), smoothstep(1.4*wpx, 0.2*wpx, 0.5*f/zz/2.2 - lx));
            float hh = H(X*zz/f, zz + sc - z0);
            vec3 lc = mix(uAc2, uAc, smoothstep(0.25, 1.5, hh));
            float scanZ = 0.6 + mod(t*1.1, 12.0);
            float scan = exp(-sq((zz - scanZ)*5.0));
            float wake = exp(-max(scanZ - zz, 0.0)*1.2)*step(zz, scanZ);
            c = mix(uBg*0.9, uX2, (0.25 + 0.5*scan)*fog) + lc*ln*fog*(0.75 + 0.6*wake) + uX1*(scan*0.35 + ln*scan*1.2)*fog;
            break;
          }
          pyPrev = max(pyPrev, yi); zPrev = zi;
        }
        float calm = mix(0.55, 1.0, smoothstep(0.1, 0.5, length((uv - vec2(0.5, 0.56))*vec2(1.25, 1.0))));
        c *= calm;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.7;
        gl_FragColor = vec4(c, 1.0); }`,
    isocity: `
      float bh(vec2 c){
        if (mod(c.x, 5.0) < 1.0 || mod(c.y, 6.0) < 1.0) return 0.0;
        float h = hash(c*0.71 + 3.3);
        float dist = noise(c*0.18);
        return h < 0.08 ? 0.0 : 0.25 + (0.4 + 2.2*dist)*pow(h, 1.6); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        vec3 rd = normalize(vec3(-1.0, -0.95, -1.0));
        vec3 rt = normalize(cross(rd, vec3(0.0, 1.0, 0.0))); vec3 up = cross(rt, rd);
        vec2 sxy = (gl_FragCoord.xy - uRes*0.5)/uRes.y*15.0;
        vec3 tgt = vec3(t*0.22, 0.0, -t*0.16);
        vec3 ro = tgt - rd*30.0 + rt*sxy.x + up*sxy.y;
        float t0 = (ro.y - 3.2)/(-rd.y); float tg = ro.y/(-rd.y);
        vec3 p0 = ro + rd*t0;
        vec2 cell = floor(p0.xz); vec2 st = sign(rd.xz); vec2 tD = abs(1.0/rd.xz);
        vec2 tM = t0 + (cell + max(st, 0.0) - p0.xz)/rd.xz;
        float hitT = tg; int kind = 0; vec3 bmin = vec3(0.0), bmax = vec3(0.0); vec2 hc = vec2(0.0);
        for (int i = 0; i < 18; i++){
          float tn = min(tM.x, tM.y);
          float h = bh(cell);
          if (h > 0.0){ float mg = 0.1;
            vec3 b0 = vec3(cell.x + mg, 0.0, cell.y + mg), b1 = vec3(cell.x + 1.0 - mg, h, cell.y + 1.0 - mg);
            vec3 ta = (b0 - ro)/rd, tb = (b1 - ro)/rd; vec3 n0 = min(ta, tb), f0 = max(ta, tb);
            float tN = max(max(n0.x, n0.y), n0.z), tF = min(min(f0.x, f0.y), f0.z);
            if (tN < tF){ hitT = tN; kind = tN == n0.y ? 1 : (tN == n0.x ? 2 : 3); bmin = b0; bmax = b1; hc = cell; break; } }
          if (tg <= tn) break;
          if (tM.x < tM.y){ tM.x += tD.x; cell.x += st.x; } else { tM.y += tD.y; cell.y += st.y; }
        }
        vec3 p = ro + rd*hitT;
        vec3 c;
        float hb = hash(hc + 9.1);
        float wave = 0.5 + 0.5*sin(t*0.22 - length(hc - tgt.xz)*0.35 + hb*1.5);
        vec3 wcol = hb > 0.6 ? uX1 : uAc2;
        if (kind == 0){
          vec2 g = p.xz; vec2 gc = floor(g);
          bool rx = mod(gc.y, 6.0) < 1.0, rz = mod(gc.x, 5.0) < 1.0;
          c = uBg*0.9;
          if (rx || rz){ c = uBg*0.55;
            float car = 0.0;
            if (rx){ float lane = fract(g.y); float dirc = lane < 0.5 ? 1.0 : -1.0;
              float ph = fract(g.x*0.35*dirc - t*0.25 + hash(vec2(gc.y, lane < 0.5 ? 1.0 : 2.0)));
              car += smoothstep(0.08, 0.0, abs(lane - (lane < 0.5 ? 0.3 : 0.7)))*pow(ph, 30.0); }
            if (rz){ float lane = fract(g.x); float dirc = lane < 0.5 ? 1.0 : -1.0;
              float ph = fract(g.y*0.35*dirc - t*0.21 + hash(vec2(gc.x, lane < 0.5 ? 5.0 : 6.0)));
              car += smoothstep(0.08, 0.0, abs(lane - (lane < 0.5 ? 0.3 : 0.7)))*pow(ph, 30.0); }
            c += mix(uAc2, uAc, step(0.5, fract(rx ? g.y : g.x)))*car*1.2;
          }
        } else if (kind == 1){
          float ed = min(min(p.x - bmin.x, bmax.x - p.x), min(p.z - bmin.z, bmax.z - p.z));
          c = uBg2*1.25 + uX3*0.1;
          c += uAc*smoothstep(0.035, 0.0, ed)*(0.35 + 0.65*wave)*0.8;
        } else {
          float along = kind == 2 ? p.z : p.x;
          vec2 wg = vec2(along*9.0, p.y*7.0); vec2 wi = floor(wg); vec2 wf = fract(wg);
          float win = step(0.25, wf.x)*step(wf.x, 0.75)*step(0.3, wf.y)*step(wf.y, 0.75)*step(0.5, p.y)*step(p.y, bmax.y - 0.1);
          float hw = hash(wi + hc*13.7 + float(kind));
          float lit = smoothstep(hw - 0.12, hw + 0.12, wave*0.9);
          c = (kind == 2 ? uBg2*0.75 : uBg2*0.45);
          c *= 0.55 + 0.45*smoothstep(0.0, 0.8, p.y);
          c += wcol*win*(0.08 + 0.85*lit);
        }
        float calm = mix(0.35, 1.0, smoothstep(0.18, 0.6, length((uv - vec2(0.5, 0.6))*vec2(1.15, 1.25))));
        c *= calm;
        c = mix(c, uBg2*0.6, smoothstep(0.65, 1.0, uv.y)*0.35);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.8;
        gl_FragColor = vec4(c, 1.0); }`,
    sonarmap: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        vec2 P = (gl_FragCoord.xy - uRes*0.5)/uRes.y;
        float r = length(P), a = atan(P.y, P.x);
        float n = fbm(P*1.9 + vec2(3.7, 1.3));
        float sa = -t*0.4;
        float da = fract((a - sa)/6.28318);
        float trail = exp(-da*4.5);
        float beam = exp(-da*160.0) + exp(-(1.0 - da)*600.0);
        float lv = n*10.0; float k = floor(lv); float fk = fract(lv);
        float fw = max(fwidth(lv), 1e-3);
        float bandLine = 1.0 - clamp(min(fk, 1.0 - fk)/(fw*1.3), 0.0, 1.0);
        float land = step(5.6, lv);
        vec3 water = mix(uX3, uBg2*1.9, clamp((k - 1.0)/4.0, 0.0, 1.0));
        vec3 ground = mix(uX2, uX2*1.7 + uX1*0.15, clamp((k - 5.0)/3.0, 0.0, 1.0));
        vec3 col = mix(water, ground, land);
        col *= 0.88 + 0.12*fk;
        float coast = 1.0 - clamp(abs(lv - 5.6)/(fw*1.5), 0.0, 1.0);
        vec2 gq = abs(fract(P*6.0 + 0.5) - 0.5)/max(fwidth(P*6.0), 1e-3);
        float grid = 1.0 - clamp(min(gq.x, gq.y)*0.8, 0.0, 1.0);
        float vis = 0.5 + 0.5*trail;
        col *= vis;
        col += uX1*bandLine*(0.12 + 0.3*trail);
        col += uFg*coast*0.25*vis;
        col += uX1*grid*0.08;
        float rings = 1.0 - clamp(abs(fract(r*4.0) - 0.5)*2.0/max(fwidth(r*4.0)*1.5, 1e-3), 0.0, 1.0);
        col += uAc*rings*0.1*trail;
        col += uAc*(beam*0.5 + trail*0.06)*smoothstep(0.02, 0.12, r);
        vec2 bg = P*6.0; vec2 bid = floor(bg); vec2 bf = fract(bg) - 0.5;
        float hb = hash(bid + 5.3);
        if (hb > 0.84){ vec2 bo = (vec2(hash(bid + 1.0), hash(bid + 2.0)) - 0.5)*0.5;
          vec2 bp = (bid + 0.5 + bo)/6.0; float ba = atan(bp.y, bp.x);
          float bd = fract((ba - sa)/6.28318); float ping = exp(-bd*3.0);
          float dd = length(bf - bo);
          col += uAc2*(smoothstep(0.05, 0.02, dd)*0.9 + exp(-dd*16.0)*0.25)*ping;
          col += uAc2*smoothstep(0.012, 0.0, abs(dd - 0.04 - bd*0.7))*ping*0.45; }
        float calm = mix(0.45, 1.0, smoothstep(0.18, 0.6, length((uv - vec2(0.5, 0.6))*vec2(1.15, 1.25))));
        col *= calm;
        vec2 vv = uv - 0.5; col *= 1.0 - dot(vv, vv)*0.9;
        gl_FragColor = vec4(col, 1.0); }`,
    // ---- SET B (end)
    // ---- SET C (begin)
    // Space: black hole with lensing, accretion disk and photon ring (right side)
    blackhole: `
      float stf(vec2 fc, float sc, float th, float t){
        vec2 id = floor(fc/sc); vec2 f = fract(fc/sc) - 0.5;
        float h = hash(id + sc); if (h < th) return 0.0;
        vec2 o = (vec2(hash(id + 3.7), hash(id + 9.1)) - 0.5)*0.5; float b = (h - th)/(1.0 - th);
        vec2 d = (f - o)*sc; return exp(-dot(d, d)/(0.5 + 1.6*b*b))*(0.3 + 0.7*b)*(0.8 + 0.2*sin(t*(0.5 + b) + h*70.0)); }
      vec3 disk(float rd, float u, float t){
        float x = (rd - 0.215)/0.78;
        float m = smoothstep(0.0, 0.025, x)*smoothstep(1.0, 0.45, x);
        float prof = m/(0.1 + x*3.2);
        float uu = u - t*0.05 + 2.4*log(rd);
        float n = fbm(vec2(cos(uu), sin(uu))*1.5 + vec2(rd*16.0, rd*6.0));
        vec3 c = mix(uAc2, uAc, smoothstep(0.0, 0.2, x)); c = mix(c, uX2, smoothstep(0.22, 0.8, x));
        return c*prof*(0.2 + 1.6*n*n); }
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT;
        vec2 ctr = vec2(0.835, 0.56)*uRes;
        vec2 p = (fc - ctr)/uRes.y; float ca = cos(0.16), sa = sin(0.16);
        p = vec2(ca*p.x + sa*p.y, -sa*p.x + ca*p.y);
        float r = length(p), rs = 0.145;
        float E = rs*1.4; vec2 q = p*(1.0 - E*E/max(r*r, 1e-4));
        vec2 qf = ctr + q*uRes.y;
        float hz = fbm(q*1.8 + vec2(t*0.004, 2.0));
        vec3 c = mix(uBg, uBg2, uv.y) + uX3*smoothstep(0.4, 0.9, hz)*0.8;
        c += mix(uFg, uX1, 0.45)*(stf(qf, 11.0, 0.94, t) + 1.3*stf(qf + 37.0, 34.0, 0.9, t));
        float vis = smoothstep(rs*0.985, rs*1.01, r);
        c *= vis;
        float sh = 0.16; vec2 d = vec2(p.x, p.y/sh); float rd = length(d);
        float dop = 1.0 - 0.6*d.x/max(rd, 1e-3);
        c += disk(rd, atan(d.y, d.x), t)*dop*mix(1.0, vis, step(0.0, p.y));
        float ra = atan(p.y, p.x); float sy = p.y/max(r, 1e-4);
        float wa = pow(clamp(sy*0.8 + 0.2, 0.0, 1.0), 0.8) + 0.35*pow(clamp(-sy, 0.0, 1.0), 2.0);
        float rl = 0.215 + max(r - rs*1.03, 0.0)*2.6;
        c += disk(rl, ra*sign(sy + 1e-4), t)*wa*(1.0 - 0.5*p.x/max(r, 1e-4))*vis*0.9;
        c += mix(uAc2, uFg, 0.4)*exp(-sq((r - rs*1.025)/0.0035))*(0.7 - 0.35*p.x/max(r, 1e-4));
        c += uAc*0.12*exp(-max(r - rs, 0.0)*6.0)*vis;
        c = c/(1.0 + 0.18*max(max(c.r, c.g), c.b));
        vec2 v = uv - vec2(0.5, 0.55); c *= 1.0 - 0.25*exp(-dot(v*vec2(1.6, 2.2), v*vec2(1.6, 2.2))*4.0);
        gl_FragColor = vec4(c, 1.0); }`,
    // Space: ringed gas giant peeking in from the top right corner
    ringworld: `
      float stf(vec2 fc, float sc, float th, float t){
        vec2 id = floor(fc/sc); vec2 f = fract(fc/sc) - 0.5;
        float h = hash(id + sc); if (h < th) return 0.0;
        vec2 o = (vec2(hash(id + 3.7), hash(id + 9.1)) - 0.5)*0.5; float b = (h - th)/(1.0 - th);
        vec2 d = (f - o)*sc; return exp(-dot(d, d)/(0.5 + 1.6*b*b))*(0.3 + 0.7*b)*(0.8 + 0.2*sin(t*(0.5 + b) + h*70.0)); }
      float ringD(float rr){
        float m = smoothstep(1.3, 1.36, rr)*smoothstep(2.3, 2.2, rr);
        float g = (0.5 + 0.5*noise(vec2(rr*34.0, 1.3)))*(0.65 + 0.35*noise(vec2(rr*130.0, 7.1)));
        g *= 1.0 - 0.9*smoothstep(0.035, 0.0, abs(rr - 1.88));
        g *= 1.0 - 0.6*smoothstep(0.012, 0.0, abs(rr - 2.1));
        g *= mix(0.35, 1.0, smoothstep(1.4, 1.62, rr));
        return m*g; }
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT;
        vec2 ctr = vec2(0.925, 0.84)*uRes; float R = 0.33;
        vec2 p = (fc - ctr)/uRes.y; float pr = length(p)/R;
        vec3 c = mix(uBg, uBg2, smoothstep(0.0, 1.2, uv.y*0.5 + uv.x*0.5));
        c += mix(uFg, uX1, 0.3)*(stf(fc, 10.0, 0.95, t) + 1.2*stf(fc + 19.0, 33.0, 0.91, t))*smoothstep(1.0, 1.05, pr);
        float th = -0.5, ct = cos(th), st = sin(th);
        vec2 e = vec2(ct*p.x + st*p.y, -st*p.x + ct*p.y);
        float sb = 0.27, cb = sqrt(1.0 - sb*sb);
        float rr = length(vec2(e.x, e.y/sb))/R;
        float rd = ringD(rr);
        vec3 L = normalize(vec3(-0.8, -0.3, 0.5));
        vec3 rc = mix(uAc*0.75, uAc2, noise(vec2(rr*20.0, 4.0)))*(0.45 + 0.55*smoothstep(1.3, 2.2, rr));
        c = mix(c, rc*0.7, rd*0.8*step(0.0, e.y)*step(1.0, pr));
        if (pr < 1.0){
          vec2 q = e/R; float nz = sqrt(max(1.0 - dot(q, q), 0.0)); vec3 n = vec3(q, nz);
          float lat = asin(clamp(q.y*cb + nz*sb, -1.0, 1.0));
          float v = lat*9.0 + 0.7*fbm(vec2(lat*7.0, q.x*1.5 - t*0.012));
          vec3 bc = mix(uX2, uAc, 0.5 + 0.5*sin(v*2.0));
          bc = mix(bc, uAc2, smoothstep(0.55, 1.0, sin(v*1.3 + 1.0))*0.6);
          bc = mix(bc, uX2*0.6, smoothstep(0.7, 1.0, sin(v*0.7 + 2.0))*0.5);
          vec3 Lr = vec3(ct*L.x + st*L.y, -st*L.x + ct*L.y, L.z);
          float dif = smoothstep(-0.12, 0.65, dot(n, Lr));
          vec2 e2 = e + vec2(0.0, 0.05*R) ; float rs2 = length(vec2(e2.x, e2.y/sb))/R;
          dif *= 1.0 - 0.65*ringD(rs2)*step(e2.y, 0.0);
          vec3 pc = bc*(0.03 + 0.95*dif)*(0.55 + 0.45*pow(nz, 0.5));
          pc += uX1*pow(1.0 - nz, 3.0)*dif*0.9;
          c = mix(c, pc, smoothstep(1.0, 0.993, pr));
        }
        c += uX1*0.28*exp(-max(pr - 1.0, 0.0)*R*26.0)*smoothstep(0.98, 1.0, pr)*clamp(-dot(normalize(p), vec2(0.85, 0.5)) + 0.4, 0.0, 1.0);
        c = mix(c, rc, rd*0.9*step(e.y, 0.0));
        vec2 v = uv - vec2(0.48, 0.55); c *= 1.0 - 0.3*exp(-dot(v*vec2(1.5, 2.0), v*vec2(1.5, 2.0))*4.0);
        gl_FragColor = vec4(c, 1.0); }`,
    // Space: tilted spiral galaxy with dust lanes and pink star-forming knots
    spiralgalaxy: `
      float stf(vec2 fc, float sc, float th, float t){
        vec2 id = floor(fc/sc); vec2 f = fract(fc/sc) - 0.5;
        float h = hash(id + sc); if (h < th) return 0.0;
        vec2 o = (vec2(hash(id + 3.7), hash(id + 9.1)) - 0.5)*0.5; float b = (h - th)/(1.0 - th);
        vec2 d = (f - o)*sc; return exp(-dot(d, d)/(0.5 + 1.6*b*b))*(0.3 + 0.7*b)*(0.8 + 0.2*sin(t*(0.5 + b) + h*70.0)); }
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT;
        vec2 ctr = vec2(0.87, 0.62)*uRes;
        vec2 p = (fc - ctr)/uRes.y/0.72; float th = 0.42;
        vec2 e = vec2(cos(th)*p.x + sin(th)*p.y, -sin(th)*p.x + cos(th)*p.y);
        vec2 g = vec2(e.x, e.y/0.56); float r = length(g);
        float rot = t*0.012; vec2 gr = vec2(cos(rot)*g.x - sin(rot)*g.y, sin(rot)*g.x + cos(rot)*g.y);
        float a = atan(gr.y, gr.x);
        float sp = 2.0*a - 4.2*log(r + 0.03);
        float arm = pow(0.5 + 0.5*cos(sp), 3.0);
        float lane = pow(0.5 + 0.5*cos(sp - 0.9), 12.0);
        float n = fbm(gr*4.5 + 1.7), n2 = fbm(gr*24.0 - 4.0);
        vec3 c = mix(uBg, uBg2, uv.y*0.7);
        c += mix(uFg, uX1, 0.4)*(stf(fc, 9.0, 0.95, t) + 1.3*stf(fc + 23.0, 36.0, 0.9, t));
        float dk = exp(-r*2.4)*smoothstep(1.05, 0.55, r);
        vec3 sc = mix(uX2, uAc, smoothstep(0.06, 0.4, r));
        c += sc*dk*(0.12 + 1.5*arm*(0.35 + n))*0.9;
        c += mix(uX1, uFg, 0.3)*dk*arm*smoothstep(0.62, 0.8, n2)*0.9;
        c += uAc2*dk*arm*smoothstep(0.66, 0.78, n2)*smoothstep(0.45, 0.6, n)*1.4;
        c *= 1.0 - 0.75*lane*smoothstep(0.05, 0.18, r)*smoothstep(1.0, 0.3, r)*(0.4 + n);
        c += mix(uFg, uX2, 0.35)*(exp(-r*r/0.002)*1.1 + exp(-r*8.0)*0.45);
        c += uX3*exp(-r*1.2)*0.25;
        vec2 v = (uv - vec2(0.5, 0.8))*vec2(2.0, 7.0); c *= 1.0 - 0.45*exp(-dot(v, v));
        vec2 v2 = uv - vec2(0.5, 0.5); c *= 1.0 - 0.25*exp(-dot(v2*vec2(1.5, 2.2), v2*vec2(1.5, 2.2))*4.0);
        gl_FragColor = vec4(c, 1.0); }`,
    // Space: great comet with a straight blue ion tail and a curved golden dust tail
    greatcomet: `
      float stf(vec2 fc, float sc, float th, float t){
        vec2 id = floor(fc/sc); vec2 f = fract(fc/sc) - 0.5;
        float h = hash(id + sc); if (h < th) return 0.0;
        vec2 o = (vec2(hash(id + 3.7), hash(id + 9.1)) - 0.5)*0.5; float b = (h - th)/(1.0 - th);
        vec2 d = (f - o)*sc; return exp(-dot(d, d)/(0.5 + 1.6*b*b))*(0.3 + 0.7*b)*(0.8 + 0.2*sin(t*(0.5 + b) + h*70.0)); }
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT;
        vec2 hd = vec2(0.73, 0.38)*uRes + vec2(sin(t*0.05), cos(t*0.04))*6.0;
        vec2 d = (fc - hd)/uRes.y; float r = length(d);
        vec3 c = mix(uBg2, uBg, smoothstep(0.0, 1.0, uv.y));
        c += uX3*0.5*exp(-uv.y*3.0);
        c += mix(uFg, uX1, 0.3)*(stf(fc, 10.0, 0.95, t) + 1.3*stf(fc + 31.0, 35.0, 0.91, t));
        vec2 u = normalize(vec2(0.55, 0.84)); vec2 w = vec2(-u.y, u.x);
        float s = dot(d, u), q = dot(d, w);
        float sv = smoothstep(-0.01, 0.03, s);
        float wi = 0.006 + max(s, 0.0)*0.05;
        float ion = fbm(vec2(s*3.0 - t*0.06, q/wi*0.9));
        float I = exp(-sq(q/wi))*exp(-max(s, 0.0)*1.3)*sv*(0.35 + 1.1*ion*ion);
        I += exp(-sq((q - wi*0.9)/(wi*0.35)))*exp(-max(s, 0.0)*2.2)*sv*0.35*ion;
        float qc = q + 0.32*s*s; float wd = 0.012 + max(s, 0.0)*0.2;
        float dn = fbm(vec2(qc/wd*2.2, s*1.6 + 3.0) + vec2(0.0, t*0.01));
        float D = exp(-sq(qc/wd))*exp(-max(s, 0.0)*1.6)*sv*(0.45 + 0.8*dn);
        D *= 0.75 + 0.25*sin(qc/wd*9.0 + s*4.0);
        c += mix(uX1, uAc, 0.25)*I*0.9 + mix(uAc2, uAc, smoothstep(0.0, 0.6, s))*D*0.75;
        c += mix(uAc2, uX1, 0.4)*exp(-r*r/0.0012)*0.8 + uFg*exp(-r*r/0.00004)*1.1;
        float sp = exp(-abs(d.x)*uRes.y*0.5)*exp(-abs(d.y)*uRes.y*0.02) + exp(-abs(d.y)*uRes.y*0.5)*exp(-abs(d.x)*uRes.y*0.02);
        c += uFg*sp*0.25;
        vec2 v = uv - vec2(0.5, 0.55); c *= 1.0 - 0.25*exp(-dot(v*vec2(1.5, 2.2), v*vec2(1.5, 2.2))*4.0);
        gl_FragColor = vec4(c, 1.0); }`,
    // Space: hyperspace tunnel, energy walls and star streaks out of the centre
    hyperspace: `
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT;
        vec2 p = (fc - vec2(0.5, 0.515)*uRes)/uRes.y;
        float r = length(p) + 1e-4, a = atan(p.y, p.x);
        float z = 0.3/r;
        vec3 c = mix(uBg, uBg2, smoothstep(0.05, 0.9, r));
        float hz = fbm(vec2(cos(a), sin(a))*1.3 + vec2(z*0.8 - t*0.09, z*0.5 - t*0.06));
        float hz2 = fbm(vec2(cos(a), sin(a))*3.0 + vec2(z*2.0 - t*0.2, 5.0));
        vec3 wall = mix(uX3*1.6, uAc, smoothstep(0.45, 0.8, hz));
        wall = mix(wall, uAc2, smoothstep(0.6, 0.9, hz2)*0.6);
        c += wall*smoothstep(0.35, 0.8, hz)*smoothstep(0.12, 0.8, r)*0.55;
        float rings = pow(0.5 + 0.5*sin(z*9.0 - t*0.9), 6.0);
        c += uX1*rings*0.05*smoothstep(0.15, 0.7, r);
        for (int L = 0; L < 2; L++){ float fl = float(L);
          float N = 140.0 + fl*96.0;
          float s = (a/6.2832 + 0.5)*N + fl*0.37;
          float id = floor(s); float fa = fract(s) - 0.5;
          float h = hash(vec2(id, fl*7.0 + 1.0)); if (h < 0.3) continue;
          fa -= (hash(vec2(id, fl + 3.0)) - 0.5)*0.5;
          float ph = fract(z*0.45*(1.0 + h) + t*(0.05 + 0.04*h) + h*13.0);
          float len = 0.12 + 0.2*h;
          float seg = smoothstep(0.0, 0.01, ph)*pow(max(1.0 - ph/len, 0.0), 1.5);
          float wf = (1.1/uRes.y)/r*N/6.2832;
          float ln = exp(-fa*fa/(wf*wf));
          vec3 sc = mix(uAc, uX1, hash(vec2(id, 9.0 + fl)));
          sc = mix(sc, uX2, step(0.85, h)*0.7);
          c += mix(sc, uFg, 0.3)*seg*ln*smoothstep(0.06, 0.5, r)*(0.4 + 0.6*h)*0.85;
        }
        c *= 0.55 + 0.45*smoothstep(0.08, 0.5, r);
        vec2 hv = (uv - vec2(0.5, 0.8))*vec2(2.0, 7.0); c *= 1.0 - 0.5*exp(-dot(hv, hv));
        gl_FragColor = vec4(c, 1.0); }`,
    // Space: total solar eclipse in the upper right, corona streamers and a diamond ring bead
    eclipse: `
      float stf(vec2 fc, float sc, float th, float t){
        vec2 id = floor(fc/sc); vec2 f = fract(fc/sc) - 0.5;
        float h = hash(id + sc); if (h < th) return 0.0;
        vec2 o = (vec2(hash(id + 3.7), hash(id + 9.1)) - 0.5)*0.5; float b = (h - th)/(1.0 - th);
        vec2 d = (f - o)*sc; return exp(-dot(d, d)/(0.5 + 1.6*b*b))*(0.3 + 0.7*b)*(0.8 + 0.2*sin(t*(0.5 + b) + h*70.0)); }
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT;
        vec2 ctr = vec2(0.84, 0.69)*uRes; float rm = 0.115;
        vec2 p = (fc - ctr)/uRes.y; float r = length(p), a = atan(p.y, p.x);
        vec3 c = mix(uX3, uBg, smoothstep(0.0, 0.75, uv.y));
        c += uX2*0.42*exp(-uv.y*9.0) + uAc*0.06*exp(-uv.y*3.5);
        c += mix(uFg, uX1, 0.3)*stf(fc, 26.0, 0.965, t)*smoothstep(0.25, 0.6, uv.y);
        float x = max(r - rm, 0.0); vec2 cs = vec2(cos(a), sin(a));
        float n1 = fbm(cs*2.6 + vec2(x*0.9, t*0.008));
        float n2 = fbm(cs*7.5 + vec2(x*2.5 - t*0.015, 3.0));
        float lobes = 0.45 + 0.55*pow(abs(cos(a - 0.4)), 2.5);
        float cor = exp(-x*30.0)*0.9 + exp(-x*4.5)*n1*n1*2.4*lobes + exp(-x*11.0)*smoothstep(0.45, 0.8, n2)*0.7;
        vec3 cc = mix(uAc2, uX1, smoothstep(0.0, 0.35, x));
        float rim = smoothstep(rm*0.995, rm*1.004, r);
        c += cc*cor*rim*0.62;
        float pro = smoothstep(0.62, 0.8, noise(cs*11.0 + vec2(t*0.03, 0.0)))*exp(-x*140.0);
        c += uAc*pro*rim*1.6 + uAc*exp(-sq(x/0.004))*rim*0.5;
        c = mix(c, uBg*0.6 + uX1*0.004*(1.0 - r/rm), 1.0 - rim);
        vec2 bp = ctr/uRes.y + rm*1.005*vec2(cos(2.45), sin(2.45));
        vec2 bd = fc/uRes.y - bp; float br = 0.85 + 0.15*sin(t*0.35);
        c += uFg*(exp(-dot(bd, bd)/0.000025)*1.4 + exp(-dot(bd, bd)/0.0006)*0.35)*br;
        c += uFg*br*0.3*(exp(-abs(bd.x)*900.0)*exp(-abs(bd.y)*25.0) + exp(-abs(bd.y)*900.0)*exp(-abs(bd.x)*25.0));
        c += uAc2*exp(-r*2.2)*0.05*rim;
        vec2 v = uv - vec2(0.45, 0.55); c *= 1.0 - 0.25*exp(-dot(v*vec2(1.5, 2.2), v*vec2(1.5, 2.2))*4.0);
        gl_FragColor = vec4(c, 1.0); }`,
    // Space: dotted holographic globe with satellites tracing orbits
    satorbits: `
      float stf(vec2 fc, float sc, float th, float t){
        vec2 id = floor(fc/sc); vec2 f = fract(fc/sc) - 0.5;
        float h = hash(id + sc); if (h < th) return 0.0;
        vec2 o = (vec2(hash(id + 3.7), hash(id + 9.1)) - 0.5)*0.5; float b = (h - th)/(1.0 - th);
        vec2 d = (f - o)*sc; return exp(-dot(d, d)/(0.5 + 1.6*b*b))*(0.3 + 0.7*b)*(0.8 + 0.2*sin(t*(0.5 + b) + h*70.0)); }
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT;
        vec2 ctr = vec2(0.12, 0.45)*uRes; float R = 0.34;
        vec2 p = (fc - ctr)/uRes.y; float pr = length(p)/R;
        vec3 c = mix(uBg, uBg2, uv.y*0.8);
        c += mix(uFg, uX1, 0.4)*(stf(fc, 12.0, 0.955, t) + stf(fc + 11.0, 38.0, 0.92, t))*0.8;
        c += uX1*0.4*exp(-max(pr - 1.0, 0.0)*R*24.0)*smoothstep(0.97, 1.0, pr);
        vec3 Ls = normalize(vec3(0.85, 0.35, 0.3));
        if (pr < 1.0){
          vec2 q = p/R; float nz = sqrt(max(1.0 - dot(q, q), 0.0)); vec3 n0 = vec3(q, nz);
          float tl = 0.4; vec3 n = vec3(cos(tl)*n0.x - sin(tl)*n0.y, sin(tl)*n0.x + cos(tl)*n0.y, n0.z);
          float sp = t*0.03; vec3 nr = vec3(cos(sp)*n.x + sin(sp)*n.z, n.y, -sin(sp)*n.x + cos(sp)*n.z);
          float lon = atan(nr.x, nr.z), lat = asin(clamp(nr.y, -1.0, 1.0));
          float land = smoothstep(0.5, 0.53, fbm(nr.xy*1.7 + nr.z*vec2(1.1, -0.8) + 3.0));
          vec2 cell = vec2(lon/6.2832*144.0, lat/3.1416*72.0);
          float dd = length(fract(cell) - 0.5);
          float dm = smoothstep(0.34, 0.16, dd)*smoothstep(0.0, 0.25, nz);
          float day = smoothstep(-0.2, 0.3, dot(n0, Ls));
          vec3 gc = (uBg2*1.3 + uX1*0.05)*(0.25 + 0.75*day);
          gc += uAc*dm*land*(0.2 + 0.8*day)*0.85;
          gc += uX2*dm*land*(1.0 - day)*step(0.55, hash(floor(cell)))*0.9;
          gc += uAc*dm*(1.0 - land)*0.04*day;
          vec2 gq = abs(fract(vec2(lon/6.2832*12.0, lat/3.1416*6.0)) - 0.5);
          vec2 gw = fwidth(vec2(lon/6.2832*12.0, lat/3.1416*6.0));
          float grid = max(smoothstep(gw.x*1.5, 0.0, 0.5 - gq.x), smoothstep(gw.y*1.5, 0.0, 0.5 - gq.y));
          gc += uX1*grid*0.1*smoothstep(0.0, 0.3, nz);
          gc += uX1*pow(1.0 - nz, 3.0)*(0.25 + 0.75*day)*0.9;
          c = mix(c, gc, smoothstep(1.0, 0.994, pr));
        }
        float phs[3] = float[](0.25, -0.55, 1.05);
        float cis[3] = float[](0.26, 0.42, 0.17);
        for (int i = 0; i < 3; i++){ float fi = float(i);
          float ph = phs[i], ci = cis[i];
          float ro = R*(1.3 + 0.38*fi);
          vec2 e = vec2(cos(ph)*p.x + sin(ph)*p.y, -sin(ph)*p.x + cos(ph)*p.y);
          vec2 ee = vec2(e.x, e.y/ci); float th = atan(ee.y, ee.x);
          float dl = abs(length(ee) - ro)*(ci + (1.0 - ci)*abs(cos(th)));
          float hid = 1.0 - step(0.0, sin(th))*step(pr, 1.0);
          float w = 1.3/uRes.y; float ln = exp(-dl*dl/(w*w));
          c += uAc*ln*0.16*hid;
          for (int j = 0; j < 2; j++){ float fj = float(j);
            float ts = t*(0.16 - fi*0.035) + fi*2.1 + fj*3.1416;
            float dth = mod(ts - th, 6.2832);
            c += mix(uAc, uAc2, 0.3)*ln*exp(-dth*2.5)*hid*0.9;
            vec2 sp2 = vec2(ro*cos(ts), ro*ci*sin(ts));
            float sh = 1.0 - step(0.0, sin(ts))*step(length(sp2), R);
            float dh = length(e - sp2)*uRes.y;
            c += (uFg*exp(-dh*dh/4.0) + uAc*exp(-dh*dh/60.0)*0.5)*sh;
          }
        }
        vec2 v = uv - vec2(0.5, 0.55); c *= 1.0 - 0.22*exp(-dot(v*vec2(1.5, 2.2), v*vec2(1.5, 2.2))*4.0);
        gl_FragColor = vec4(c, 1.0); }`,
    // Space: half-lit Earth rising over a cratered moon horizon
    earthrise: `
      float stf(vec2 fc, float sc, float th, float t){
        vec2 id = floor(fc/sc); vec2 f = fract(fc/sc) - 0.5;
        float h = hash(id + sc); if (h < th) return 0.0;
        vec2 o = (vec2(hash(id + 3.7), hash(id + 9.1)) - 0.5)*0.5; float b = (h - th)/(1.0 - th);
        vec2 d = (f - o)*sc; return exp(-dot(d, d)/(0.5 + 1.6*b*b))*(0.3 + 0.7*b)*(0.8 + 0.2*sin(t*(0.5 + b) + h*70.0)); }
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT; float asp = uRes.x/uRes.y;
        vec2 pp = uv*vec2(asp, 1.0);
        vec3 c = uBg + uBg2*smoothstep(0.2, 1.0, uv.y)*0.6;
        c += mix(uFg, uAc, 0.2)*stf(fc, 22.0, 0.95, t)*0.7;
        vec3 Ls = normalize(vec3(0.9, 0.12, 0.4));
        vec2 ec = vec2(0.175, 0.36)*uRes; float R = 0.15;
        vec2 p = (fc - ec)/uRes.y; float pr = length(p)/R;
        if (pr < 1.0){
          vec2 q = p/R; float nz = sqrt(max(1.0 - dot(q, q), 0.0)); vec3 n = vec3(q, nz);
          float tl = 0.35; vec3 m = vec3(cos(tl)*n.x - sin(tl)*n.y, sin(tl)*n.x + cos(tl)*n.y, n.z);
          float sp = t*0.012; vec3 nr = vec3(cos(sp)*m.x + sin(sp)*m.z, m.y, -sin(sp)*m.x + cos(sp)*m.z);
          float land = smoothstep(0.52, 0.57, fbm(nr.xy*1.8 + nr.z*vec2(0.9, -1.3) + 11.0));
          float cl = fbm(vec2(nr.x*2.4 + t*0.004, nr.y*5.0) + nr.z*vec2(1.7, 0.6) + 2.0);
          float clouds = smoothstep(0.48, 0.75, cl);
          vec3 sf = mix(uX1, uX2, land);
          sf = mix(sf, uAc2, clouds*0.85);
          float nl = dot(n, Ls); float dif = smoothstep(-0.04, 0.5, nl);
          vec3 col = sf*(0.015 + dif);
          col += uFg*pow(max(dot(reflect(-Ls, n), vec3(0.0, 0.0, 1.0)), 0.0), 30.0)*(1.0 - land)*(1.0 - clouds)*0.45;
          col += uAc*pow(1.0 - nz, 2.5)*smoothstep(-0.1, 0.3, nl)*0.9;
          c = mix(c, col, smoothstep(1.0, 0.99, pr));
        }
        c += uAc*0.3*exp(-max(pr - 1.0, 0.0)*R*35.0)*smoothstep(0.98, 1.0, pr)*smoothstep(-0.3, 0.6, dot(normalize(p), Ls.xy));
        float hx = pp.x - 0.5*asp;
        float hy = 0.25 - 0.035*hx*hx + 0.012*sin(pp.x*2.6 + 0.5) + 0.006*sin(pp.x*8.3 + 1.0) + 0.002*noise(vec2(pp.x*40.0, 0.0));
        if (uv.y < hy){
          float dz = 1.0/(hy - uv.y + 0.025);
          vec2 gp = vec2(hx*dz*0.7, dz);
          float g = fbm(gp*vec2(1.6, 0.7));
          float fine = smoothstep(28.0, 6.0, dz);
          vec2 cg = gp*vec2(0.55, 0.32); vec2 ci = floor(cg), cf = fract(cg);
          float sh = 0.0;
          for (int k = 0; k < 9; k++){
            vec2 nb = vec2(float(k - 3*(k/3)) - 1.0, float(k/3) - 1.0);
            float h = hash(ci + nb); if (h < 0.45) continue;
            vec2 o = nb + vec2(hash(ci + nb + 2.3), hash(ci + nb + 5.1))*0.8 + 0.1;
            float rad = 0.12 + 0.3*(h - 0.45);
            vec2 dv = (cf - o)/rad; float dr = length(dv);
            sh += (-dv.x*0.9)*smoothstep(1.0, 0.85, dr)*0.5;
            sh += dv.x*0.8*smoothstep(0.75, 1.0, dr)*smoothstep(1.35, 1.0, dr);
          }
          float lit = 0.22 + 0.55*g + sh*fine*0.6;
          lit *= 0.55 + 0.45*smoothstep(0.0, hy, uv.y);
          vec3 gc = uX3*clamp(lit, 0.02, 1.2)*0.6;
          gc += uX3*0.3*exp(-(hy - uv.y)*70.0);
          c = gc;
        }
        vec2 v = uv - vec2(0.5, 0.55); c *= 1.0 - 0.2*exp(-dot(v*vec2(1.5, 2.2), v*vec2(1.5, 2.2))*4.0);
        gl_FragColor = vec4(c, 1.0); }`,
    // Space: star nursery, rim-lit dust pillars in glowing gas
    starnursery: `
      float pil(vec2 p, float n){
        float d = 0.0;
        for (int i = 0; i < 3; i++){ float fi = float(i);
          vec4 P = i == 0 ? vec4(0.3, 0.78, 0.15, 0.07) : (i == 1 ? vec4(1.63, 0.6, 0.13, -0.09) : vec4(1.39, 0.4, 0.075, 0.12));
          float top = P.y; float h = clamp(p.y/top, 0.0, 1.0);
          float xc = P.x + P.w*p.y + 0.03*sin(p.y*5.0 + fi*2.0) + 0.015*sin(p.y*13.0 + fi*5.0);
          float w = P.z*(1.0 - 0.45*h)*(0.8 + 0.4*noise(vec2(p.y*5.0, fi*7.0))) + 0.025*smoothstep(0.75, 1.0, h);
          float dx = abs(p.x - xc);
          float sd = max(dx - w, p.y - top);
          float ty = p.y - (top - w*0.8);
          sd = ty > 0.0 ? length(vec2(max(dx - w*0.2, 0.0), ty)) - w*0.8 : sd;
          sd += (n - 0.5)*0.14;
          d = max(d, smoothstep(0.018, -0.012, sd));
        }
        return d; }
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT; float asp = uRes.x/uRes.y;
        vec2 p = uv*vec2(asp, 1.0);
        float g1 = fbm(p*1.3 + vec2(t*0.004, 0.0));
        float g2 = fbm(p*2.6 + g1*1.6 - vec2(3.0, t*0.003));
        vec3 c = mix(uBg, uBg2, uv.y);
        c = mix(c, uX1*0.5, smoothstep(0.35, 0.85, g1)*0.8);
        c += uAc*smoothstep(0.5, 0.9, g2)*0.3*(0.4 + 0.6*uv.y);
        c += uX2*smoothstep(0.55, 0.85, g1*g2*1.8)*0.22;
        vec2 src = vec2(0.95*asp, 1.1);
        c += uAc2*0.2*exp(-length(p - src)*2.2);
        vec2 cm = (uv - vec2(0.5, 0.55))*vec2(1.4, 2.0); c *= 1.0 - 0.45*exp(-dot(cm, cm)*3.0);
        float n = fbm(p*3.2 + vec2(0.0, t*0.004));
        float n2 = fbm(p*11.0 + n*2.0 - vec2(0.0, t*0.006));
        float nn = n*0.75 + n2*0.25;
        vec2 Ld = normalize(src - p);
        float dn = pil(p, nn), dl = pil(p + Ld*0.01, nn), dw = pil(p + Ld*0.05, nn);
        float rim = clamp(dn - dl, 0.0, 1.0)*(0.45 + 0.9*n2);
        float lit = clamp(dn - dw, 0.0, 1.0);
        vec3 body = uX3*(0.25 + 0.9*n2*n) + uX2*0.12*n2;
        body = mix(body, uAc*0.55*(0.5 + n2), lit*0.55);
        c = mix(c, body, dn*0.93);
        c += mix(uAc, uAc2, 0.35)*rim*1.1;
        c += uAc2*rim*smoothstep(0.3, 0.8, uv.y)*0.35;
        vec2 cell = fc/70.0; vec2 id = floor(cell); vec2 f = fract(cell) - 0.5;
        float h = hash(id + 4.0);
        vec2 o = (vec2(hash(id + 1.3), hash(id + 8.8)) - 0.5)*0.4; vec2 d = (f - o)*70.0;
        float b = smoothstep(0.86, 1.0, h);
        float st = exp(-dot(d, d)/(0.8 + 3.0*b)) + b*0.35*(exp(-abs(d.x)*0.7)*exp(-abs(d.y)*0.09) + exp(-abs(d.y)*0.7)*exp(-abs(d.x)*0.09));
        vec2 c9 = fc/9.0; vec2 i9 = floor(c9); vec2 f9 = fract(c9) - 0.5 - (vec2(hash(i9), hash(i9 + 2.0)) - 0.5)*0.4;
        float st2 = exp(-dot(f9, f9)*30.0)*step(0.95, hash(i9 + 7.0));
        c += mix(uFg, uAc2, 0.4)*(st*step(0.8, h)*(0.6 + 0.4*sin(t*0.6 + h*40.0)) + st2*0.5)*(1.0 - dn*0.85);
        gl_FragColor = vec4(c, 1.0); }`,
    // Space: pulsar with sweeping lighthouse beams, dipole field lines and a remnant shell
    pulsar: `
      float stf(vec2 fc, float sc, float th, float t){
        vec2 id = floor(fc/sc); vec2 f = fract(fc/sc) - 0.5;
        float h = hash(id + sc); if (h < th) return 0.0;
        vec2 o = (vec2(hash(id + 3.7), hash(id + 9.1)) - 0.5)*0.5; float b = (h - th)/(1.0 - th);
        vec2 d = (f - o)*sc; return exp(-dot(d, d)/(0.5 + 1.6*b*b))*(0.3 + 0.7*b)*(0.8 + 0.2*sin(t*(0.5 + b) + h*70.0)); }
      void main(){
        vec2 fc = gl_FragCoord.xy; vec2 uv = fc/uRes; float t = uT;
        vec2 ctr = vec2(0.845, 0.6)*uRes;
        vec2 d = (fc - ctr)/uRes.y; float r = length(d);
        vec3 c = mix(uBg, uBg2, uv.y);
        c += mix(uFg, uX2, 0.3)*(stf(fc, 11.0, 0.95, t) + 1.2*stf(fc + 13.0, 34.0, 0.91, t));
        float n1 = fbm(d*2.6 + vec2(t*0.004, 1.0));
        float n2 = fbm(d*6.5 + n1*2.2 + 5.0);
        float shell = exp(-sq((r - 0.36 - 0.12*(n1 - 0.5))/0.11));
        c += mix(uX3*2.0, uX2*0.7, n1)*smoothstep(0.35, 0.85, n1)*exp(-r*1.8)*0.8;
        c += uX1*smoothstep(0.52, 0.82, n2)*shell*0.5;
        float w = t*0.42;
        vec3 S = normalize(vec3(-0.3, 1.0, 0.3));
        vec3 E1 = normalize(cross(S, vec3(0.0, 0.0, 1.0))); vec3 E2 = cross(S, E1);
        float al = 0.62; vec3 B = cos(al)*S + sin(al)*(cos(w)*E1 + sin(w)*E2);
        float bl = length(B.xy); vec2 bd = B.xy/max(bl, 1e-3); vec2 bp = vec2(-bd.y, bd.x);
        for (int k = 0; k < 2; k++){ float sg = k == 0 ? 1.0 : -1.0;
          float along = dot(d, bd)*sg, perp = abs(dot(d, bp));
          float wdt = 0.003 + max(along, 0.0)*0.13;
          float I = exp(-sq(perp/wdt))*exp(-max(along, 0.0)*1.5)*smoothstep(0.0, 0.015, along)*smoothstep(bl*1.15, bl*0.25, along);
          float tw = 0.75 + 0.25*sin(along*40.0 - t*3.0);
          float face = clamp(B.z*sg, 0.0, 1.0);
          c += mix(uAc2, uAc, smoothstep(0.0, 0.5, along))*I*tw*(0.75 + 0.6*face);
        }
        float cth = dot(d, bd)/max(r, 1e-4); float s2 = max(1.0 - cth*cth, 0.015);
        float V = r/s2; float fl = abs(fract(log(V)*2.4 + 0.3) - 0.5);
        float fw = fwidth(log(V)*2.4);
        c += uAc*smoothstep(fw*1.5, 0.0, fl)*exp(-r*6.0)*smoothstep(0.012, 0.035, r)*0.6*(0.5 + 0.5*bl);
        float face = pow(abs(B.z), 6.0);
        c += (uFg*(exp(-r*r/0.00005) + 0.2*exp(-r*30.0)) + uAc2*0.25*exp(-r*9.0))*(1.0 + 1.4*face);
        vec2 v = uv - vec2(0.48, 0.55); c *= 1.0 - 0.3*exp(-dot(v*vec2(1.5, 2.2), v*vec2(1.5, 2.2))*4.0);
        gl_FragColor = vec4(c, 1.0); }`,
    // ---- SET C (end)
    // ---- SET D (begin)
    abyssrays: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        float depth = 1.0 - uv.y;
        vec3 c = mix(uBg2*1.6, uBg, smoothstep(0.0, 0.95, depth));
        c = mix(c, uX3, smoothstep(0.5, 1.0, depth)*0.5);
        float sh = noise(vec2(p.x*7.0 + t*0.12, t*0.2 + p.x*1.7));
        c += uAc2*smoothstep(0.86, 1.0, uv.y)*(0.05 + 0.12*sh);
        vec2 src = vec2(asp*(0.5 + 0.06*sin(t*0.04)), 1.5);
        vec2 d = p - src; float a = atan(d.x, -d.y);
        float r = (0.5 + 0.5*sin(a*21.0 + t*0.19 + sin(a*6.0 - t*0.11)*1.6))*(0.55 + 0.45*sin(a*34.0 - t*0.15 + 1.3));
        r += 0.7*smoothstep(0.5, 0.9, noise(vec2(a*13.0, t*0.07)));
        float fall = exp(-depth*2.4)*(0.6 + 0.4*smoothstep(0.2, 0.9, abs(uv.x - 0.5)*2.0));
        vec3 rc = mix(uAc, uAc2, 0.35);
        c += rc*r*fall*0.16;
        float lit = 0.35 + 1.6*r*exp(-depth*1.6);
        for (int i = 0; i < 3; i++){ float fi = float(i);
          vec2 g = p*(6.0 + fi*5.0) + vec2(0.25*sin(t*0.05 + fi*2.0), t*(0.05 + fi*0.035));
          vec2 id = floor(g), f = fract(g) - 0.5; float h = hash(id + fi*13.0); if (h < 0.62) continue;
          vec2 o = (vec2(hash(id + 2.3), hash(id + 7.1)) - 0.5)*0.55 + 0.06*vec2(sin(t*0.35 + h*30.0), cos(t*0.27 + h*20.0));
          float dd = length(f - o); float sz = 0.035 + 0.05*h*(1.0 - fi*0.25);
          c += mix(uX1, uFg, 0.45)*smoothstep(sz, sz*0.15, dd)*(0.12 + 0.09*fi)*lit*(0.6 + 0.4*sin(t*0.5 + h*40.0)); }
        float bed = 0.07 + 0.04*noise(vec2(p.x*2.2, 3.0)) + 0.02*noise(vec2(p.x*7.0, 5.0));
        c = mix(c, uX3*0.55, smoothstep(bed + 0.006, bed - 0.006, uv.y));
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.9;
        gl_FragColor = vec4(c, 1.0); }`,
    moonsea: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        float hz = 0.4; vec2 mc = vec2(asp*0.15, 0.73); float mr = 0.058;
        float land = hz + 0.045*smoothstep(0.0, 0.25, p.x - asp*0.66)*(0.75 + 0.25*noise(vec2(p.x*5.0, 1.0))) + 0.02*smoothstep(0.0, 0.12, p.x - asp*0.86);
        vec3 c;
        if (uv.y > hz) {
          float sy = (uv.y - hz)/(1.0 - hz); float md = length(p - mc);
          c = mix(uBg2, uBg, smoothstep(0.0, 0.85, sy));
          c += uAc2*exp(-md*3.5)*0.2 + uAc*exp(-md*12.0)*0.22;
          vec2 sp = floor(gl_FragCoord.xy/2.0);
          c += uFg*step(0.9985, hash(sp))*smoothstep(0.2, 0.6, sy)*smoothstep(0.15, 0.4, md)*0.5;
          float mar = noise((p - mc)*38.0)*0.6 + noise((p - mc)*85.0 + 3.0)*0.4;
          vec3 moon = uAc*(0.8 + 0.28*mar)*(1.0 - 0.25*smoothstep(0.0, mr, length(p - mc + vec2(0.02, -0.015))));
          c = mix(c, moon, smoothstep(mr, mr - 0.003, md));
          float cl = fbm(vec2(p.x*1.3 - t*0.008, uv.y*5.5 + 1.0));
          float band = smoothstep(0.52, 0.8, cl)*smoothstep(0.95, 0.5, sy)*smoothstep(0.02, 0.2, sy);
          c = mix(c, mix(uX2*1.2, uAc2*0.55, exp(-md*3.0)), band*0.55);
          c += uX1*0.22*exp(-(uv.y - hz)*22.0);
          if (uv.y < land) c = mix(uX3, uX2*0.5, smoothstep(hz, land, uv.y)*0.0) + uX1*0.05*exp(-(uv.y - hz)*40.0);
        } else {
          float dy = hz - uv.y; float z = 1.0/(dy + 0.025);
          float fade = smoothstep(0.0, 0.1, dy);
          vec2 q = vec2((p.x - asp*0.5)*z, z*2.2);
          float n1 = noise(q*vec2(0.9, 1.0) + vec2(t*0.06, -t*0.45));
          float n2 = noise(q*vec2(2.3, 2.0) + vec2(-t*0.05, -t*0.7) + 5.0);
          float wv = mix(0.5, n1*0.62 + n2*0.38, fade);
          vec3 sea = mix(uX1*0.4, uX3*0.9, smoothstep(0.0, 0.3, dy))*(0.7 + 0.6*wv);
          float col = exp(-sq((p.x - mc.x)/(0.035 + dy*0.32)));
          sea += uAc*smoothstep(0.56, 0.8, wv)*col*1.0 + uAc2*col*0.07*(1.0 - dy*2.0);
          sea += uX1*0.25*exp(-dy*28.0);
          c = sea;
        }
        vec2 v = uv - vec2(0.5, 0.45); c *= 1.0 - dot(v, v)*0.8;
        gl_FragColor = vec4(c, 1.0); }`,
    pinemist: `
      float pines(vec2 p, float seed, float dens, float base, float hmin, float hmax){
        float cx = p.x*dens, id = floor(cx), m = 0.0, aa = dens/uRes.y*1.6;
        float b = base + 0.025*sin(p.x*1.3 + seed) + 0.012*sin(p.x*3.7 + seed*2.0);
        float y = (p.y - b)*dens;
        for (int k = -1; k <= 1; k++){
          float cid = id + float(k); float r = hash(vec2(cid, seed));
          float th = mix(hmin, hmax, r*r)*dens;
          float ctr = cid + 0.5 + (hash(vec2(cid, seed + 7.0)) - 0.5)*0.6;
          float u = clamp(y/th, 0.0, 1.0);
          float w = (0.3 + 0.14*r)*(1.0 - u)*(1.0 - 0.38*fract(u*(5.0 + 3.0*r) + r)) + 0.02;
          m = max(m, smoothstep(w + aa, w - aa, abs(cx - ctr))*smoothstep(th + aa, th - aa, y)); }
        return max(m, smoothstep(aa, -aa, y)); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        vec3 c = mix(uBg2*1.25, uBg, smoothstep(0.3, 1.0, uv.y));
        vec2 sun = vec2(asp*0.74, 0.43);
        c += uAc*0.32*exp(-length((p - sun)*vec2(0.6, 1.6))*3.0) + uAc*0.5*exp(-length(p - sun)*14.0);
        float ridge = 0.42 + 0.1*fbm(vec2(p.x*0.9 + 2.0, 0.7));
        c = mix(c, mix(uX2, uX1, 0.55), smoothstep(ridge + 0.003, ridge - 0.003, uv.y)*0.55);
        for (int i = 0; i < 5; i++){ float fi = float(i); float z = fi/4.0;
          vec2 q = p + vec2(t*0.002*(1.0 + fi*1.5) + fi*3.7, 0.0);
          float m = pines(q, fi*11.0 + 1.0, mix(26.0, 4.2, z), mix(0.36, -0.02, z), mix(0.04, 0.32, z), mix(0.1, 0.62, z));
          vec3 lc = mix(mix(uX1, uX2, 0.4)*1.05, uBg*0.4, pow(z, 0.7));
          c = mix(c, lc, m);
          float mb = mix(0.36, -0.02, z) + 0.06;
          float fg = noise(vec2(q.x*(1.5 + fi*0.4) - t*0.02*(1.0 + fi), uv.y*4.0 + fi*5.0));
          float mist = smoothstep(mb + 0.12, mb - 0.06, uv.y)*(0.35 + 0.65*fg)*(0.5 - z*0.28);
          c = mix(c, mix(uX1, uAc2, 0.35) + uAc*0.15*exp(-length(p - sun)*2.5), mist); }
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.7;
        gl_FragColor = vec4(c, 1.0); }`,
    canopy: `
      float sdLeaf(vec2 q, float r, float d){ q = abs(q); float b = sqrt(r*r - d*d);
        return ((q.y - b)*d > q.x*b) ? length(q - vec2(0.0, b)) : length(q - vec2(-d, 0.0)) - r; }
      float leaves(vec2 p, float sc, float seed, float blur, float t){
        vec2 g = p*sc, id = floor(g); float m = 0.0;
        for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++){
          vec2 cid = id + vec2(float(x), float(y)); float h = hash(cid + seed);
          if (h < 0.18) continue;
          vec2 o = cid + 0.5 + (vec2(hash(cid + seed + 1.7), hash(cid + seed + 4.3)) - 0.5)*0.8;
          float a = h*6.2831 + 0.18*sin(t*(0.45 + 0.3*h) + h*20.0);
          o += 0.05*vec2(sin(t*0.5 + h*9.0), cos(t*0.4 + h*7.0));
          vec2 q = g - o; q = mat2(cos(a), -sin(a), sin(a), cos(a))*q;
          float s = 0.75 + 0.5*hash(cid + seed + 9.1);
          float d = sdLeaf(q/s, 0.62, 0.42)*s;
          m = max(m, smoothstep(blur, -blur, d)); }
        return m; }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        vec3 wall = mix(uBg, uBg2, 0.35 + 0.65*noise(p*9.0)*noise(p*31.0 + 4.0));
        vec2 ld = normalize(vec2(1.0, -0.55));
        float across = dot(p - vec2(asp*0.5, 0.5), vec2(-ld.y, ld.x));
        float beam = smoothstep(0.34, 0.06, abs(abs(across) - 0.52));
        float hm = exp(-sq((uv.x - 0.5)/0.28) - sq((uv.y - 0.8)/0.09));
        float cm = smoothstep(0.18, 0.62, length((uv - vec2(0.5, 0.5))*vec2(1.5, 1.0)));
        float sway = 0.03*sin(t*0.23) + 0.015*sin(t*0.61 + 1.0);
        float far = leaves(p + vec2(sway*1.6, 0.0), 6.5, 3.0, 0.12, t*0.8);
        float near = leaves(p + vec2(sway, sway*0.4) + 7.0, 3.6, 11.0, 0.035, t);
        float light = beam*(1.0 - 0.8*far)*(1.0 - 0.92*near)*(0.2 + 0.8*cm)*(1.0 - 0.6*hm);
        vec3 c = wall*(0.7 + 0.3*cm);
        vec3 sunc = mix(uAc, uAc2, 0.3 + 0.3*sin(p.x*0.8 + t*0.03));
        c += sunc*light*0.62;
        c = mix(c, c*mix(vec3(1.0), uX1*2.0, 0.35), (far*0.6 + near*0.4)*beam);
        float fl = smoothstep(0.62, 0.75, noise(p*5.0 + vec2(t*0.05, -t*0.03)))*beam*(1.0 - near);
        c += uAc2*fl*0.18*cm;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.6;
        gl_FragColor = vec4(c, 1.0); }`,
    flurry: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        vec3 c = mix(uBg2*1.15, uBg, smoothstep(0.05, 1.0, uv.y));
        vec2 lamp = vec2(asp*0.07, 0.97);
        c += uAc*0.3*exp(-length(p - lamp)*2.4) + uX1*0.16*exp(-length(p - vec2(asp*0.97, 0.28))*2.2);
        float hl = 0.2 + 0.05*noise(vec2(p.x*1.6, 2.0));
        c = mix(c, uX3*1.2, smoothstep(hl + 0.004, hl - 0.004, uv.y)*0.5);
        float gy = 0.095 + 0.022*sin(p.x*2.3 + 1.0) + 0.012*sin(p.x*5.3);
        vec3 snowg = mix(uX2*0.8, uAc2*0.3, smoothstep(gy - 0.1, gy, uv.y)) + uAc*0.12*exp(-length(p - vec2(asp*0.07, 0.1))*3.0);
        c = mix(c, snowg, smoothstep(gy + 0.003, gy - 0.003, uv.y));
        float cm = smoothstep(0.2, 0.75, length((uv - vec2(0.5, 0.55))*vec2(1.4, 1.0)));
        for (int i = 0; i < 5; i++){ float fi = float(i); float z = fi/4.0;
          float sc = mix(24.0, 3.0, z); float sp = mix(0.035, 0.15, z);
          vec2 g = p*sc + vec2(t*0.02*sc*(0.5 + z), t*sp*sc);
          vec2 id = floor(g), f = fract(g) - 0.5; float h = hash(id + fi*17.3);
          if (h < mix(0.55, 0.8, z)) continue;
          vec2 o = (vec2(hash(id + 3.7), hash(id + 9.1)) - 0.5)*0.3; o.x += 0.11*sin(t*(0.5 + h) + h*40.0);
          float r = mix(0.07, 0.2, z)*(0.6 + 0.4*h); float d = length(f - o);
          float flake = smoothstep(r, r*mix(0.55, 0.05, z), d);
          vec3 sc3 = mix(mix(uAc2, uFg, 0.5), uAc, exp(-length(p - lamp)*2.0)*0.6);
          c += sc3*flake*mix(0.3, 0.42, z)*mix(1.0, cm, z*0.9)*mix(0.7, 1.0, z); }
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.6;
        gl_FragColor = vec4(c, 1.0); }`,
    stainedglass: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        vec2 g = p*5.2, id = floor(g), f = fract(g); vec2 mr = vec2(0.0), mb = vec2(0.0); float md = 8.0;
        for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++){
          vec2 b = vec2(float(x), float(y)); vec2 h = vec2(hash(id + b), hash(id + b + 19.7));
          vec2 r = b + 0.5 + 0.36*sin(t*0.06 + 6.2831*h) - f; float d = dot(r, r);
          if (d < md){ md = d; mr = r; mb = b; } }
        float ed = 8.0;
        for (int y = -2; y <= 2; y++) for (int x = -2; x <= 2; x++){
          vec2 b = mb + vec2(float(x), float(y)); vec2 h = vec2(hash(id + b), hash(id + b + 19.7));
          vec2 r = b + 0.5 + 0.36*sin(t*0.06 + 6.2831*h) - f;
          if (dot(mr - r, mr - r) > 1e-5) ed = min(ed, dot(0.5*(mr + r), normalize(r - mr))); }
        vec2 cid = id + mb; float h = hash(cid*1.31 + 4.0);
        vec3 cols[5] = vec3[](uAc, uAc2, uX1, uX2, uX3);
        vec3 gc = cols[int(h*5.0) % 5];
        float tex = 0.82 + 0.18*noise(p*22.0 + h*10.0) + 0.04*sin((p.x*0.7 + p.y)*70.0 + h*30.0);
        vec2 lp = vec2(asp*(0.5 + 0.45*sin(t*0.03)), 0.5 + 0.38*cos(t*0.023));
        float light = 0.13 + 1.15*exp(-dot(p - lp, p - lp)*1.6);
        float hm = exp(-sq((uv.x - 0.5)/0.28) - sq((uv.y - 0.8)/0.09));
        float cm = mix(0.28, 1.0, smoothstep(0.15, 0.7, length((uv - vec2(0.5, 0.5))*vec2(1.5, 1.0))));
        vec3 glass = gc*tex*light*(0.55 + 0.45*sqrt(1.0 - clamp(md*1.6, 0.0, 1.0)))*(0.85 + 0.15*sin(t*0.2 + h*20.0))*cm*(1.0 - 0.5*hm);
        float lead = smoothstep(0.03, 0.05, ed);
        vec3 lc = uBg*0.6 + uFg*0.06*smoothstep(0.03, 0.0, abs(ed - 0.012));
        vec3 c = mix(lc, glass*0.6 + uBg*0.4, lead);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.7;
        gl_FragColor = vec4(c, 1.0); }`,
    blackmarble: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0)*1.1; float t = uT*0.012;
        vec2 q = vec2(fbm(p*1.2 + vec2(t, 0.0)), fbm(p*1.2 + vec2(5.2, 1.3) - t));
        float n = fbm(p*1.6 + 2.4*q + vec2(0.0, t*0.6));
        float v1 = p.x*0.9 + p.y*1.3 + n*4.2;
        float vein = pow(1.0 - abs(sin(v1*3.1416*1.1)), 28.0);
        float vein2 = pow(1.0 - abs(sin((p.x*1.7 - p.y*0.6 + q.y*5.0)*3.1416*1.6)), 60.0);
        vec3 c = mix(uBg, uBg2*1.25, smoothstep(0.25, 0.8, n));
        c = mix(c, uX3*1.2, smoothstep(0.55, 0.85, q.x)*0.35);
        float cm = mix(0.35, 1.0, smoothstep(0.15, 0.65, length((uv - vec2(0.5, 0.5))*vec2(1.5, 1.0))));
        float glint = 0.6 + 0.4*sin(v1*2.0 - uT*0.25);
        cm *= 1.0 - 0.45*exp(-sq((uv.x - 0.5)/0.28) - sq((uv.y - 0.8)/0.09));
        c += uAc*vein*(0.55 + 0.45*glint)*cm*smoothstep(0.25, 0.6, q.y + 0.2);
        c += uAc2*vein2*0.35*cm;
        c += uX1*0.05*smoothstep(0.6, 0.9, n);
        float sw = exp(-sq((uv.x - uv.y*0.5) - mod(uT*0.03, 2.2) + 0.6)*10.0);
        c += uFg*0.035*sw;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.8;
        gl_FragColor = vec4(c, 1.0); }`,
    opart: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        vec2 c1 = vec2(asp*0.5 + 0.42*sin(t*0.029), 0.5 + 0.25*cos(t*0.023));
        vec2 c2 = vec2(asp*0.5 + 0.42*sin(t*0.021 + 2.1), 0.5 + 0.25*cos(t*0.033 + 1.0));
        float k = 40.0; float d1 = length(p - c1), d2 = length(p - c2);
        float s1 = d1*k, s2 = d2*k;
        float w1 = fwidth(s1)*1.2, w2 = fwidth(s2)*1.2;
        float l1 = smoothstep(0.78 - w1, 0.78 + w1, abs(fract(s1) - 0.5)*2.0);
        float l2 = smoothstep(0.78 - w2, 0.78 + w2, abs(fract(s2) - 0.5)*2.0);
        float x = l1 + l2 - 2.0*l1*l2; float both = l1*l2;
        float beat = 0.5 + 0.5*cos((d1 - d2)*k*6.2831);
        vec3 hue = mix(uAc, uAc2, 0.5 + 0.5*sin(d1*2.5 - t*0.06));
        hue = mix(hue, uX1, smoothstep(0.6, 1.0, sin(d2*2.0 + t*0.05))*0.5);
        float cm = mix(0.32, 1.0, smoothstep(0.12, 0.7, length((uv - vec2(0.5, 0.5))*vec2(1.5, 1.0))));
        vec3 c = mix(uBg, uBg2, uv.y);
        float hm = exp(-sq((uv.x - 0.5)/0.28) - sq((uv.y - 0.8)/0.09));
        cm *= 1.0 - 0.5*hm;
        c += hue*(x*0.07 + both*0.55)*cm + mix(uX2, hue, 0.5)*beat*0.06*cm;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.6;
        gl_FragColor = vec4(c, 1.0); }`,
    kaleido: `
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float t = uT;
        vec2 p = (gl_FragCoord.xy - 0.5*uRes)/uRes.y;
        float r = length(p), a = atan(p.y, p.x) + t*0.015;
        float seg = 6.2831/10.0; a = mod(a, seg); a = abs(a - seg*0.5);
        vec2 q = vec2(cos(a), sin(a))*r*0.95 + vec2(0.05*sin(t*0.04), 0.04*cos(t*0.031));
        vec2 k = vec2(0.82 + 0.06*sin(t*0.021), 0.55 + 0.06*cos(t*0.017));
        float tr = 1e3, tr2 = 1e3; float acc = 0.0;
        for (int i = 0; i < 5; i++){
          q = abs(q)/clamp(dot(q, q), 0.08, 10.0) - k;
          tr = min(tr, abs(q.y)); tr2 = min(tr2, length(q - vec2(0.3, 0.2))); acc += exp(-abs(q.x)*6.0); }
        float lines = exp(-tr*22.0), dots = exp(-tr2*9.0);
        vec3 c = mix(uBg, uBg2, smoothstep(0.0, 0.8, r));
        vec3 col = mix(uAc, uAc2, smoothstep(0.1, 0.9, fract(acc*0.18 + r*0.4 - t*0.01)));
        c += col*lines*0.32 + uX1*dots*0.16 + uX2*acc*0.02;
        float ring = smoothstep(0.22, 0.75, r);
        c = mix(uBg*0.9, c, 0.15 + 0.85*ring);
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.5;
        gl_FragColor = vec4(c, 1.0); }`,
    truchetflow: `
      float trDist(vec2 f, float fl){ f.x *= fl; return abs(min(length(f - 0.5), length(f + 0.5)) - 0.5); }
      void main(){
        vec2 uv = gl_FragCoord.xy/uRes; float asp = uRes.x/uRes.y; vec2 p = uv*vec2(asp, 1.0); float t = uT;
        vec2 g = p*11.0 + vec2(t*0.04, t*0.025);
        vec2 id = floor(g), f = fract(g) - 0.5; float h = hash(id);
        float ph = t*0.025 + h*9.0; float st = mod(floor(ph), 2.0); float tr = smoothstep(0.9, 1.0, fract(ph));
        float f0 = ((h < 0.5) != (st > 0.5)) ? -1.0 : 1.0;
        float wdt = 0.07;
        float d0 = trDist(f, f0), d1 = trDist(f, -f0);
        float tube = mix(sqrt(clamp(1.0 - sq(d0/wdt), 0.0, 1.0)), sqrt(clamp(1.0 - sq(d1/wdt), 0.0, 1.0)), tr);
        float glow = mix(exp(-d0*14.0), exp(-d1*14.0), tr);
        float pulse = pow(0.5 + 0.5*sin(dot(p, vec2(1.0, 0.6))*2.2 - t*0.3), 5.0);
        float region = noise(p*0.9 + vec2(t*0.015, -t*0.01));
        vec3 lc = mix(uAc, uAc2, smoothstep(0.3, 0.7, region));
        float cm = mix(0.3, 1.0, smoothstep(0.12, 0.7, length((uv - vec2(0.5, 0.5))*vec2(1.5, 1.0))));
        vec3 c = mix(uBg, uBg2, uv.y*0.8);
        float hm = exp(-sq((uv.x - 0.5)/0.28) - sq((uv.y - 0.8)/0.09)); cm *= 1.0 - 0.5*hm;
        c += uX2*tube*0.3;
        c += lc*(tube*0.12 + glow*0.06)*cm + mix(lc, uX1, 0.35)*pulse*(tube*0.55 + glow*0.25)*cm;
        vec2 v = uv - 0.5; c *= 1.0 - dot(v, v)*0.6;
        gl_FragColor = vec4(c, 1.0); }`,
    // ---- SET D (end)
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
