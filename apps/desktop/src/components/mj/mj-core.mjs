/*!
 * MJ Voice Core: a particle "voice entity" for the MJ dashboard.
 *
 *   const mj = MJCore.mount(document.getElementById('mj'), { controls: false });
 *   mj.setState('listening');            // 'auto' | 'idle' | 'listening' | 'thinking' | 'speaking'
 *   mj.attachInput(micStream);           // MediaStream or AudioNode: user voice
 *   mj.attachOutput(ttsGainNode);        // AudioNode, MediaStream or <audio>: MJ's voice
 *
 * See README.md for the full API.
 *
 * Changed for the MJ dashboard (this copy no longer matches the mj-voice-core package):
 *   - `dormant` (a mount option, and mj.setDormant(bool)): MJ is unavailable, so the idle phase scatters
 *     into particles. Awake, the idle phase now stands formed instead of scattered.
 *   - The glow layer (face core light, chest arcs, sparkles and most of the bloom) is off while
 *     awake and idle, and fades in for listening, thinking and speaking. `idleGlow` sets how much of it
 *     stays at idle (default 0). `idleScatter` now sets how scattered the dormant look is.
 *   - The random chest veins are gone. The chest carries `arcCount` nested arcs per side instead: they leave
 *     the neck, sweep out over the chest and run down to the bottom, mirrored left and right, with an electric
 *     streak (`arcLength` of an arc long) running along each. The flat 80-dot orb is gone too: one sphere of
 *     `orbDots` dots turns in 3D at the bottom centre (`orbHeight`) and stays put unless `orbFloat` is raised.
 *     Both have their own sections in the settings panel. `veinColor` colours the arcs, `orbColor` the orb.
 *   - The side "wings" are now hills: glowing particle mountain ranges (`hillLayers` layers of jagged ridges, a
 *     cyan ridge line on each, particles thinning out below it) that lift with the voice. They carry no lightning,
 *     so the wing lightning and its `bolts`, `boltGlow` and `boltColor` settings are gone. `wingH` keeps its name
 *     but is the hills' height (0 hides them), and `wingColor` colours them.
 *   - The head/neck/shoulders silhouette is no longer filled with particles: it is one traced outline (`rimColor`),
 *     the same shape (`headW`/`headH`/`shoulderW`/... still define it) but as a line, like the hills' ridge line.
 *     The face keeps its own small particle cluster, under the face core light.
 *   - On the user's reference picture: the outline is now the brightest of several layers rather than the only
 *     one. The head also carries faint stacked contour bands (like slicing it into shallow horizontal layers);
 *     the neck and shoulders carry a few nested echoes of the same line, offset inward and fading with each step;
 *     the face core light has a soft rippled texture running through it. The chest arcs default to many more,
 *     mostly in `bodyColor` with only the innermost few in the warm `veinColor`, and each now carries one small
 *     bead of light along its length.
 */
