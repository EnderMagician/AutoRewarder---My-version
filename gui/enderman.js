/* Chibi Endermen that visit the pillar island. They own their sprites,
 * spawning and particles; the dragon (mascot.js) decides when to hunt one.
 */
(function (global) {
  'use strict';

  const GROUND = 152;
  const GW = 20;
  const GH = 32;
  const MAX = 5;
  // One arrival a minute on average, so an untouched island fills in about 5
  // minutes. The time is drawn once per arrival; frames only compare it.
  const ARRIVE_MS = [35000, 85000];
  const STAY_MS = [480000, 720000];
  const PORTAL = ['#e079fa', '#b45cff', '#cc22fa', '#7a3f96'];
  const COL = {
    0: '#0d0914', 1: '#181224', 2: '#2c2340',
    e: '#f3a6ff', E: '#cc22fa', w: '#ffffff', k: '#ff7fb8', s: '#a867c9',
    b: '#e6e3a6', B: '#a69c78', o: '#6d57ad',
  };

  // o: {eye: open|shut|cry, mouth, arms: down|hold|face, legs: 0|1|2, kneel}
  function sprite(R, o) {
    const G = Array.from({ length: GH }, () => Array(GW).fill(''));
    const f = (k, x, y, w, h) => {
      for (let j = y; j < y + (h || 1); j++) {
        for (let i = x; i < x + (w || 1); i++) if (G[j] && i >= 0 && i < GW) G[j][i] = k;
      }
    };
    const drop = o.kneel ? 6 : 0;
    const top = 5 + drop;
    const leg = 12 - drop;
    f('1', 7, top + 14, 2, leg - (o.legs === 1 ? 1 : 0));
    f('1', 11, top + 14, 2, leg - (o.legs === 2 ? 1 : 0));
    f('1', 7, top + 7, 6, 7);
    f('2', 7, top + 7, 1, 7);
    if (o.arms === 'down') {
      f('1', 5, top + 8, 2, 13);
      f('1', 13, top + 8, 2, 13);
      f('2', 5, top + 8, 1, 13);
    }
    // Head: the jaw drops open when it is angry or crying.
    const up = o.mouth ? 2 : 0;
    f('1', 5, top - up, 10, 7);
    f('2', 5, top - up, 10, 1);
    if (o.mouth) {
      f('0', 6, top + 5, 8, 2);
      f('k', 8, top + 5, 4, 1);
      f('1', 5, top + 7, 10, 1);
    }
    const ey = top - up + 3;
    for (const x of [6, 11]) {
      if (o.eye === 'open') {
        f('E', x, ey, 3, 2);
        f('e', x, ey);
        f('w', x + 1, ey);
      } else if (o.eye === 'shut') {
        f('s', x, ey + 1, 3);
      } else {
        // > < squeezed shut
        const l = x === 6;
        f('e', l ? x : x + 2, ey - 1);
        f('e', x + 1, ey);
        f('e', l ? x : x + 2, ey + 1);
      }
    }
    if (o.eye !== 'cry') {
      f('k', 5, ey + 2);
      f('k', 14, ey + 2);
    }
    if (o.arms === 'hold') {
      f('b', 7, top + 9, 6, 6);
      f('B', 7, top + 14, 6);
      f('B', 9, top + 11);
      f('B', 11, top + 10);
      f('1', 5, top + 8, 2, 6);
      f('1', 13, top + 8, 2, 6);
    } else if (o.arms === 'face') {
      f('1', 3, top + 4, 2, 6);
      f('1', 15, top + 4, 2, 6);
      f('1', 4, top + 3, 2, 2);
      f('1', 14, top + 3, 2, 2);
    }
    const cv = document.createElement('canvas');
    cv.width = GW;
    cv.height = GH;
    const g = cv.getContext('2d');
    G.forEach((row, y) => row.forEach((k, x) => {
      if (k) R(g, COL[k], x, y);
      else if ([[0, 1], [1, 0], [0, -1], [-1, 0]].some(([i, j]) => G[y + j] && G[y + j][x + i])) R(g, COL.o, x, y);
    }));
    return cv;
  }

  function create(kit) {
    const R = kit.R;
    const rng = kit.rng || Math.random;
    const rnd = (a, b) => a + rng() * (b - a);
    const cache = new Map();
    let list = [];
    let parts = [];
    let now = 0;
    let next = null;
    let layout = { items: [] };
    let layoutSig = '';
    let pointer = null;

    function frame(o) {
      const key = o.eye + o.mouth + o.arms + o.legs + o.kneel;
      if (!cache.has(key)) cache.set(key, sprite(R, o));
      return cache.get(key);
    }

    // A random free standing spot: off the pillars, apart from the other
    // standing spots (home, or to while hopping), preferring away from the
    // dragon (and the old spot when dodging).
    function freeSpot(dragonX, self) {
      const valid = [];
      for (let x = 24; x <= 296; x += 4) {
        if (layout.items.some((p) => Math.abs(p.x - x) < 14)) continue;
        if (list.some((e) => e !== self && e.st !== 'out' && Math.abs((e.st === 'hop' ? e.to : e.home) - x) < 21)) continue;
        if (self && Math.abs(x - self.home) < 26) continue;
        valid.push(x);
      }
      const away = valid.filter((x) => Math.abs(x - dragonX) >= 26);
      const far = away.filter((x) => Math.abs(x - dragonX) > 60);
      // Only fall back near the dragon on spawn so a centered dragon cannot starve the 5th spot.
      const c = far.length ? far : away.length ? away : (!self ? valid : []);
      return c.length ? c[Math.floor(rng() * c.length) % c.length] : null;
    }

    function poof(x, n) {
      for (let i = 0; i < n; i++) {
        parts.push({
          x: x + rnd(-7, 7), y: GROUND - rnd(0, 27), a: rnd(-0.9, 0.9), b: rnd(-0.7, 0.3),
          g: 0, l: 1, d: rnd(0.025, 0.06), k: PORTAL[i % 4], s: i % 3 ? 2 : 1,
        });
      }
    }

    function set(e, st) {
      e.st = st;
      e.t0 = now;
    }

    function spawn(dragonX) {
      if (list.length >= MAX) return null;
      const x = freeSpot(dragonX, null);
      if (x === null) return null;
      const e = { x: x, home: x, st: 'in', t0: now, until: now + rnd(STAY_MS[0], STAY_MS[1]), hold: rng() < 0.4, seed: rnd(0, 9000), marked: false, near: 0, dust: 0 };
      list.push(e);
      poof(x, 22);
      return e;
    }

    function clear() {
      list = [];
      parts = [];
      next = null;
    }

    function leave(e, n) {
      if (e.st === 'out') return;
      e.marked = false;
      poof(e.x, n);
      set(e, 'out');
    }

    function flee(e, dragonX) {
      const to = freeSpot(dragonX, e);
      if (to === null) return false;
      poof(e.x, 26);
      e.to = to;
      set(e, 'hop');
      return true;
    }

    // Relocate any Enderman whose standing spot now collides with a pillar.
    function reconcileLayout(dragonX) {
      for (const e of list) {
        if (e.st === 'out') continue;
        const spot = e.st === 'hop' ? e.to : e.home;
        if (layout.items.some((p) => Math.abs(p.x - spot) < 14)) {
          e.relocated = true;
          if (!flee(e, dragonX)) leave(e, 22);
        }
      }
    }

    function step(t, dt, env, dragonX) {
      now = t;
      layout = env.layout;
      pointer = env.pointer;
      if (!layout.items.length) {
        layoutSig = '';
        if (list.length || parts.length || next !== null) clear();
        return;
      }
      const sig = layout.items.map((p) => p.id + ':' + p.x).join('|');
      if (sig !== layoutSig) {
        layoutSig = sig;
        reconcileLayout(dragonX);
      }
      if (list.length >= MAX) next = null;
      else if (next === null) next = t + rnd(ARRIVE_MS[0], ARRIVE_MS[1]);
      else if (t > next) {
        next = null;
        spawn(dragonX);
      }
      for (const e of list) {
        const tt = t - e.t0;
        if (e.st === 'in' && tt > 220) set(e, 'idle');
        else if (e.st === 'hop' && tt > 200) {
          // Teleport to the spot picked by flee().
          e.x = e.home = e.to;
          poof(e.x, 22);
          set(e, e.marked && !e.relocated ? 'panic' : 'idle');
        } else if (e.st === 'idle') {
          const w = (t + e.seed) % 6000;
          e.walk = w < 900 ? 1 : w > 3000 && w < 3900 ? -1 : 0;
          e.x = Math.max(e.home - 4, Math.min(e.home + 4, e.x + (e.walk * dt) / 160));
          // Steps aside when the dragon settles on top of it.
          e.near = Math.abs(e.x - dragonX) < 20 ? e.near + dt : 0;
          if (t > e.until && !e.marked) leave(e, 22);
          else if (e.near > 1500 && !e.marked) {
            e.near = 0;
            flee(e, dragonX);
          }
        } else if (e.st === 'cry') {
          if (rng() < dt / 90) {
            const side = rng() < 0.5 ? -1 : 1;
            parts.push({ x: e.x + side * 4, y: GROUND - 15, a: side * rnd(0.5, 1.3), b: rnd(-1.3, -0.6), g: 0.13, l: 1, d: 0.05, k: '#8fd8ff', s: 2 });
          }
        }
        if (e.st === 'idle' && t > e.dust) {
          e.dust = t + rnd(200, 600);
          parts.push({ x: e.x + rnd(-10, 10), y: GROUND - rnd(2, 26), a: rnd(-0.15, 0.15), b: rnd(-0.35, 0.1), g: 0, l: 1, d: 0.045, k: PORTAL[(rng() * 4) | 0], s: 1 });
        }
      }
      list = list.filter((e) => !(e.st === 'out' && t - e.t0 > 220));
      const k = dt / 50;
      parts = parts.filter((q) => (q.l -= q.d * k) > 0);
      for (const q of parts) {
        q.x += q.a * k;
        q.y += q.b * k;
        q.b += q.g * k;
      }
    }

    function draw(g) {
      for (const e of list) {
        const tt = now - e.t0;
        const seen = Boolean(pointer && over(e, pointer.x, pointer.y));
        const o = { eye: 'open', mouth: 0, arms: e.hold ? 'hold' : 'down', legs: 0, kneel: 0 };
        let dx = 0;
        if ((now + e.seed) % 3800 < 160) o.eye = 'shut';
        if (e.st === 'idle' && e.walk) o.legs = 1 + (((now / 160) | 0) % 2);
        if (e.st === 'panic' || (e.st === 'idle' && seen)) {
          // Stared at: jaw drops and it trembles, like in the game.
          o.eye = 'open';
          o.mouth = 1;
          dx = ((now / 50) | 0) % 2 ? 1 : -1;
        }
        if (e.st === 'panic' || e.st === 'hop') o.arms = 'down';
        if (e.st === 'cry') {
          o.eye = 'cry';
          o.arms = 'face';
          o.mouth = ((now / 220) | 0) % 2;
          o.kneel = 1;
          dx = ((now / 110) | 0) % 2;
        }
        const p = e.st === 'in' ? tt / 220 : e.st === 'out' || e.st === 'hop' ? 1 - tt / 200 : 1;
        if (p <= 0) continue;
        const w = Math.max(1, Math.round(GW * Math.min(1, p)));
        g.imageSmoothingEnabled = false;
        g.drawImage(frame(o), Math.round(e.x + dx - w / 2), GROUND - GH + 1, w, GH);
        if (e.st === 'cry') {
          for (const s of [-1, 1]) {
            for (let i = 0; i < 3; i++) {
              const y = GROUND - 15 + ((now / 60 + i * 4) % 12);
              R(g, '#8fd8ff', e.x + dx + (s < 0 ? -4 : 2), y, 2, 2);
            }
          }
        }
      }
      for (const q of parts) {
        g.globalAlpha = Math.min(1, q.l * 1.5);
        R(g, q.k, q.x, q.y, q.s, q.s);
      }
      g.globalAlpha = 1;
    }

    function over(e, x, y) {
      return Math.abs(x - e.x) < 9 && y > GROUND - 29 && y < GROUND + 2;
    }

    return {
      step: step,
      draw: draw,
      spawn: spawn,
      leave: leave,
      at: (x, y) => list.find((e) => (e.st === 'idle' || e.st === 'in') && !e.marked && over(e, x, y)) || null,
      marked: () => list.find((e) => e.marked && e.st === 'idle') || null,
      panic: (e) => set(e, 'panic'),
      cry: (e) => set(e, 'cry'),
      flee: flee,
      clear: clear,
      list: () => list,
    };
  }

  global.OuterIslandsEndermen = { create: create };
})(window);