(function (root) {
  'use strict';

  // ------------------------------------------------------------------ config
  const FACTORY = {
    // shape
    headW: 108, headH: 135, headY: 300, neckW: 46, neckLen: 47, shoulderW: 346, shoulderCurve: 170,
    lineGap: 6, fuzz: 1,
    // glow
    coreSize: 1, coreBright: 1, corePulse: 1, coreWhite: 1, bloom: 1,
    // hills (wingH is their height; it kept its name so that saved settings still apply)
    wingH: 1, hillLayers: 3, hillDensity: 1, hillGlow: 1,
    // chest arcs
    arcCount: 11, arcSpread: 1, arcCurve: 0.6, arcLength: 0.35, arcJitter: 0.35, arcGlow: 1, arcSpeed: 1,
    // orb
    orbSize: 44, orbHeight: 722, orbSpin: 1, orbFloat: 0, orbGlow: 1, orbDots: 220,
    // color
    bodyColor: '#3aa8ff', rimColor: '#d9f2ff', coreColor: '#ff9a2e', veinColor: '#ffb347', orbColor: '#d9f2ff',
    sparkColor: '#ffc266', wingColor: '#bfe6ff', bgColor: '#030814',
    // behavior + voice
    idleScatter: 1, idleGlow: 0, assembleSpeed: 1, sensitivity: 1.4
  };

  const SCHEMA = [
    { sec: 'SHAPE' },
    { k: 'headW', label: 'Head width', min: 70, max: 150, step: 1, shape: 1 },
    { k: 'headH', label: 'Head height', min: 90, max: 185, step: 1, shape: 1 },
    { k: 'headY', label: 'Head position', min: 220, max: 360, step: 1, shape: 1 },
    { k: 'neckW', label: 'Neck width', min: 24, max: 80, step: 1, shape: 1 },
    { k: 'neckLen', label: 'Neck length', min: 0, max: 120, step: 1, shape: 1 },
    { k: 'shoulderW', label: 'Shoulder width', min: 180, max: 480, step: 1, shape: 1 },
    { k: 'shoulderCurve', label: 'Shoulder slope', min: 70, max: 280, step: 1, shape: 1 },
    { k: 'lineGap', label: 'Line spacing', min: 4, max: 10, step: 0.5, shape: 1 },
    { k: 'fuzz', label: 'Particle aura', min: 0, max: 2, step: 0.1, shape: 1 },
    { presets: 1 },
    { sec: 'GLOW' },
    { k: 'coreSize', label: 'Face glow size', min: 0.3, max: 2, step: 0.05 },
    { k: 'coreBright', label: 'Face glow brightness', min: 0, max: 2, step: 0.05 },
    { k: 'corePulse', label: 'Face glow pulse', min: 0, max: 3, step: 0.1 },
    { k: 'coreWhite', label: 'Hot white center', min: 0, max: 1.5, step: 0.05 },
    { k: 'bloom', label: 'Overall bloom', min: 0, max: 2, step: 0.05 },
    { sec: 'HILLS' },
    { k: 'wingH', label: 'Height (0 hides them)', min: 0, max: 1.5, step: 0.05, shape: 1, hills: 1 },
    { k: 'hillLayers', label: 'Layers', min: 1, max: 3, step: 1, shape: 1, hills: 1 },
    { k: 'hillDensity', label: 'Particle density', min: 0.4, max: 1.6, step: 0.1, shape: 1, hills: 1 },
    { k: 'hillGlow', label: 'Ridge glow', min: 0, max: 2, step: 0.1 },
    { sec: 'CHEST ARCS' },
    { k: 'arcCount', label: 'Arcs per side', min: 1, max: 16, step: 1 },
    { k: 'arcSpread', label: 'Spread', min: 0.5, max: 1.2, step: 0.05 },
    { k: 'arcCurve', label: 'Curve', min: 0, max: 1, step: 0.05 },
    { k: 'arcLength', label: 'Electric length', min: 0.05, max: 1, step: 0.05 },
    { k: 'arcJitter', label: 'Electric jitter', min: 0, max: 1, step: 0.05 },
    { k: 'arcGlow', label: 'Arc glow (0 hides them)', min: 0, max: 2, step: 0.1 },
    { k: 'arcSpeed', label: 'Pulse speed', min: 0, max: 3, step: 0.1 },
    { sec: 'ORB' },
    { k: 'orbSize', label: 'Orb size (0 hides it)', min: 0, max: 70, step: 1 },
    { k: 'orbHeight', label: 'Orb height', min: 560, max: 780, step: 2 },
    { k: 'orbSpin', label: 'Spin speed', min: 0, max: 3, step: 0.1 },
    { k: 'orbFloat', label: 'Float (0 = stays put)', min: 0, max: 2, step: 0.1 },
    { k: 'orbGlow', label: 'Orb glow', min: 0, max: 2, step: 0.1 },
    { k: 'orbDots', label: 'Dot count', min: 60, max: 500, step: 10 },
    { sec: 'COLOR' },
    { k: 'bodyColor', label: 'Body glow', color: 1 },
    { k: 'rimColor', label: 'Outline', color: 1 },
    { k: 'coreColor', label: 'Face core', color: 1 },
    { k: 'veinColor', label: 'Chest arcs', color: 1 },
    { k: 'orbColor', label: 'Orb', color: 1 },
    { k: 'wingColor', label: 'Hills', color: 1 },
    { k: 'sparkColor', label: 'Sparkles', color: 1 },
    { k: 'bgColor', label: 'Background', color: 1 },
    { themes: 1 },
    { sec: 'BEHAVIOR' },
    { k: 'idleGlow', label: 'Glow when idle', min: 0, max: 1, step: 0.05 },
    { k: 'idleScatter', label: 'Scatter when offline', min: 0, max: 1, step: 0.05 },
    { k: 'assembleSpeed', label: 'Assemble speed', min: 0.3, max: 2.5, step: 0.1 },
    { sec: 'VOICE' },
    { k: 'sensitivity', label: 'Mic sensitivity', min: 0.5, max: 3, step: 0.1 }
  ];
  const SHAPE_KEYS = SCHEMA.filter((s) => s.shape).map((s) => s.k);
  // The shape chips (Slim, Broad, ...) reset these and set a body; the hills are not part of the body, so they stay as set.
  const PRESET_KEYS = SCHEMA.filter((s) => s.shape && !s.hills).map((s) => s.k);
  const COLOR_KEYS = SCHEMA.filter((s) => s.color).map((s) => s.k);

  const SHAPE_PRESETS = {
    Default: {},
    Slim: { headW: 92, headH: 140, neckW: 34, neckLen: 60, shoulderW: 250, shoulderCurve: 210 },
    Broad: { headW: 120, headH: 130, neckW: 60, neckLen: 30, shoulderW: 440, shoulderCurve: 140 },
    Tall: { headH: 165, headY: 270, neckLen: 70, shoulderW: 320, shoulderCurve: 200 }
  };
  const THEMES = {
    Ice: {},
    Ember: { bodyColor: '#ff6a3a', rimColor: '#ffe0c8', coreColor: '#ffd84a', veinColor: '#ffe9a0', orbColor: '#ffe0c8', wingColor: '#ffb08a', sparkColor: '#fff2a8', bgColor: '#120505' },
    Jade: { bodyColor: '#2fd6b0', rimColor: '#d6fff4', coreColor: '#b6ff6a', veinColor: '#e3ff9e', orbColor: '#d6fff4', wingColor: '#a6f5e2', sparkColor: '#f4ff9e', bgColor: '#021210' },
    Violet: { bodyColor: '#9a6bff', rimColor: '#eadfff', coreColor: '#ff5ea8', veinColor: '#ffa6d6', orbColor: '#eadfff', wingColor: '#cdb8ff', sparkColor: '#ffc2e6', bgColor: '#08041a' }
  };
  const PHASES = ['idle', 'listening', 'thinking', 'speaking'];
  const LABELS = { idle: 'STANDBY', listening: 'LISTENING', thinking: 'THINKING', speaking: 'SPEAKING' };
  // Chest arcs: points per arc (ARC_SEGS + 1), and how much of an arc's brightness is kept toward its tip
  // (each row is a stretch of the arc, from and to as fractions of its length, and the brightness factor).
  const ARC_SEGS = 60;
  const ARC_FADE = [[0, 0.55, 1], [0.55, 0.82, 0.65], [0.82, 1, 0.35]];
  // How fast the orb turns in each phase (1 = the "Spin speed" setting as it stands).
  const ORB_SPIN = { idle: 0.35, listening: 0.9, thinking: 2.2, speaking: 1.3 };

  function cleanCfg(data) {
    const next = {};
    if (!data || typeof data !== 'object') return next;
    for (const k in FACTORY) {
      if (!(k in data)) continue;
      if (typeof FACTORY[k] === 'number' && typeof data[k] === 'number' && isFinite(data[k])) next[k] = data[k];
      else if (typeof FACTORY[k] === 'string' && /^#[0-9a-fA-F]{6}$/.test(data[k])) next[k] = data[k].toLowerCase();
    }
    return next;
  }
  const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
  // Frame-rate independent easing toward a target (same feel at 30, 60 or 144 fps)
  const ease = (cur, target, rate, dt) => cur + (target - cur) * (1 - Math.exp(-rate * dt));
  const rgbaCache = new Map();
  function rgba(hex, a) {
    let n = rgbaCache.get(hex);
    if (n === undefined) { n = parseInt(hex.slice(1, 7), 16); rgbaCache.set(hex, n); }
    return 'rgba(' + (n >> 16 & 255) + ',' + (n >> 8 & 255) + ',' + (n & 255) + ',' + clamp01(a).toFixed(3) + ')';
  }

  // ------------------------------------------------------------------ engine
  class Engine {
    constructor(opts, cfg) {
      this.opts = opts;
      this.cfg = cfg;
      this.mode = 'auto'; this.phase = 'idle'; this.intensity = 'LOW';
      this.lvl = 0; this.inLvl = 0; this.outLvl = 0; this.E = 0.1; this.th = 0;
      // Start in the look the first frame will settle on, so mounting never plays a fade from the wrong one.
      this.dormant = !!opts.dormant;
      this.A = this.dormant ? 1 - cfg.idleScatter : 1;
      this.glow = this.dormant ? 1 : cfg.idleGlow;
      this.spec = new Float32Array(40);
      this.inMan = { v: 0, at: -1e9 }; this.outMan = { v: 0, at: -1e9 };
      this.auto = { p: 'idle', until: 0, start: 0, last: 0, lastOut: -1e9 };
      this.q = opts.quality === 'low' ? 2 : opts.quality === 'medium' ? 1 : 0;
      this.autoQ = !opts.quality || opts.quality === 'auto';
      this.cost = 4; this.qTimer = 0;
      this.po = 0; this.poT = 0;
      // Chest arcs (built lazily from their own settings) and the orb. `ap`, `orbYaw`, `orbSpin` and `orbLvl` are
      // accumulated or eased frame by frame, never taken from the clock, so a change of speed or phase cannot jump.
      this.arcs = []; this.arcKey = ''; this.ap = 0;
      this.orbPts = null; this.orbN = 0; this.orbYaw = 0; this.orbSpin = ORB_SPIN.idle; this.orbLvl = 0.55;
      this.listeners = {};
      this.needsBuild = true; this.visible = true; this.running = false;
    }

    on(ev, fn) { (this.listeners[ev] = this.listeners[ev] || new Set()).add(fn); return () => this.listeners[ev].delete(fn); }
    emit(ev, data) { const s = this.listeners[ev]; if (s) s.forEach((fn) => { try { fn(data); } catch (e) { console.error(e); } }); }

    // ---- audio
    ensureAC() {
      if (!this.ac) { const AC = window.AudioContext || window.webkitAudioContext; this.ac = new AC(); }
      if (this.ac.state === 'suspended') this.ac.resume().catch(() => {});
      return this.ac;
    }
    tap(node) {
      const an = node.context.createAnalyser();
      an.fftSize = 1024; an.smoothingTimeConstant = 0.6;
      node.connect(an);
      return { an, node, td: new Float32Array(an.fftSize), fd: new Uint8Array(an.frequencyBinCount) };
    }
    toNode(src, isOutput) {
      if (typeof MediaStream !== 'undefined' && src instanceof MediaStream) return this.ensureAC().createMediaStreamSource(src);
      if (isOutput && typeof HTMLMediaElement !== 'undefined' && src instanceof HTMLMediaElement) {
        const ac = this.ensureAC();
        if (!src.__mjcNode) { src.__mjcNode = ac.createMediaElementSource(src); src.__mjcNode.connect(ac.destination); }
        return src.__mjcNode;
      }
      if (src && src.context && typeof src.connect === 'function') return src;
      throw new TypeError('MJCore: expected a MediaStream, AudioNode' + (isOutput ? ' or <audio>/<video> element' : ''));
    }
    attachInput(src) { this.detachInput(); this.inTap = this.tap(this.toNode(src, false)); return () => this.detachInput(); }
    detachInput() { if (this.inTap) { try { this.inTap.node.disconnect(this.inTap.an); } catch (e) {} this.inTap = null; } }
    attachOutput(src) { this.detachOutput(); this.outTap = this.tap(this.toNode(src, true)); return () => this.detachOutput(); }
    detachOutput() { if (this.outTap) { try { this.outTap.node.disconnect(this.outTap.an); } catch (e) {} this.outTap = null; } }
    async useMicrophone() {
      if (this.micStream) return;
      const s = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      this.micStream = s; this.attachInput(s);
    }
    stopMicrophone() {
      if (this.micStream) { this.micStream.getTracks().forEach((tr) => tr.stop()); this.micStream = null; }
      this.detachInput();
    }
    readTap(tap) {
      tap.an.getFloatTimeDomainData(tap.td);
      let s = 0; const td = tap.td;
      for (let i = 0; i < td.length; i++) s += td[i] * td[i];
      tap.an.getByteFrequencyData(tap.fd);
      return Math.sqrt(s / td.length);
    }

    // ---- geometry
    build() {
      const C = this.cfg;
      let seed = 7;
      const R = () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
      const W = 1280, H = 800, CX = 640;
      const HY = C.headY, RY = C.headH, RX = C.headW, NW = C.neckW, SW = Math.max(C.shoulderW, NW + 20), SC = C.shoulderCurve;
      const shY = HY + RY * 0.85 + C.neckLen;
      const halfW = (y) => {
        let h = 0; const t = (y - HY) / RY;
        if (t > -1 && t < 0.95) { let k = Math.sqrt(1 - t * t) * RX; if (t > 0.25) k *= 1 - 0.22 * ((t - 0.25) / 0.7); h = k; }
        let b = 0;
        if (y > HY + RY * 0.55) {
          if (y < shY) b = NW;
          else { const s = Math.min(1, (y - shY) / SC); const e = s * s * (3 - 2 * s); b = NW + (SW - NW) * e + Math.max(0, y - (shY + SC)) * 0.15; }
        }
        return Math.max(h, b);
      };
      const faceR = 92 * (RX / 108);
      // Where the head ends and the neck/shoulders begin, for splitting the outline's inner texture (see frame()):
      // stacked contour bands above this line, nested echoes below it. Matches the fig-loop's own `reg` boundary.
      const headBottomY = HY + RY * 0.85;
      this.G = { W, H, CX, HY, RY, RX, shY, headBottomY };
      const scat = (dl) => {
        let sx, sy;
        if (R() < 0.6) { const a = R() * 6.283, rr = Math.sqrt(-2 * Math.log(R() + 1e-6)) * 0.5; sx = CX + Math.cos(a) * rr * 460; sy = HY + 140 + Math.sin(a) * rr * 260; }
        else { sx = R() * W; sy = R() * H; }
        return { sx, sy, ph: R() * 6.283, fq: 0.5 + R(), dl: clamp01(dl), cv: (R() - 0.5) * 140 };
      };

      // The face keeps its full particle cluster (the face-core light sits on it); the rest of the silhouette is
      // traced as a line below (this.bodyLine), but keeps a light haze of its own particles too, so the inside of
      // the outline is not hollow - much sparser than the old fill (`FILL_CHANCE`), and soft rather than solid.
      const FILL_CHANCE = 0.16;
      const fig = []; const gap = C.lineGap;
      for (let y = HY - RY + 2; y <= H + 12; y += gap) {
        const hw = halfW(y); if (hw < 4) continue;
        const reg = y < HY + RY * 0.85 ? 0 : 1; const step = (reg ? 5 : 4) * Math.max(0.8, gap / 6);
        for (let x = -hw; x <= hw; x += step) {
          if (R() < 0.12) continue;
          const u = x / hw;
          const bx = CX + x + (R() - 0.5) * 1.2;
          const by = y + (reg ? 16 : 5) * u * u + (R() - 0.5) * 1.2;
          const dx = bx - CX, dy = by - (HY + 10); const r = Math.hypot(dx, dy * 0.9);
          const isFace = reg === 0 && r < faceR && R() < 0.9;
          const particle = Object.assign({ bx, by, dx, dy, r, reg, b: isFace ? 3 : 2, w: Math.max(0, 1 - r / 420), wx: by * 0.04, wy: bx * 0.05, rp: r * 0.07 }, scat(r / 520 + R() * 0.25));
          if (isFace || R() < FILL_CHANCE) fig.push(particle);
        }
      }
      this.fig = fig;

      // Body outline: one continuous line along the same silhouette (halfW) that used to be filled with particles -
      // up the left side, over the top of the head, down the right side. Sampled every 4 units; drawn in frame().
      const bodyLine = [];
      for (let y = HY - RY + 2; y <= H + 12; y += 4) bodyLine.push({ y, hw: halfW(y) });
      this.bodyLine = bodyLine;

      const fuzz = [];
      const nh = Math.round(1100 * C.fuzz), ns = Math.round(520 * C.fuzz);
      for (let i = 0; i < nh; i++) { const a = -Math.PI - 0.35 + R() * (Math.PI + 0.7); fuzz.push(Object.assign(scat(0.3 + R() * 0.5), { k: 0, ca: Math.cos(a), sa: Math.sin(a), r0: 1.02 + Math.pow(R(), 2.2) * 0.4, sp: 0.03 + R() * 0.08, pp: R() })); }
      for (let i = 0; i < ns; i++) { const y = shY + R() * (H - shY); fuzz.push(Object.assign(scat(0.4 + R() * 0.5), { k: 1, y, hw: halfW(y) * (1 + Math.pow(R(), 2) * 0.08), side: R() < 0.5 ? -1 : 1, sp: 0.03 + R() * 0.07, pp: R() })); }
      this.fuzz = fuzz;

      // Hills: glowing particle mountain ranges behind the shoulders, out to the edges of the scene. Each range is
      // `hillLayers` layers, the tallest at the back. A layer is a jagged ridge (peaks over a slope that climbs away
      // from the body) with particles below it that thin out with depth, and faint fold lines running down from the
      // peaks. `fl` is how much a particle follows the voice: the ridge lifts with it and the depths hardly move.
      const hill = []; const hillLines = [];
      const nl = Math.max(1, Math.min(3, Math.round(C.hillLayers))), dens = Math.max(0.3, Math.min(2, C.hillDensity));
      if (C.wingH > 0.01) {
        const HS = C.wingH, NR = 133; // ridge samples, every 4 units from 130 to 658 away from the centre line
        const bin = (dx) => Math.max(0, Math.min(39, Math.floor((dx - 130) / 530 * 40))); // which spectrum bin lifts it
        for (const s of [-1, 1]) {
          for (let lay = 0; lay < nl; lay++) {
            const peaks = [];
            for (let i = 0; i < 5 + lay; i++) peaks.push({ c: 170 + R() * 470, h: (46 + R() * 48) * (1 - lay * 0.18) * HS, w: 55 + R() * 55 });
            const p1 = R() * 6.28, p2 = R() * 6.28, p3 = R() * 6.28, off = lay * 46;
            const ln = { s, lay, d: new Float32Array(NR), y: new Float32Array(NR), bi: new Uint8Array(NR), ok: new Uint8Array(NR) };
            for (let i = 0; i < NR; i++) {
              const dx = 130 + i * 4, t = clamp01((dx - 140) / 300), sm = t * t * (3 - 2 * t);
              let pk = 0;
              for (const q of peaks) { const u = 1 - Math.abs(dx - q.c) / q.w; if (u > 0) pk = Math.max(pk, q.h * Math.pow(u, 1.5)); }
              ln.d[i] = dx; ln.bi[i] = bin(dx);
              ln.y[i] = 470 - 150 * sm * HS + off + (dx > 520 ? 0.15 * (dx - 520) : 0) - pk
                + Math.sin(dx * 0.53 + p1) * 3.5 + Math.sin(dx * 1.31 + p2) * 2 + Math.sin(dx * 2.9 + p3) * 1.2;
            }
            for (let i = 0; i < NR; i++) {
              const dx = ln.d[i], y = ln.y[i];
              if (dx < halfW(y) + 10) continue; // behind the body
              ln.ok[i] = 1;
              hill.push(Object.assign({ s, lay, d: dx, by: y, fl: 1, bi: ln.bi[i], b: lay === nl - 1 && R() < 0.12 ? 4 : 0, tw: R() * 6.28 }, scat(0.45 + dx / 1400 + R() * 0.15)));
              const dmax = 200 + 40 * lay;
              for (let dd = 6; dd < dmax; dd += 5 + R() * 3) {
                if (R() > dens * 0.85 * Math.exp(-dd / (65 + 15 * lay))) continue;
                const yy = y + dd + (R() - 0.5) * 3, xx = dx + (R() - 0.5) * 4;
                if (yy > H + 12) break;
                if (xx < halfW(yy) + 10) continue;
                hill.push(Object.assign({ s, lay, d: xx, by: yy, fl: Math.exp(-dd / 70), bi: ln.bi[i], b: dd < 14 ? 0 : dd < 45 ? 1 : dd < 100 ? 2 : 3, tw: 0 }, scat(0.45 + dx / 1400 + R() * 0.15)));
              }
            }
            for (const pk of peaks) {
              const ai = Math.round((pk.c - 130) / 4); if (ai < 0 || ai >= NR) continue;
              const y1 = ln.y[ai];
              for (const sd of [-1, 1]) {
                const ex = pk.c + sd * pk.w * (0.9 + R() * 0.4), ey = y1 + pk.h * 0.9 + 40 + R() * 30;
                for (let q = 1; q <= 36; q++) {
                  const u = q / 36, lx = pk.c + (ex - pk.c) * u + (R() - 0.5) * 5 * u, ly = y1 + (ey - y1) * u + (R() - 0.5) * 3 * u;
                  if (lx < halfW(ly) + 10 || lx > 660) continue;
                  const ri = Math.max(0, Math.min(NR - 1, Math.round((lx - 130) / 4)));
                  hill.push(Object.assign({ s, lay, d: lx, by: ly, fl: Math.exp(-Math.max(0, ly - ln.y[ri]) / 70), bi: bin(lx), b: 5, tw: 0 }, scat(0.45 + lx / 1400 + R() * 0.15)));
                }
              }
            }
            hillLines.push(ln);
          }
        }
      }
      this.hill = hill; this.hillLines = hillLines; this.hillNl = nl;

      // The chest arcs and the orb are not built here: they follow their own settings and are built when first drawn
      // (buildArcs, buildOrb). Clearing the key only makes the arcs pick up the body's new shape.
      this.arcKey = '';
      this.needsBuild = false;
    }

    // ---- chest arcs: nested arches that leave the neck, sweep out over the chest and run down to the bottom.
    // Kept for the right-hand side only (x is an offset from the centre line, y is a scene y); the left-hand side is
    // drawn as its mirror image. The body's shape decides where they start and how wide they get.
    buildArcs(key) {
      const C = this.cfg, G = this.G;
      const n = Math.max(1, Math.min(16, Math.round(C.arcCount)));
      const cu = clamp01(C.arcCurve), spread = Math.max(0.3, Math.min(1.3, C.arcSpread));
      const SW = Math.max(C.shoulderW, C.neckW + 20);
      const top = G.shY - 22, bottom = G.H - 50;
      const goldCount = Math.max(1, Math.min(n, Math.round(n * 0.2)));
      const arcs = [];
      for (let i = 0; i < n; i++) {
        const u = n === 1 ? 0 : i / (n - 1); // 0 = the outermost arc, 1 = the innermost
        const x0 = 3 + 6 * u, y0 = top + 45 * u;
        const xe = 0.844 * SW * spread * (1 - 0.52 * u), ye = Math.max(y0 + 40, bottom - 95 * u * u);
        const dx = xe - x0, dy = ye - y0;
        // A cubic whose two inner control points move from the straight line (curve 0) toward an S: a steep start,
        // a sweep outward, then a vertical run down at the end.
        const c1x = x0 + dx / 3 - 0.225 * xe * cu, c1y = y0 + dy / 3 + 0.111 * dy * cu;
        const c2x = x0 + 2 * dx / 3 + 0.555 * xe * cu, c2y = y0 + 2 * dy / 3 - 0.278 * dy * cu;
        const px = new Float32Array(ARC_SEGS + 1), py = new Float32Array(ARC_SEGS + 1);
        const tx = new Float32Array(ARC_SEGS + 1), ty = new Float32Array(ARC_SEGS + 1), env = new Float32Array(ARC_SEGS + 1);
        for (let k = 0; k <= ARC_SEGS; k++) {
          const s = k / ARC_SEGS, m = 1 - s;
          const b0 = m * m * m, b1 = 3 * m * m * s, b2 = 3 * m * s * s, b3 = s * s * s;
          px[k] = b0 * x0 + b1 * c1x + b2 * c2x + b3 * xe; py[k] = b0 * y0 + b1 * c1y + b2 * c2y + b3 * ye;
          env[k] = Math.sin(Math.PI * s); // the jitter is pinned at both ends of an arc
        }
        for (let k = 0; k <= ARC_SEGS; k++) {
          const lo = Math.max(0, k - 1), hi = Math.min(ARC_SEGS, k + 1);
          const vx = px[hi] - px[lo], vy = py[hi] - py[lo], l = Math.hypot(vx, vy) || 1;
          tx[k] = vx / l; ty[k] = vy / l;
        }
        // Most arcs are the body's own colour; on the user's reference picture, only the few nearest the centre
        // (the innermost, closest to the neck) carry the warm accent colour instead, and every arc carries one
        // small bead of light somewhere along its length.
        const col = i >= n - goldCount ? 'vein' : 'body';
        const beadK = Math.round((0.22 + 0.56 * ((i * 0.618034) % 1)) * ARC_SEGS);
        arcs.push({ u, col, beadK, seed: i * 1.7 + 0.3, px, py, tx, ty, env, xy: [new Float32Array(2 * (ARC_SEGS + 1)), new Float32Array(2 * (ARC_SEGS + 1))] });
      }
      this.arcs = arcs; this.arcKey = key;
    }

    // Draws the arcs and, on each, an electric streak: `arcLength` of the arc long, brightest at its head, running
    // toward the head while MJ listens or thinks and out toward the tip while it speaks, and sliding off the end
    // before it comes round again. `vA` is how far the arcs have grown (0..1), `vG` how visible they are.
    drawArcs(ctx, t, dt, E, phase, vA, vG) {
      const C = this.cfg, CX = this.G.CX, N = ARC_SEGS;
      const key = C.arcCount + '|' + C.arcSpread + '|' + C.arcCurve;
      if (key !== this.arcKey) this.buildArcs(key);
      const grown = Math.floor(N * vA + 1e-6); if (grown < 3) return; // (the epsilon: (1 - 0.55) / 0.45 is a hair under 1)
      const len = Math.max(0.05, Math.min(1, C.arcLength)), amp = Math.max(0, C.arcJitter) * (0.6 + E * 1.2);
      const dir = phase === 'speaking' ? 1 : -1, cyc = 1 + len;
      // The streak positions below repeat every `cyc`, so keeping `ap` under it changes nothing but stops it growing.
      this.ap = (this.ap + dt * (0.1 + 0.55 * E) * Math.max(0, C.arcSpeed) * (phase === 'thinking' ? 1.6 : 1)) % cyc;
      // Bucketed by colour as well as by brightness class now, so the innermost (gold) arcs can be stroked in
      // `veinColor` and the rest in `bodyColor` without changing any of the streak math below.
      const mk3 = () => [new Path2D(), new Path2D(), new Path2D()];
      const mk4 = () => [new Path2D(), new Path2D(), new Path2D(), new Path2D()];
      const base = { body: mk3(), vein: mk3() };
      const sg = { body: mk4(), vein: mk4() }, sw = mk4();
      const h1 = { body: new Path2D(), vein: new Path2D() }, h2 = { body: new Path2D(), vein: new Path2D() }, h3 = new Path2D();
      const beads = { body: new Path2D(), vein: new Path2D() };
      for (let s = 0; s < 2; s++) {
        const side = s ? 1 : -1;
        for (const a of this.arcs) {
          const xy = a.xy[s];
          for (let k = 0; k <= N; k++) {
            const j = (Math.sin(k * 1.1 + t * 9 + a.seed * 7 + (s ? 0 : 1.7)) * 3.4 + Math.sin(k * 0.45 - t * 6 + a.seed) * 2.4) * amp * a.env[k];
            xy[2 * k] = CX + side * (a.px[k] - a.ty[k] * j); xy[2 * k + 1] = a.py[k] + a.tx[k] * j;
          }
          // the arc itself, dimmer toward its tip
          for (let f = 0; f < 3; f++) {
            const i0 = Math.floor(ARC_FADE[f][0] * N), i1 = Math.min(Math.floor(ARC_FADE[f][1] * N), grown);
            if (i1 <= i0) continue;
            const p = base[a.col][f];
            p.moveTo(xy[2 * i0], xy[2 * i0 + 1]);
            for (let k = i0 + 1; k <= i1; k++) p.lineTo(xy[2 * k], xy[2 * k + 1]);
          }
          // the streak: its travel `tr` runs from 0 to 1 + len, so it slides off the tip completely before it returns
          const tr = (((this.ap + (a.u * 0.37 + (s ? 0 : 0.5)) * cyc) % cyc) + cyc) % cyc;
          const lo = Math.max(0, dir > 0 ? tr - len : 1 - tr), hi = Math.min(vA, dir > 0 ? tr : 1 - tr + len);
          const ia = Math.round(lo * N), ib = Math.min(grown, Math.round(hi * N));
          if (ib - ia >= 1) {
            const q = Math.min(4, ib - ia);
            for (let c = 0; c < q; c++) {
              const i0 = ia + Math.round((ib - ia) * c / q), i1 = ia + Math.round((ib - ia) * (c + 1) / q);
              if (i1 <= i0) continue;
              const cls = Math.min(3, Math.ceil((dir > 0 ? (c + 1) / q : (q - c) / q) * 4) - 1); // brighter toward the head
              sg[a.col][cls].moveTo(xy[2 * i0], xy[2 * i0 + 1]); sw[cls].moveTo(xy[2 * i0], xy[2 * i0 + 1]);
              for (let k = i0 + 1; k <= i1; k++) { sg[a.col][cls].lineTo(xy[2 * k], xy[2 * k + 1]); sw[cls].lineTo(xy[2 * k], xy[2 * k + 1]); }
            }
            const hd = dir > 0 ? tr : 1 - tr; // the head, unless it is off the arc
            if (hd >= 0 && hd <= vA) {
              const ih = Math.min(grown, Math.round(hd * N)), hx = xy[2 * ih], hy = xy[2 * ih + 1];
              h1[a.col].moveTo(hx + 9, hy); h1[a.col].arc(hx, hy, 9, 0, 6.2832);
              h2[a.col].moveTo(hx + 4.5, hy); h2[a.col].arc(hx, hy, 4.5, 0, 6.2832);
              h3.moveTo(hx + 1.8, hy); h3.arc(hx, hy, 1.8, 0, 6.2832);
            }
          }
          // a small bead of light sitting on the arc itself, once the figure has grown that far - on the user's
          // reference picture, small glowing nodes along some of the strands.
          if (a.beadK <= grown) {
            const bx = xy[2 * a.beadK], by = xy[2 * a.beadK + 1], br = a.col === 'vein' ? 3.4 : 2.2;
            beads[a.col].moveTo(bx + br, by); beads[a.col].arc(bx, by, br, 0, 6.2832);
          }
        }
      }
      ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      ctx.strokeStyle = C.bodyColor;
      for (let f = 0; f < 3; f++) {
        const fade = ARC_FADE[f][2];
        ctx.globalAlpha = Math.min(1, (0.1 + E * 0.15) * vG * fade); ctx.lineWidth = 6; ctx.stroke(base.body[f]);
        ctx.globalAlpha = Math.min(1, (0.3 + E * 0.3) * vG * fade); ctx.lineWidth = 1.3; ctx.stroke(base.body[f]);
      }
      ctx.strokeStyle = C.veinColor;
      for (let f = 0; f < 3; f++) {
        const fade = ARC_FADE[f][2];
        ctx.globalAlpha = Math.min(1, (0.1 + E * 0.15) * vG * fade); ctx.lineWidth = 6; ctx.stroke(base.vein[f]);
        ctx.globalAlpha = Math.min(1, (0.3 + E * 0.3) * vG * fade); ctx.lineWidth = 1.3; ctx.stroke(base.vein[f]);
      }
      for (let c = 0; c < 4; c++) {
        const f = (c + 1) / 4;
        ctx.strokeStyle = C.bodyColor; ctx.globalAlpha = Math.min(1, 0.75 * vG * f); ctx.lineWidth = 3.2; ctx.stroke(sg.body[c]);
        ctx.strokeStyle = C.veinColor; ctx.globalAlpha = Math.min(1, 0.75 * vG * f); ctx.lineWidth = 3.2; ctx.stroke(sg.vein[c]);
        ctx.strokeStyle = '#ffffff'; ctx.globalAlpha = Math.min(1, 0.85 * vG * f); ctx.lineWidth = 1.3; ctx.stroke(sw[c]);
      }
      ctx.fillStyle = C.bodyColor;
      ctx.globalAlpha = Math.min(1, 0.22 * vG); ctx.fill(h1.body);
      ctx.globalAlpha = Math.min(1, 0.45 * vG); ctx.fill(h2.body);
      ctx.fillStyle = C.veinColor;
      ctx.globalAlpha = Math.min(1, 0.22 * vG); ctx.fill(h1.vein);
      ctx.globalAlpha = Math.min(1, 0.45 * vG); ctx.fill(h2.vein);
      ctx.fillStyle = '#ffffff'; ctx.globalAlpha = Math.min(1, 0.95 * vG); ctx.fill(h3);
      // the beads: a slow twinkle so they read as small lights, not static dots
      ctx.fillStyle = C.bodyColor; ctx.globalAlpha = Math.min(1, vG * (0.55 + 0.3 * Math.sin(t * 2))); ctx.fill(beads.body);
      ctx.fillStyle = C.veinColor; ctx.globalAlpha = Math.min(1, vG * (0.7 + 0.3 * Math.sin(t * 2.3))); ctx.fill(beads.vein);
    }

    // ---- orb: one sphere of dots (a Fibonacci lattice, so they sit evenly), turning in 3D. It stays where
    // `orbHeight` puts it, at the centre line, and only floats about when `orbFloat` is raised.
    buildOrb(n) {
      const pts = new Float32Array(3 * n), ga = Math.PI * (3 - Math.sqrt(5));
      for (let i = 0; i < n; i++) {
        const y = 1 - (i + 0.5) / n * 2, r = Math.sqrt(Math.max(0, 1 - y * y)), a = i * ga;
        pts[3 * i] = Math.cos(a) * r; pts[3 * i + 1] = y; pts[3 * i + 2] = Math.sin(a) * r;
      }
      this.orbPts = pts; this.orbN = n;
    }

    drawOrb(ctx, t, dt, E, A, phase, st, sz) {
      const C = this.cfg, CX = this.G.CX;
      const size = Math.max(0, Math.min(80, C.orbSize)), oA = clamp01((A - 0.3) / 0.7); // it appears as the figure forms
      if (size < 1 || oA < 0.01) return;
      const n = Math.max(24, Math.min(800, Math.round(C.orbDots)));
      if (n !== this.orbN) this.buildOrb(n);
      this.orbSpin = ease(this.orbSpin, ORB_SPIN[phase] || ORB_SPIN.idle, 3, dt);
      this.orbLvl = ease(this.orbLvl, phase === 'idle' ? 0.55 : 1, 4, dt);
      this.orbYaw = (this.orbYaw + dt * 0.5 * Math.max(0, C.orbSpin) * this.orbSpin) % 6.2832;
      const fl = Math.max(0, Math.min(2, C.orbFloat));
      const dz = Math.max(-1, Math.min(1, Math.sin(t * 0.5 + 2.1) * fl)), g = 1 / (1 - dz * 0.32); // nearer is bigger
      const cx = CX + Math.sin(t * 0.6) * 30 * fl, cy = C.orbHeight + Math.sin(t * 0.9 + 1.3) * 10 * fl;
      const R = size * (1 + E * 0.3) * g * (0.6 + 0.4 * oA), lvl = this.orbLvl * oA, pitch = 0.5 + 0.22 * Math.sin(t * 0.37);
      const cosY = Math.cos(this.orbYaw), sinY = Math.sin(this.orbYaw), cosP = Math.cos(pitch), sinP = Math.sin(pitch);
      const hg = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 2.4);
      hg.addColorStop(0, rgba(C.orbColor, 0.32 * C.orbGlow * lvl)); hg.addColorStop(1, rgba(C.orbColor, 0));
      ctx.globalAlpha = 1; ctx.fillStyle = hg; ctx.beginPath(); ctx.arc(cx, cy, R * 2.4, 0, 6.2832); ctx.fill();
      // dots are grouped by depth (four brightness steps), so the nearer ones read brighter and larger
      const bins = [new Path2D(), new Path2D(), new Path2D(), new Path2D()], pts = this.orbPts;
      const dot = 2.2 * Math.sqrt(220 / n) * sz * Math.sqrt(g);
      for (let i = 0; i < n; i += st) {
        const x = pts[3 * i], y = pts[3 * i + 1], z = pts[3 * i + 2];
        const x1 = x * cosY + z * sinY, z1 = -x * sinY + z * cosY;
        const y2 = y * cosP - z1 * sinP, z2 = y * sinP + z1 * cosP;
        const p = 1 / (1 - z2 * 0.28), zn = z2 * 0.5 + 0.5, s = dot * (0.8 + 0.9 * zn) * p;
        bins[Math.max(0, Math.min(3, Math.floor(zn * 4)))].rect(cx + x1 * R * p - s / 2, cy + y2 * R * p - s / 2, s, s);
      }
      ctx.fillStyle = C.orbColor;
      for (let b = 0; b < 4; b++) { ctx.globalAlpha = Math.min(1, (0.22 + 0.2 * b + 0.15 * E) * lvl); ctx.fill(bins[b]); }
    }

    // ---- sizing
    resize() {
      const c = this.canvas; if (!c) return;
      const r = c.parentNode.getBoundingClientRect();
      const cw = Math.max(1, r.width), ch = Math.max(1, r.height);
      const cap = [2, 1.5, 1][this.q];
      const dpr = Math.min(window.devicePixelRatio || 1, cap);
      this.cw = cw; this.ch = ch; this.dpr = dpr;
      const w = Math.round(cw * dpr), h = Math.round(ch * dpr);
      if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
      if (!this.bc) { this.bc = document.createElement('canvas'); this.bc2 = document.createElement('canvas'); }
      this.bc.width = Math.max(1, Math.round(w / 4)); this.bc.height = Math.max(1, Math.round(h / 4));
      this.bc2.width = Math.max(1, Math.round(w / 16)); this.bc2.height = Math.max(1, Math.round(h / 16));
    }

    start(canvas) {
      this.canvas = canvas; this.ctx = canvas.getContext('2d', { alpha: false });
      this.resize();
      this.t0 = performance.now(); this.running = true;
      const loop = (now) => {
        if (!this.running) return;
        this.raf = requestAnimationFrame(loop);
        if (this.visible) this.frame(now);
        else this.lt = undefined;
      };
      this.raf = requestAnimationFrame(loop);
    }
    stop() { this.running = false; cancelAnimationFrame(this.raf); }

    // ---- state machine for mode 'auto'
    autoPhase(t, inV, outV, hasIn, hasOut) {
      const a = this.auto; const thr = 0.1;
      if (hasOut && outV > 0.04) { a.p = 'speaking'; a.lastOut = t; return a.p; }
      if (a.p === 'speaking' && hasOut) { if (t - a.lastOut < 0.8) return a.p; a.p = 'idle'; }
      if (hasIn && inV > thr) { if (a.p !== 'listening') { a.p = 'listening'; a.start = t; } a.last = t; }
      if (a.p === 'listening' && t - a.last > 1.1) { if (a.last - a.start > 0.3) { a.p = 'thinking'; a.until = t + (hasOut ? 10 : 2.4); } else a.p = 'idle'; }
      else if (a.p === 'thinking' && t > a.until) { a.p = hasOut ? 'idle' : 'speaking'; a.until = t + 3.2; }
      else if (a.p === 'speaking' && !hasOut && t > a.until) a.p = 'idle';
      return a.p;
    }

    frame(now) {
      const c0 = performance.now();
      if (this.needsBuild) this.build();
      const { CX, HY, RY, RX } = this.G;
      const C = this.cfg;
      const t = (now - this.t0) / 1000;
      const dt = Math.min(0.05, Math.max(0, t - (this.lt ?? t))); this.lt = t;
      const ctx = this.ctx, c = this.canvas, dpr = this.dpr;
      const sens = C.sensitivity;

      // ---- audio levels
      let inRaw = 0, outRaw = 0;
      const hasIn = !!this.inTap || t * 1000 - this.inMan.at < 400;
      const hasOut = !!this.outTap || t * 1000 - this.outMan.at < 400;
      if (this.inTap) inRaw = Math.min(1, this.readTap(this.inTap) * sens * 5);
      else if (hasIn) inRaw = this.inMan.v;
      if (this.outTap) outRaw = Math.min(1, this.readTap(this.outTap) * 5);
      else if (hasOut) outRaw = this.outMan.v;
      this.inLvl = ease(this.inLvl, inRaw, inRaw > this.inLvl ? 30 : 7, dt);
      this.outLvl = ease(this.outLvl, outRaw, outRaw > this.outLvl ? 30 : 7, dt);

      const phase = this.mode === 'auto' ? this.autoPhase(t, this.inLvl, this.outLvl, hasIn, hasOut) : this.mode;

      const synthSpeak = 0.3 + 0.45 * Math.abs(Math.sin(t * 7.3) * Math.sin(t * 2.9 + 1)) + 0.12 * Math.sin(t * 1.7);
      const synthListen = 0.25 + 0.5 * Math.abs(Math.sin(t * 5.1) * Math.sin(t * 1.9 + 2));
      let target;
      if (phase === 'speaking') target = hasOut ? this.outLvl : synthSpeak;
      else if (phase === 'listening') target = hasIn ? this.inLvl : synthListen;
      else if (phase === 'thinking') target = 0;
      else target = this.inLvl * 0.5;
      this.lvl = ease(this.lvl, target, target > this.lvl ? 18 : 6, dt);
      const lvl = this.lvl;

      const eT = phase === 'thinking' ? 0.45 : phase === 'listening' ? 0.2 + lvl : phase === 'speaking' ? 0.2 + lvl * 0.9 : 0.08 + lvl * 0.5;
      this.E = ease(this.E, eT, 5, dt);
      const E = this.E;
      this.th = ease(this.th, phase === 'thinking' ? 1 : 0, 3, dt);
      const th = this.th;
      // Glow layer: fully on for every active phase, and off while awake and idle. Dormant keeps it as it was.
      this.glow = ease(this.glow, phase === 'idle' && !this.dormant ? C.idleGlow : 1, 3, dt);
      const glow = this.glow;
      this.talk = ease(this.talk || 0, phase === 'listening' || phase === 'speaking' ? lvl : 0, 8, dt);
      const talk = this.talk;

      const fdSrc = phase === 'speaking' ? (this.outTap ? this.outTap.fd : null) : (phase !== 'thinking' && this.inTap ? this.inTap.fd : null);
      const specGain = phase === 'speaking' ? 1.2 : sens * 0.9;
      for (let i = 0; i < 40; i++) {
        let v;
        if (fdSrc) v = Math.min(1, ((fdSrc[i * 2 + 2] + fdSrc[i * 2 + 3] + fdSrc[i * 2 + 4]) / 765) * specGain);
        else v = (phase === 'thinking' ? 0.12 : lvl) * (0.55 + 0.45 * Math.sin(i * 0.55 + t * 5.5 + Math.sin(t * 1.1 + i))) * (1 - i / 60);
        this.spec[i] = ease(this.spec[i], v, 14, dt);
      }
      const spec = this.spec;

      const intensity = E < 0.28 ? 'LOW' : E < 0.6 ? 'MEDIUM' : 'HIGH';
      if (phase !== this.phase) { this.phase = phase; this.emit('phase', phase); }
      if (intensity !== this.intensity) { this.intensity = intensity; this.emit('intensity', intensity); }

      // ---- assembly (0 = scattered, 1 = formed)
      // Formed for every phase, except that a dormant (unavailable) MJ scatters when idle.
      const aT = phase === 'idle' && this.dormant ? 1 - C.idleScatter : 1;
      const aRate = (aT > this.A ? 0.85 : 0.4) * C.assembleSpeed;
      this.A += Math.max(-aRate * dt, Math.min(aRate * dt, aT - this.A));
      const A = this.A;
      let mx = 0, my = 0;
      const t03 = t * 0.3, t023 = t * 0.23, t09 = t * 0.9, lv14 = lvl * 14;
      const M = (p, x, y) => {
        let k = (A - p.dl * 0.4) / 0.6;
        if (k >= 1) { mx = x; my = y; return; }
        k = k < 0 ? 0 : k; k = k * k * (3 - 2 * k);
        const sx = p.sx + Math.sin(t03 * p.fq + p.ph) * 34 + Math.sin(t09 * p.fq + p.ph * 2) * lv14;
        const sy = p.sy + Math.cos(t023 * p.fq + p.ph * 1.3) * 24;
        const bend = Math.sin(k * Math.PI) * p.cv;
        mx = sx + (x - sx) * k + bend; my = sy + (y - sy) * k + bend * 0.4;
      };

      // ---- view: fit the 1280x800 scene into the free area (panel slides in on the right)
      this.po = ease(this.po, this.poT, 10, dt);
      const vw = Math.max(1, this.cw - this.po), vh = this.ch;
      const k = Math.min(vw / 1280, vh / 800);
      const ox = (vw - 1280 * k) / 2, oy = vh - 800 * k; // bottom-anchored: the bust always sits on the bottom edge
      const X0 = -ox / k, Y0 = -oy / k, VW = this.cw / k, VH = this.ch / k;
      const st = this.q === 2 ? 2 : 1; const sz = st === 2 ? 1.25 : 1;

      ctx.setTransform(dpr * k, 0, 0, dpr * k, dpr * ox, dpr * oy);
      ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
      ctx.fillStyle = C.bgColor; ctx.fillRect(X0, Y0, VW, VH);
      const bg = ctx.createRadialGradient(CX, HY + 120, 30, CX, HY + 120, 760);
      bg.addColorStop(0, rgba(C.bodyColor, 0.14)); bg.addColorStop(1, rgba(C.bodyColor, 0));
      ctx.fillStyle = bg; ctx.fillRect(X0, Y0, VW, VH);
      ctx.globalCompositeOperation = 'lighter';

      // ---- hills (behind the figure): particles by layer and class, then a glowing ridge line on each layer.
      // Classes: 0 ridge and near-ridge, 1 to 3 nearer to deeper fill, 4 ridge dots that blink, 5 fold lines.
      const hill = this.hill, nl = this.hillNl;
      const hp = []; for (let i = 0; i < 18; i++) hp.push(new Path2D());
      const t22 = t * 2.2;
      for (let i = 0; i < hill.length; i += st) {
        const p = hill[i];
        if (p.b === 4 && Math.sin(t22 + p.tw) < -0.2) continue;
        M(p, CX + p.s * p.d, p.by - spec[p.bi] * 22 * p.fl);
        const z = (p.b === 0 || p.b === 4 ? 2 : p.b === 5 ? 1.6 : 1.8) * sz;
        hp[p.lay * 6 + p.b].rect(mx, my, z, z);
      }
      const HA = [0.8, 0.52, 0.3, 0.17, 0.9, 0.42];
      for (let lay = 0; lay < nl; lay++) {
        const la = nl === 1 ? 1 : 0.6 + 0.4 * lay / (nl - 1);
        for (let b = 0; b < 6; b++) {
          ctx.fillStyle = b === 0 || b === 4 ? C.wingColor : C.bodyColor;
          ctx.globalAlpha = HA[b] * (b === 4 ? 1 : la);
          ctx.fill(hp[lay * 6 + b]);
        }
      }
      // the ridge lines only show once the figure has formed, so they never hang in the air while it is scattered
      const rimA = clamp01((A - 0.7) / 0.3) * C.hillGlow * (0.65 + 0.35 * glow);
      if (rimA > 0.01 && this.hillLines.length) {
        const rp = [new Path2D(), new Path2D(), new Path2D()];
        for (const ln of this.hillLines) {
          const pth = rp[ln.lay]; let go = false;
          for (let i = 0; i < ln.d.length; i++) {
            if (!ln.ok[i]) { go = false; continue; }
            const x = CX + ln.s * ln.d[i], y = ln.y[i] - spec[ln.bi[i]] * 22;
            if (go) pth.lineTo(x, y); else { pth.moveTo(x, y); go = true; }
          }
        }
        ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = C.wingColor;
        for (let lay = 0; lay < nl; lay++) {
          const la = nl === 1 ? 1 : 0.6 + 0.4 * lay / (nl - 1);
          ctx.globalAlpha = Math.min(1, 0.1 * rimA * la); ctx.lineWidth = 5; ctx.stroke(rp[lay]);
          ctx.globalAlpha = Math.min(1, 0.8 * rimA * la); ctx.lineWidth = 1.4; ctx.stroke(rp[lay]);
        }
      }

      // ---- body outline: one bright traced line along the silhouette (halfW, unchanged from before), plus two
      // kinds of fainter texture inside it, on the user's reference picture - stacked contour bands across the
      // head, and a few nested echoes of the same line down the neck and shoulders. All three wait for the same
      // "fully assembled" moment (the user's word: the line, not the particles, should wait for that).
      const bodyA = clamp01((A - 0.95) / 0.05) * (0.6 + 0.4 * glow);
      if (bodyA > 0.01 && this.bodyLine.length) {
        const bl = this.bodyLine, headCut = this.G.headBottomY;
        const bp = new Path2D();
        for (let i = bl.length - 1; i >= 0; i--) {
          const x = CX - bl[i].hw, y = bl[i].y;
          if (i === bl.length - 1) bp.moveTo(x, y); else bp.lineTo(x, y);
        }
        for (let i = 0; i < bl.length; i++) bp.lineTo(CX + bl[i].hw, bl[i].y); // continues over the head, down the right
        ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = C.rimColor;
        ctx.globalAlpha = Math.min(1, 0.12 * bodyA); ctx.lineWidth = 6; ctx.stroke(bp);
        ctx.globalAlpha = Math.min(1, 0.9 * bodyA); ctx.lineWidth = 1.6; ctx.stroke(bp);

        // head: stacked contour bands - every other sampled row, drawn as its own short arc rather than joined
        // into the outline, with a shallow bow so it reads as a slice of a rounded surface rather than a flat rule.
        const bands = new Path2D();
        for (let i = 0; i < bl.length; i += 2) {
          const p = bl[i]; if (p.y > headCut) break;
          const hw = p.hw; if (hw < 4) continue;
          bands.moveTo(CX - hw, p.y);
          bands.quadraticCurveTo(CX, p.y + Math.min(7, hw * 0.16), CX + hw, p.y);
        }
        ctx.globalAlpha = Math.min(1, 0.36 * bodyA); ctx.lineWidth = 1; ctx.stroke(bands);

        // neck and shoulders: a handful of nested echoes of the same line, offset inward and fainter with each
        // step; a narrower stretch (the neck) naturally shows fewer of them before they close up than a wide one.
        const RING_COUNT = 4, RING_STEP = 12;
        for (let ring = 1; ring <= RING_COUNT; ring++) {
          const off = ring * RING_STEP, rp = new Path2D();
          for (const s of [-1, 1]) {
            let go = false;
            for (const p of bl) {
              if (p.y <= headCut) continue;
              const hw = p.hw - off;
              if (hw < 3) { go = false; continue; }
              const x = CX + s * hw;
              if (go) rp.lineTo(x, p.y); else { rp.moveTo(x, p.y); go = true; }
            }
          }
          ctx.globalAlpha = Math.min(1, (0.34 / ring) * bodyA); ctx.lineWidth = 1; ctx.stroke(rp);
        }
      }

      // ---- face + haze: the small bright particle cluster the face-core light (below) sits on, and a light,
      // soft scatter of the same particles through the rest of the outline so it does not read as hollow.
      const facePts = new Path2D(), hazePts = new Path2D();
      const rot = th > 0.01; const rr = 150 * (RX / 108);
      const fig = this.fig;
      const t6 = t * 6, t13 = t * 1.3, t17 = t * 1.7, t16 = t * 1.6, wob = 0.8 * (1 + E * 2), rip = talk * 5, ps = 1.6 * sz, hs = 2.2 * sz;
      for (let i = 0; i < fig.length; i += st) {
        const p = fig[i];
        let x = p.bx, y = p.by;
        if (rot && p.reg === 0 && p.r < rr) {
          const a = th * 0.35 * Math.sin(t16 - p.r * 0.03) * (1 - p.r / rr);
          const ca = Math.cos(a), sa = Math.sin(a);
          x = CX + p.dx * ca - p.dy * sa; y = HY + 10 + p.dx * sa + p.dy * ca;
        }
        if (rip > 0.001) y += Math.sin(p.rp - t6) * rip * p.w;
        x += Math.sin(t13 + p.wx) * wob;
        y += Math.sin(t17 + p.wy) * 0.6;
        M(p, x, y);
        if (p.b === 3) facePts.rect(mx, my, ps, ps); else hazePts.rect(mx, my, hs, hs);
      }
      const fz = new Path2D(); const fuzz = this.fuzz; const fzs = 1.3 * sz, fzr = 1 + E * 2;
      for (let i = 0; i < fuzz.length; i += st) {
        const f = fuzz[i];
        const prog = (f.pp + t * f.sp * fzr) % 1; if (prog > 0.9 && A > 0.5) continue;
        if (f.k === 0) { const r = f.r0 + prog * 0.18; M(f, CX + f.ca * RX * r, HY + f.sa * RY * r - prog * 6); }
        else M(f, CX + f.side * f.hw * (1 + prog * 0.12), f.y - prog * 8);
        fz.rect(mx, my, fzs, fzs);
      }
      ctx.globalAlpha = 0.18 + E * 0.12; ctx.fillStyle = C.bodyColor; ctx.fill(hazePts);
      ctx.globalAlpha = 0.5; ctx.fill(fz);
      ctx.globalAlpha = Math.min(1, (0.45 + E * 0.5) * C.coreBright) * glow; ctx.fillStyle = C.coreColor; ctx.fill(facePts);

      // ---- chest arcs (they grow in once the figure has formed)
      const vA = clamp01((A - 0.55) / 0.45);
      const vG = vA * glow * C.arcGlow; // how visible, as opposed to vA, how far they have grown
      if (vG > 0.005) this.drawArcs(ctx, t, dt, E, phase, vA, vG);

      // ---- orb: one sphere of dots at the bottom centre, turning in 3D
      this.drawOrb(ctx, t, dt, E, A, phase, st, sz);

      // ---- thinking rings + inner spiral
      if (th > 0.02) {
        const rp = new Path2D(); const tilts = [-0.35, 0.2, 0.6];
        for (let j = 0; j < 3; j++) {
          const rx = RX * (1.35 + j * 0.18), ry = rx * 0.28, ct = Math.cos(tilts[j]), stt = Math.sin(tilts[j]);
          for (let i = 0; i < 70; i++) {
            const a = (i / 70) * 6.283 + t * (0.8 + j * 0.3) * (j % 2 ? -1 : 1);
            const px = Math.cos(a) * rx, py = Math.sin(a) * ry;
            rp.rect(CX + px * ct - py * stt, HY + 10 + px * stt + py * ct, 1.8, 1.8);
          }
        }
        ctx.globalAlpha = th * 0.7; ctx.fillStyle = C.bodyColor; ctx.fill(rp);
        const sp = new Path2D();
        for (let i = 0; i < 120; i++) { const a = i * 0.35 + t * 3, r = i * 0.6 * (RX / 108); sp.rect(CX + Math.cos(a) * r, HY + 8 + Math.sin(a) * r * 1.15, 1.8, 1.8); }
        ctx.globalAlpha = th * 0.8; ctx.fillStyle = C.sparkColor; ctx.fill(sp);
      }

      // ---- face core light
      const cp = C.corePulse, cb = C.coreBright;
      const R0 = Math.max(4, (58 + Math.sin(t * 1.4) * 6 * cp + E * 60 * Math.min(1.5, 0.4 + cp * 0.6) + th * 18 * Math.sin(t * 5) * cp) * (RX / 108) * (0.3 + 0.7 * A) * C.coreSize);
      const cA = (0.3 + 0.7 * A) * cb * glow;
      if (cA > 0.001) {
        ctx.globalAlpha = 1;
        ctx.save(); ctx.translate(CX, HY + 6); ctx.scale(1, 1.18 * (RY / RX) / (135 / 108));
        const g = ctx.createRadialGradient(0, 0, 0, 0, 0, R0);
        g.addColorStop(0, 'rgba(255,248,230,' + clamp01(Math.min(1, 0.55 + E * 0.4) * cA * C.coreWhite).toFixed(3) + ')');
        g.addColorStop(0.35, rgba(C.coreColor, (0.55 + E * 0.3) * cA));
        g.addColorStop(1, rgba(C.coreColor, 0));
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, R0, 0, 6.283); ctx.fill();

        // a soft rippled texture running through the glow, on the user's reference picture - rows of a gentle
        // wave rather than a flat wash. Clipped to the same circle, so it never pokes past the glow's own edge.
        ctx.beginPath(); ctx.arc(0, 0, R0 * 0.92, 0, 6.283); ctx.clip();
        const ripple = new Path2D(), rows = 6, rr = R0 * 0.95;
        for (let w = 0; w < rows; w++) {
          const wy = -rr + (2 * rr) * (w + 0.5) / rows;
          const half = Math.sqrt(Math.max(0, rr * rr - wy * wy)); if (half < 3) continue;
          for (let i = 0; i <= 20; i++) {
            const fx = -half + (2 * half) * i / 20;
            const fy = wy + Math.sin(fx * 0.15 + t * 1.5 + w) * (R0 * 0.035);
            if (i === 0) ripple.moveTo(fx, fy); else ripple.lineTo(fx, fy);
          }
        }
        ctx.strokeStyle = 'rgba(255,255,255,0.4)'; ctx.lineWidth = 1; ctx.globalAlpha = cA * 0.5;
        ctx.stroke(ripple);
        ctx.restore();
      }

      // ---- bloom (two cheap downscaled passes). Most of it goes with the glow layer; a little stays so the
      // formed, idle figure keeps a soft edge rather than turning into hard dots.
      const bl = C.bloom * (0.3 + 0.7 * glow);
      if (bl > 0.01) {
        const b1 = this.bc.getContext('2d'), b2 = this.bc2.getContext('2d');
        b1.globalCompositeOperation = 'copy'; b1.drawImage(c, 0, 0, this.bc.width, this.bc.height);
        b2.globalCompositeOperation = 'copy'; b2.drawImage(this.bc, 0, 0, this.bc2.width, this.bc2.height);
        ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.imageSmoothingEnabled = true;
        ctx.globalAlpha = Math.min(1, 0.55 * bl); ctx.drawImage(this.bc, 0, 0, c.width, c.height);
        ctx.globalAlpha = Math.min(1, 0.45 * bl); ctx.drawImage(this.bc2, 0, 0, c.width, c.height);
      }

      // ---- vignette
      ctx.setTransform(dpr * k, 0, 0, dpr * k, dpr * ox, dpr * oy);
      ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
      const vg = ctx.createRadialGradient(CX, 400, 300, CX, 400, 820);
      vg.addColorStop(0, 'rgba(0,0,0,0)'); vg.addColorStop(1, 'rgba(0,0,0,0.6)');
      ctx.fillStyle = vg; ctx.fillRect(X0, Y0, VW, VH);

      // ---- adaptive quality
      const cost = performance.now() - c0;
      this.cost = this.cost * 0.92 + cost * 0.08;
      if (this.autoQ) {
        this.qTimer += dt;
        if (this.cost > 11 && this.qTimer > 1.5 && this.q < 2) { this.q++; this.qTimer = 0; this.resize(); }
        else if (this.cost < 4 && this.qTimer > 6 && this.q > 0) { this.q--; this.qTimer = 0; this.resize(); }
      }
    }
  }

  // ------------------------------------------------------------------ UI
  const CSS = `
.mjc{position:relative;width:100%;height:100%;overflow:hidden;background:#030814;color:#cfe9ff;font-family:'IBM Plex Mono',ui-monospace,Menlo,Consolas,monospace;-webkit-font-smoothing:antialiased;isolation:isolate}
.mjc *{box-sizing:border-box}
.mjc-cv{position:absolute;inset:0;width:100%;height:100%;display:block}
.mjc-top{position:absolute;top:24px;left:28px;right:28px;display:flex;justify-content:space-between;align-items:flex-start;gap:16px;pointer-events:none;transition:right .35s cubic-bezier(.2,.8,.2,1)}
.mjc-mark{font-family:'Chakra Petch','Segoe UI',sans-serif;font-weight:600;font-size:28px;letter-spacing:.22em;color:#e6f5ff}
.mjc-sub{font-size:11px;letter-spacing:.18em;color:#7fa9cf;margin-top:4px}
.mjc-read{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:6px 20px;font-size:12px;letter-spacing:.16em;color:#9fd4ff}
.mjc-bottom{position:absolute;left:0;right:0;bottom:22px;display:flex;flex-direction:column;align-items:center;gap:10px;padding:0 12px;transition:right .35s cubic-bezier(.2,.8,.2,1)}
.mjc-bar{display:flex;flex-wrap:wrap;justify-content:center;align-items:center;gap:6px;padding:6px;border-radius:28px;background:rgba(6,16,36,.78);border:1px solid rgba(90,170,255,.28);backdrop-filter:blur(8px);max-width:100%}
.mjc button{height:44px;padding:0 16px;border-radius:999px;border:1px solid transparent;background:transparent;color:#a9c9e6;font:13px 'IBM Plex Mono',ui-monospace,monospace;letter-spacing:.06em;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:8px;transition:background .2s,border-color .2s,color .2s}
.mjc button:hover{color:#eaf6ff}
.mjc button:focus-visible{outline:2px solid #7cc4ff;outline-offset:2px}
.mjc button[aria-pressed=true]{border-color:rgba(140,205,255,.7);background:rgba(58,168,255,.22);color:#eaf6ff}
.mjc .mjc-mic{border-color:#3aa8ff;background:#1673c9;color:#fff;padding:0 18px}
.mjc .mjc-mic[aria-pressed=true]{border-color:#ff9a2e;background:rgba(255,154,46,.18);color:#ffd9a8}
.mjc .mjc-gear{width:44px;padding:0}
.mjc-sep{width:1px;height:24px;background:rgba(90,170,255,.28);margin:0 2px}
.mjc-hint{font-size:12px;color:#9bbad6;min-height:16px;text-align:center}
.mjc-panel{position:absolute;top:0;right:0;bottom:0;width:320px;max-width:100%;background:rgba(5,12,28,.95);border-left:1px solid rgba(90,170,255,.22);backdrop-filter:blur(10px);transform:translateX(100%);transition:transform .35s cubic-bezier(.2,.8,.2,1),visibility 0s linear .35s;visibility:hidden;display:flex;flex-direction:column;z-index:10}
.mjc-panel.open{transform:none;visibility:visible;transition:transform .35s cubic-bezier(.2,.8,.2,1)}
.mjc-ph{display:flex;align-items:center;justify-content:space-between;padding:16px 14px 12px 22px;border-bottom:1px solid rgba(90,170,255,.16)}
.mjc-ph h2{margin:0;font:600 15px 'Chakra Petch','Segoe UI',sans-serif;letter-spacing:.2em;color:#e6f5ff}
.mjc-pb{flex:1;overflow-y:auto;padding:4px 22px 24px;overscroll-behavior:contain}
.mjc-sec{margin-top:20px;font-size:11px;letter-spacing:.2em;color:#7fa9cf}
.mjc-row{display:flex;flex-direction:column;gap:6px;margin-top:14px}
.mjc-lab{display:flex;justify-content:space-between;font-size:12px;color:#cfe9ff}
.mjc-lab output{color:#8fc3ee}
.mjc input[type=range]{width:100%;accent-color:#3aa8ff;height:22px;margin:0}
.mjc-crow{display:flex;align-items:center;justify-content:space-between;margin-top:12px;font-size:12px}
.mjc-crow .mjc-hex{color:#8fc3ee;margin-right:10px;font-size:11px}
.mjc-crow .mjc-r{display:flex;align-items:center}
.mjc input[type=color]{width:44px;height:30px;border:1px solid rgba(140,205,255,.35);border-radius:8px;background:transparent;padding:2px;cursor:pointer}
.mjc-chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.mjc-chips button{height:36px;padding:0 12px;border:1px solid rgba(140,205,255,.3);font-size:12px}
.mjc-pf{padding:14px 22px;border-top:1px solid rgba(90,170,255,.16);display:flex;flex-direction:column;gap:8px}
.mjc-pfr{display:flex;gap:8px}
.mjc-pf button{flex:1;border:1px solid rgba(140,205,255,.35)}
.mjc-pfr.small button{height:36px;font-size:12px;color:#cfe9ff}
.mjc-pf .mjc-save{background:rgba(58,168,255,.14);color:#cfe9ff}
.mjc-pf .mjc-save.dirty{background:#1673c9;border-color:#3aa8ff;color:#fff}
.mjc-msg{font-size:11px;color:#8fc3ee;min-height:14px;text-align:center}
@media (prefers-reduced-motion: reduce){.mjc-panel,.mjc-top,.mjc-bottom{transition:none}}
`;
  function injectOnce(id, make) { if (document.getElementById(id)) return; const el = make(); el.id = id; document.head.appendChild(el); }
  const ICON_MIC = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0"/><path d="M12 18v3"/></svg>';
  const ICON_SLIDERS = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/></svg>';
  const ICON_X = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';

  function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
  const fmt = (v, step) => (step < 1 ? Number(v).toFixed(step < 0.1 ? 2 : 1) : String(Math.round(v)));

  function mount(container, options) {
    if (typeof container === 'string') container = document.querySelector(container);
    if (!container) throw new Error('MJCore.mount: container not found');
    const o = Object.assign({
      title: 'MJ', subtitle: 'VOICE CORE',
      header: true, controls: true, settings: true,
      mode: 'auto', quality: 'auto', fonts: true,
      storageKey: 'mj-voice-core:settings', config: null
    }, options || {});

    injectOnce('mjc-style', () => { const s = document.createElement('style'); s.textContent = CSS; return s; });
    if (o.fonts) injectOnce('mjc-fonts', () => { const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = 'https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@500;600&family=IBM+Plex+Mono:wght@400;500&display=swap'; return l; });

    // config: factory < options.config < saved
    const base = Object.assign({}, FACTORY, cleanCfg(o.config));
    let saved = {};
    if (o.storageKey) { try { const raw = localStorage.getItem(o.storageKey); if (raw) saved = cleanCfg(JSON.parse(raw)); } catch (e) { saved = {}; } }
    const cfg = Object.assign({}, base, saved);

    const rootEl = el('div', 'mjc');
    rootEl.style.background = cfg.bgColor;
    container.appendChild(rootEl);
    const canvas = el('canvas', 'mjc-cv'); canvas.setAttribute('aria-hidden', 'true');
    rootEl.appendChild(canvas);

    const eng = new Engine(o, cfg);
    eng.mode = PHASES.includes(o.mode) ? o.mode : 'auto';

    // header
    let readSt = null, readIn = null, top = null;
    if (o.header) {
      top = el('div', 'mjc-top');
      const left = el('div'); const mark = el('div', 'mjc-mark'); mark.textContent = o.title; const sub = el('div', 'mjc-sub'); sub.textContent = o.subtitle;
      left.append(mark, sub);
      const read = el('div', 'mjc-read'); readSt = el('span'); readIn = el('span'); read.append(readSt, readIn);
      top.append(left, read); rootEl.appendChild(top);
    }

    // controls
    let micBtn = null, hint = null, gear = null, bottom = null; const modeBtns = [];
    let micMsg = '';
    if (o.controls || o.settings) {
      bottom = el('div', 'mjc-bottom'); if (!o.controls) { bottom.style.alignItems = 'flex-end'; bottom.style.padding = '0 16px'; } const bar = el('div', 'mjc-bar');
      if (o.controls) {
        micBtn = el('button', 'mjc-mic', ICON_MIC + '<span>Enable mic</span>'); micBtn.type = 'button'; micBtn.setAttribute('aria-pressed', 'false');
        micBtn.onclick = async () => {
          if (eng.micStream) { eng.stopMicrophone(); micMsg = ''; }
          else { try { await eng.useMicrophone(); micMsg = ''; } catch (e) { micMsg = 'Microphone blocked. Allow mic access in the browser, or pick a state to preview.'; } }
          paint();
        };
        bar.append(micBtn, el('div', 'mjc-sep'));
        for (const [m, label] of [['auto', 'Auto'], ['idle', 'Idle'], ['listening', 'Listening'], ['thinking', 'Thinking'], ['speaking', 'Speaking']]) {
          const b = el('button'); b.type = 'button'; b.textContent = label; b.dataset.m = m;
          b.onclick = () => api.setState(m);
          modeBtns.push(b); bar.appendChild(b);
        }
      }
      if (o.settings) {
        if (o.controls) bar.appendChild(el('div', 'mjc-sep'));
        gear = el('button', 'mjc-gear', ICON_SLIDERS); gear.type = 'button'; gear.setAttribute('aria-label', 'Settings'); gear.setAttribute('aria-expanded', 'false');
        gear.onclick = () => setOpen(!panel.classList.contains('open'));
        bar.appendChild(gear);
      }
      bottom.appendChild(bar);
      if (o.controls) { hint = el('div', 'mjc-hint'); bottom.appendChild(hint); }
      rootEl.appendChild(bottom);
    }

    function paint() {
      if (readSt) { readSt.textContent = 'STATUS: ' + LABELS[eng.phase]; readIn.textContent = 'INTENSITY: ' + eng.intensity; }
      if (micBtn) { const on = !!eng.micStream; micBtn.setAttribute('aria-pressed', String(on)); micBtn.lastChild.textContent = on ? 'Mic on' : 'Enable mic'; }
      modeBtns.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.m === eng.mode)));
      if (hint) hint.textContent = micMsg || (eng.mode === 'auto' && !eng.inTap ? 'Auto mode follows your voice: speak, pause, and it thinks, then answers.' : '');
    }
    const offPhase = eng.on('phase', paint), offInt = eng.on('intensity', paint);

    // settings panel
    let panel = null; const inputs = {};
    let setDirty = () => {}; let say = () => {};
    function applyCfg(next, markDirty) {
      const prevShape = SHAPE_KEYS.some((k) => k in next && next[k] !== cfg[k]);
      Object.assign(cfg, next);
      for (const k in inputs) { const { inp, out, item } = inputs[k]; inp.value = cfg[k]; out.textContent = item.color ? cfg[k] : fmt(cfg[k], item.step); }
      rootEl.style.background = cfg.bgColor;
      if (prevShape) eng.needsBuild = true;
      if (markDirty) setDirty(true);
      eng.emit('config', Object.assign({}, cfg));
    }
    function layout() {
      const open = !!panel && panel.classList.contains('open');
      const wide = rootEl.clientWidth > 760;
      eng.poT = open && wide ? 320 : 0;
      const shift = open && wide ? '320px' : '0px';
      if (top) top.style.right = 'calc(28px + ' + shift + ')';
      if (bottom) bottom.style.right = shift;
    }
    function setOpen(open) {
      if (!panel) return;
      panel.classList.toggle('open', open);
      if (gear) { gear.setAttribute('aria-expanded', String(open)); gear.setAttribute('aria-pressed', String(open)); }
      layout();
      if (open) { const f = panel.querySelector('.mjc-pb input, .mjc-pb button'); if (f) f.focus({ preventScroll: true }); }
    }
    function saveNow() {
      if (!o.storageKey) return false;
      const json = JSON.stringify(currentCfg());
      try { localStorage.setItem(o.storageKey, json); return localStorage.getItem(o.storageKey) === json; } catch (e) { return false; }
    }
    function currentCfg() { const out = {}; for (const k in FACTORY) out[k] = cfg[k]; return out; }
    function download(name, text, type) {
      const url = URL.createObjectURL(new Blob([text], { type }));
      const a = document.createElement('a'); a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    }

    if (o.settings) {
      panel = el('aside', 'mjc-panel'); panel.setAttribute('aria-label', 'MJ settings');
      const ph = el('div', 'mjc-ph'); const h2 = el('h2'); h2.textContent = 'SETTINGS';
      const close = el('button', '', ICON_X); close.type = 'button'; close.setAttribute('aria-label', 'Close settings'); close.onclick = () => { setOpen(false); if (gear) gear.focus(); };
      ph.append(h2, close);
      const pb = el('div', 'mjc-pb');
      for (const item of SCHEMA) {
        if (item.sec) { const d = el('div', 'mjc-sec'); d.textContent = item.sec; pb.appendChild(d); continue; }
        if (item.presets || item.themes) {
          const src = item.presets ? SHAPE_PRESETS : THEMES; const keys = item.presets ? PRESET_KEYS : COLOR_KEYS;
          const wrap = el('div', 'mjc-chips');
          for (const name of Object.keys(src)) {
            const b = el('button'); b.type = 'button'; b.textContent = name;
            b.onclick = () => { const next = {}; keys.forEach((k) => (next[k] = FACTORY[k])); Object.assign(next, src[name]); applyCfg(next, true); };
            wrap.appendChild(b);
          }
          pb.appendChild(wrap); continue;
        }
        const id = 'mjc-' + Math.random().toString(36).slice(2, 8) + '-' + item.k;
        if (item.color) {
          const row = el('div', 'mjc-crow');
          const lab = el('label'); lab.htmlFor = id; lab.textContent = item.label;
          const r = el('div', 'mjc-r'); const hex = el('span', 'mjc-hex'); const inp = el('input'); inp.type = 'color'; inp.id = id;
          r.append(hex, inp); row.append(lab, r);
          inp.oninput = () => applyCfg({ [item.k]: inp.value }, true);
          inputs[item.k] = { inp, out: hex, item }; pb.appendChild(row);
        } else {
          const row = el('div', 'mjc-row'); const labw = el('div', 'mjc-lab');
          const lab = el('label'); lab.htmlFor = id; lab.textContent = item.label; const out = el('output');
          labw.append(lab, out);
          const inp = el('input'); inp.type = 'range'; inp.id = id; inp.min = item.min; inp.max = item.max; inp.step = item.step;
          row.append(labw, inp);
          inp.oninput = () => applyCfg({ [item.k]: parseFloat(inp.value) }, true);
          inputs[item.k] = { inp, out, item }; pb.appendChild(row);
        }
      }
      const pf = el('div', 'mjc-pf');
      const r1 = el('div', 'mjc-pfr'); const bReset = el('button', '', 'Reset'); const bSave = el('button', 'mjc-save', 'Saved');
      const r2 = el('div', 'mjc-pfr small'); const bExp = el('button', '', 'Export'); const bImp = el('button', '', 'Import'); const bCopy = el('button', '', 'Copy JSON');
      [bReset, bSave, bExp, bImp, bCopy].forEach((b) => (b.type = 'button'));
      const file = el('input'); file.type = 'file'; file.accept = '.json,application/json'; file.hidden = true;
      const msg = el('div', 'mjc-msg'); msg.setAttribute('role', 'status'); msg.setAttribute('aria-live', 'polite');
      r1.append(bReset, bSave); r2.append(bExp, bImp, bCopy); pf.append(r1, r2, file, msg);
      panel.append(ph, pb, pf); rootEl.appendChild(panel);
      panel.addEventListener('keydown', (e) => { if (e.key === 'Escape') { setOpen(false); if (gear) gear.focus(); } });

      let msgT;
      say = (m) => { msg.textContent = m; clearTimeout(msgT); msgT = setTimeout(() => (msg.textContent = ''), 4000); };
      setDirty = (d) => { bSave.textContent = d ? 'Save' : 'Saved'; bSave.classList.toggle('dirty', d); };
      bReset.onclick = () => { applyCfg(Object.assign({}, base), true); say('Reset to default. Click Save to keep it.'); };
      bSave.onclick = () => {
        if (saveNow()) { setDirty(false); say('Saved. Your look will be here next time.'); }
        else { download('mj-settings.json', JSON.stringify(currentCfg(), null, 2), 'application/json'); setDirty(false); say('Saving is blocked here, so a settings file was downloaded. Use Import to load it.'); }
      };
      bExp.onclick = () => { download('mj-settings.json', JSON.stringify(currentCfg(), null, 2), 'application/json'); say('Downloaded mj-settings.json.'); };
      bImp.onclick = () => file.click();
      file.onchange = async () => {
        const f = file.files && file.files[0]; if (!f) return;
        try { applyCfg(cleanCfg(JSON.parse(await f.text())), true); say('Imported ' + f.name + '. Click Save to keep it.'); }
        catch (e) { say('That file is not a saved settings file.'); }
        file.value = '';
      };
      bCopy.onclick = async () => {
        const txt = JSON.stringify(currentCfg(), null, 2);
        try { await navigator.clipboard.writeText(txt); say('Copied. Paste it into the config option.'); }
        catch (e) { download('mj-settings.json', txt, 'application/json'); say('Clipboard blocked, downloaded the file instead.'); }
      };
      applyCfg({}, false); setDirty(false);
    }

    // sizing + visibility
    const ro = new ResizeObserver(() => { eng.resize(); layout(); });
    ro.observe(rootEl);
    let io = null;
    if ('IntersectionObserver' in window) { io = new IntersectionObserver((es) => { eng.visible = es[0].isIntersecting; }); io.observe(rootEl); }

    eng.start(canvas);
    paint();

    // ------------------------------------------------------------ public API
    const api = {
      /** 'auto' | 'idle' | 'listening' | 'thinking' | 'speaking' */
      setState(p) {
        if (p !== 'auto' && !PHASES.includes(p)) throw new Error('MJCore: unknown state ' + p);
        eng.mode = p; eng.auto.p = 'idle'; paint();
      },
      getState() { return { mode: eng.mode, phase: eng.phase, intensity: eng.intensity }; },
      /** MJ is unavailable (offline): idle scatters into particles. Ignored while listening, thinking or speaking. */
      setDormant(v) { eng.dormant = !!v; },
      useMicrophone: () => eng.useMicrophone().then(paint),
      stopMicrophone: () => { eng.stopMicrophone(); paint(); },
      /** Feed the user's voice: MediaStream or AudioNode. Returns a detach function. */
      attachInput: (src) => { const off = eng.attachInput(src); paint(); return () => { off(); paint(); }; },
      /** Feed MJ's voice: AudioNode (e.g. TTS gain node), MediaStream or <audio>. Returns a detach function. */
      attachOutput: (src) => eng.attachOutput(src),
      /** Manual levels 0..1, for when you already compute loudness yourself. Call every frame or on each audio chunk. */
      setInputLevel(v) { eng.inMan = { v: clamp01(+v || 0), at: performance.now() - eng.t0 }; },
      setOutputLevel(v) { eng.outMan = { v: clamp01(+v || 0), at: performance.now() - eng.t0 }; },
      setConfig(partial, opts) { applyCfg(cleanCfg(partial), false); if (opts && opts.save) saveNow(); },
      getConfig: () => currentCfg(),
      resetConfig() { applyCfg(Object.assign({}, base), false); },
      openSettings: () => setOpen(true),
      closeSettings: () => setOpen(false),
      /** events: 'phase' (idle|listening|thinking|speaking), 'intensity' (LOW|MEDIUM|HIGH), 'config' */
      on: (ev, fn) => eng.on(ev, fn),
      destroy() {
        eng.stop(); ro.disconnect(); if (io) io.disconnect(); offPhase(); offInt();
        eng.stopMicrophone(); eng.detachOutput();
        if (eng.ac && eng.ac.close) eng.ac.close().catch(() => {});
        rootEl.remove();
      },
      get element() { return rootEl; }
    };
    return api;
  }

  const MJCore = { mount, FACTORY_CONFIG: Object.freeze(Object.assign({}, FACTORY)), version: '2.0.0' };
  root.MJCore = MJCore;
})(typeof window !== 'undefined' ? window : globalThis);

const MJCore = globalThis.MJCore;
export default MJCore;
export const mount = MJCore.mount;
