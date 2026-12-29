/* Baby void dragon behaviour: idle acts, flights around the pillars,
 * the healing beam and click reactions. Pure canvas; no DOM, no timers.
 */
(function (global) {
  'use strict';

  const FRONT_Y = 121; // At or below this line the dragon can never cover a crystal.
  const DROWSY_MS = 60000;
  const GROUND = 152;
  const BREATH = ['#e79bff', '#cc22fa', '#b45cff', '#7a2fd0'];
  const CLOUD_MS = 3600; // The game's breath attack lasts about three seconds.
  const FLAP = [0, 1, 2, 1];
  const BEAM = ['#ffd9fb', '#b45cff', '#ffffff'];
  const BEAM_DONE = ['#c9ffe9', '#3fcf9f', '#ffffff'];
  const BEAM_FAIL = ['#ffd48a', '#c9712f', '#fff6c9'];

  // Duration in ms of every act and reaction. Infinity = ends by itself.
  const DUR = {
    look: 2200, follow: 2600, tail: 1500, shake: 900,
    yawn: 2000, sneeze: 3000, chase: 4600, stretch: 1500,
    wander: Infinity, nod: Infinity, sleep: Infinity,
    snack: 2800, airnod: 3400, roll: 800,
    hop: 1000, happy: 1300, spin: 900, dizzy: 1900, sulk: 4200, startle: 2400,
  };
  const SMALL = ['look', 'follow', 'tail', 'shake'];
  const BIG = ['yawn', 'sneeze', 'chase', 'stretch'];
  const RUN_AIR = ['snack', 'airnod', 'roll', 'shake'];
  const RUN_PERCH_SMALL = ['look', 'tail', 'follow', 'snack'];
  const RUN_PERCH_BIG = ['yawn', 'sneeze'];

  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  function create(kit) {
    const R = kit.R;
    const rng = kit.rng || Math.random;
    const rnd = (a, b) => a + rng() * (b - a);

    let env = null;
    // Own monotonic clock: sum of clamped frame steps so hidden/minimized time never counts.
    let now = 0;
    let last = null;
    let px = 160;
    let py = 122;
    let back = false;
    let face = false;
    let zoom = 1.5;
    let frameDt = 0;
    let act = null; // idle act
    let react = null; // click reaction, played over the act
    let evt = null; // done / failed
    let runKind = null;
    let mode = 'idle';
    let homeId;
    let runId;
    let arrived = false;
    let prevAct = '';
    let lastSmall = '';
    let prevSmall = '';
    let prevBig = '';
    let prevPerchSmall = '';
    let prevRunAir = '';
    let prevReact = '';
    let touch = 0;
    let wokeAt = null;
    let nextSmall = 0;
    let nextBig = 0;
    let nextWander = 0;
    let clicks = [];
    let beamA = 0;
    let linkA = 0;
    let link = null;
    let angle = 0;
    let parts = [];
    let fr = null;
    let drawn = null;
    let started = false;
    let stillFace = false;
    let hunt = null; // chasing an Enderman the user clicked
    let tether = false; // beam stays on when the hunt leaves the running pillar
    let clouds = [];
    let owed = 0;
    const endermen = kit.endermen;

    // ---- helpers -------------------------------------------------------
    function pick(list, prev) {
      const c = list.filter((n) => n !== prev && n !== prevAct && n !== lastSmall && (n !== 'follow' || env.pointer));
      return c[Math.floor(rng() * c.length) % c.length];
    }

    function start(name) {
      act = { name: name, t0: now, data: {} };
      prevAct = name;
      if (DUR[name] !== Infinity && !BIG.includes(name)) lastSmall = name;
      if (SMALL.includes(name)) prevSmall = name;
      if (BIG.includes(name)) prevBig = name;
    }

    // Small acts never postpone the next big act.
    function plan() {
      nextSmall = now + rnd(5000, 12000);
    }

    function endAct() {
      const n = act && act.name;
      act = null;
      if (BIG.includes(n)) nextBig = now + rnd(30000, 60000);
      if (n === 'wander') nextWander = now + rnd(40000, 70000);
      plan();
    }

    // Sprite pixel -> scene pixel.
    function at(sx, sy) {
      return [px + (face ? -1 : 1) * (sx - 13) * zoom, py + sy * zoom];
    }

    function emit(sx, sy, n, o) {
      const p = at(sx, sy);
      const dir = face ? -1 : 1;
      for (let i = 0; i < n; i++) {
        parts.push({
          x: p[0], y: p[1],
          a: dir * rnd(o.vx[0], o.vx[1]), b: rnd(o.vy[0], o.vy[1]),
          g: o.g || 0, l: 1, d: o.d || 0.04, k: o.k[i % o.k.length], s: o.s || 2, shape: o.shape,
        });
      }
    }

    // Particles pour out of the mouth and fall towards ground spot `x`.
    function breathe(x) {
      const p = at(24, 12);
      owed += frameDt / 11;
      for (; owed >= 1; owed--) {
        const n = rnd(7, 10);
        const g = 0.12;
        parts.push({
          x: p[0], y: p[1],
          a: (x + rnd(-9, 9) - p[0]) / n,
          b: (GROUND - 1 - p[1]) / n - (g * n) / 2,
          g: g, l: 1, d: 0.8 / n, k: BREATH[(rng() * 4) | 0], s: rng() < 0.5 ? 3 : 2,
        });
      }
    }

    // Lingering flat disc of breath, like the game's area effect cloud.
    function pool(x) {
      clouds.push({ x: x, t0: now });
    }

    function drawClouds(g) {
      for (const c of clouds) {
        const age = now - c.t0;
        const r = 19 * Math.min(1, 0.3 + age / 600) * Math.min(1, (CLOUD_MS - age) / 900);
        if (r < 1) continue;
        g.globalAlpha = 0.3;
        for (let y = -3; y <= 3; y++) {
          const l = r * Math.sqrt(1 - (y * y) / 12);
          R(g, '#8a2be2', c.x - l, GROUND + 1 + y, l * 2, 1);
        }
        for (let i = 0; i < 54; i++) {
          const a = kit.hs(i, 3) * 6.283 + (now / 2600) * (i & 1 ? 1 : -1);
          const q = Math.sqrt(kit.hs(i, 5)) * r;
          const up = (kit.hs(i, 9) + now / 1500) % 1;
          g.globalAlpha = 0.9 * Math.sin(Math.max(0.12, 1 - up) * 1.57);
          const z = i % 3 ? 2 : 3;
          R(g, BREATH[i % 4], c.x + Math.cos(a) * q, GROUND + Math.sin(a) * q * 0.17 - up * 6, z, z);
        }
        g.globalAlpha = 1;
      }
    }

    function hearts(n) {
      emit(17, 0, n, { vx: [-0.7, 0.7], vy: [-1.1, -0.5], d: 0.035, k: ['#ff7fb8', '#ff9fe0'], shape: 'heart' });
    }

    // How far the dragon may rise here without touching a crystal.
    function headroom() {
      let top = 84;
      const half = 13 * zoom;
      for (const p of env.layout.items) {
        if (Math.abs(p.x - px) < half + 8) top = Math.max(top, 152 - p.h - 12 + 10);
      }
      return Math.max(2, py - top);
    }

    function moveTo(tx, ty, speed, dt) {
      const d = tx - px;
      px += Math.sign(d) * Math.min(Math.abs(d), (speed * dt) / 1000);
      py += (ty - py) * Math.min(1, dt / 90);
      if (Math.abs(ty - py) < 0.6) py = ty;
      if (Math.abs(d) > 2) face = d < 0;
      return Math.abs(tx - px) < 1 && py === ty;
    }

    // ---- acts: each one only changes the frame `f` ----------------------
    const ACT = {
      look(p, tt, f) {
        f.hx = p < 0.4 ? -2 : p < 0.55 ? 0 : p < 0.9 ? 1 : 0;
        f.hy = p > 0.55 && p < 0.9 ? -1 : 0;
      },
      follow(p, tt, f) {
        if (!env.pointer) return;
        if (Math.abs(env.pointer.x - px) > 6) face = env.pointer.x < px;
        f.hx = 1;
        f.hy = env.pointer.y < py ? -1 : env.pointer.y > py + 30 ? 2 : 0;
      },
      tail(p, tt, f) {
        f.tail = [0, 1, 0, 2][((tt / 120) | 0) % 4];
        f.eye = 2;
      },
      shake(p, tt, f) {
        f.pose = (tt / 90) & 1 ? 5 : 4;
        f.ox = (tt / 60) & 1 ? 1 : -1;
        f.eye = 1;
      },
      stretch(p, tt, f) {
        f.hy = p < 0.5 ? 3 : -1;
        f.eye = 1;
        if (p >= 0.5 && p < 0.85) f.pose = 5;
      },
      yawn(p, tt, f, d) {
        f.eye = p < 0.2 ? 5 : p < 0.8 ? 1 : 5;
        if (p > 0.2 && p < 0.75) {
          f.hy = -1;
          f.mouth = 1;
        }
        if (p > 0.5 && !d.a) {
          d.a = 1;
          emit(24, 10, 9, { vx: [0.5, 1.6], vy: [-0.6, 0.1], g: -0.01, d: 0.05, k: ['#e79bff', '#b45cff', '#cc22fa'] });
        }
      },
      // Ah... ah... CHOO: an accidental dragon's breath that pools on the ground.
      sneeze(p, tt, f, d) {
        if (p < 0.3) {
          f.hy = -1;
          f.hx = p > 0.12 && p < 0.18 ? 0 : -1;
          f.eye = 5;
          f.mouth = p > 0.18 ? 1 : 0;
        } else if (p < 0.62) {
          f.hy = 2;
          f.eye = 1;
          f.mouth = 1;
          f.ox = (face ? 1 : -1) * (p < 0.36 ? 3 : 1);
          const x = clamp(px + (face ? -1 : 1) * (13 * zoom + 16), 24, 296);
          breathe(x);
          if (p > 0.38 && !d.a) {
            d.a = 1;
            pool(x);
          }
        } else {
          f.eye = p < 0.85 ? 4 : 5;
          f.hy = p < 0.85 ? -1 : 0;
        }
      },
      chase(p, tt, f, d) {
        if (d.x0 === undefined) {
          d.x0 = px;
          d.y0 = py;
          d.room = Math.min(10, headroom());
        }
        const a = tt / 430;
        const catchIt = p > 0.86;
        d.mx = clamp(d.x0 + Math.sin(a) * 26, 12, 308);
        d.my = d.y0 + 2 + Math.sin(a * 2.3) * 5;
        if (!catchIt) {
          const goal = clamp(d.x0 + Math.sin(a - 0.6) * 9, 20, 300);
          face = d.mx < px;
          px += (goal - px) * 0.25;
          f.oy = -Math.abs(Math.sin(tt / 210)) * Math.min(5, d.room, headroom());
          f.pose = (tt / 100) & 1 ? 5 : 4;
          f.hy = -1;
          f.eye = 4;
          f.mote = [d.mx, d.my];
        } else {
          f.eye = 2;
          if (!d.a) {
            d.a = 1;
            emit(23, 9, 8, { vx: [-1, 1], vy: [-1, 0.4], d: 0.06, k: ['#fff6c9', '#7ef0cd'] });
          }
        }
      },
      // Drops off, jerks awake, a few times; then sleeps for real.
      nod(p, tt, f, d) {
        d.n = d.n || 2 + Math.floor(rng() * 2);
        const c = tt % 3600;
        if (tt / 3600 >= d.n) {
          start('sleep');
          return;
        }
        if (c < 2700) {
          f.eye = c < 700 ? 5 : 1;
          f.hy = Math.min(4, Math.floor(c / 560));
          f.mouth = 0;
        } else {
          f.eye = c < 3300 ? 4 : 0;
          f.hy = -1;
          f.oy = c < 2850 ? -2 : 0;
          if (c < 3300) f.mark = '!';
        }
      },
      sleep(p, tt, f, d) {
        f.pose = 3;
        f.zzz = true;
        const turn = Math.floor(tt / 13000);
        if (turn !== (d.turn || 0)) {
          d.turn = turn;
          face = !face;
        }
        const b = tt % 8000;
        if (b > 4000 && b < 7000) f.bubble = 1 + Math.abs(Math.sin(((b - 4000) / 3000) * 4.7)) * 3;
        else if (b >= 7000 && b < 7200) f.pop = true;
        d.len = d.len || rnd(60000, 110000);
        if (!env.coffee && tt > d.len) {
          touch = now;
          start('stretch');
        }
      },
      snack(p, tt, f) {
        const c = crystal();
        if (c) face = c.x < px;
        f.hy = -1;
        f.mouth = p < 0.8 && (tt / 190) & 1 ? 1 : 0;
        f.eye = p < 0.8 ? 0 : 2;
        f.snack = p < 0.8;
      },
      airnod(p, tt, f) {
        if (p < 0.72) {
          f.eye = p < 0.18 ? 5 : 1;
          f.hy = Math.min(4, Math.floor(p * 7));
          f.oy = p * 7;
          f.slow = true;
        } else {
          f.eye = 4;
          f.hy = -1;
          f.oy = Math.max(0, (0.8 - p) * 40);
          if (p < 0.92) f.mark = '!';
        }
      },
      roll(p, tt, f) {
        f.rot = Math.floor(p * 4) % 4;
        f.oy = -Math.min(5, headroom());
        f.eye = 2;
      },
    };

    const REACT = {
      hop(p, tt, f, d) {
        if (!d.a) {
          d.a = 1;
          hearts(4);
        }
        const h = Math.abs(Math.sin(p * 6.283));
        f.oy = -h * Math.min(10, headroom());
        if (!f.air) f.pose = h > 0.3 ? 5 : 4;
        f.eye = 2;
      },
      happy(p, tt, f, d) {
        if (tt > (d.a || 0) * 380) {
          d.a = (d.a || 0) + 1;
          hearts(1);
        }
        f.eye = 2;
        f.hy = (tt / 200) & 1 ? 0 : -1;
        f.tail = [0, 1, 0, 2][((tt / 110) | 0) % 4];
      },
      spin(p, tt, f, d) {
        if (!d.a) {
          d.a = 1;
          emit(13, 10, 10, { vx: [-1.6, 1.6], vy: [-1.2, 0.2], g: 0.03, k: ['#fff6c9', '#ff9fe0', '#a970ff'] });
        }
        f.turn = (tt / 110) & 1;
        f.eye = 2;
        if (!f.air) f.pose = 5;
      },
      dizzy(p, tt, f) {
        f.eye = 3;
        f.ox = Math.round(Math.sin(tt / 130) * 2);
        f.hy = (tt / 260) & 1 ? 1 : 0;
        f.hx = (tt / 390) & 1 ? -1 : 0;
        f.stars = true;
      },
      sulk(p, tt, f, d) {
        if (d.away === undefined) d.away = env.pointer ? env.pointer.x > px : !face;
        face = d.away;
        f.eye = p > 0.88 ? 5 : 1;
        f.hy = 1;
        f.tail = p < 0.6 && (tt / 160) & 1 ? 2 : 0;
        if (tt > (d.a || 0) * 1300) {
          d.a = (d.a || 0) + 1;
          emit(23, 10, 4, { vx: [0.3, 0.9], vy: [-0.6, -0.2], d: 0.045, k: ['#cfc6e6', '#8f7bbf'] });
        }
      },
      startle(p, tt, f) {
        f.eye = p < 0.75 ? 4 : 5;
        f.hy = -1;
        if (p < 0.12) f.oy = -Math.min(6, headroom());
        if (p < 0.4) f.mark = '!';
        else f.turn = p > 0.55 && p < 0.75;
      },
    };

    // ---- flights ---------------------------------------------------------
    // Weaves behind one pillar and in front of the next, out and back.
    function wander(dt) {
      const d = act.data;
      const items = env.layout.items;
      if (!items.length) return endAct();
      const off = 8 + 13 * zoom;
      if (!d.route) {
        const L = clamp(items[0].x - off, 15, 305);
        const Rr = clamp(items[items.length - 1].x + off, 15, 305);
        const near = px - L < Rr - px;
        d.route = near ? [L, Rr, L] : [Rr, L, Rr];
        if (items.length === 1) d.route.push(d.route[1], d.route[0]);
        d.leg = 0;
      }
      if (d.leg >= d.route.length) return endAct();
      const wave = Math.cos(Math.PI * ((px - items[0].x) / items[0].g + d.leg));
      const ty = wave > 0 ? FRONT_Y - wave * 24 : FRONT_Y + 1 - wave * 3;
      const goal = d.route[d.leg];
      const slow = clamp(Math.abs(goal - px) / 18, 0.35, 1);
      moveTo(goal, ty, 78 * slow, dt);
      back = wave > 0 || py < FRONT_Y - 0.5;
      if (Math.abs(goal - px) < 1.5) d.leg++;
    }

    function orbit(p, dt) {
      angle += dt / 820;
      const rx = zoom > 1 ? 34 : 23;
      const s = Math.sin(angle);
      const tx = clamp(p.x + Math.cos(angle) * rx, 13 * zoom + 2, 318 - 13 * zoom);
      const ty = s < 0 ? FRONT_Y + s * 20 : env.placement.y + s * 3;
      const x0 = px;
      px += (tx - px) * Math.min(1, dt / 110);
      py += (ty - py) * Math.min(1, dt / 90);
      if (Math.abs(px - x0) > 0.25) face = px < x0;
      back = s < 0 || py < FRONT_Y - 0.5;
    }

    // ---- hunting an Enderman ------------------------------------------------
    function startHunt(e) {
      e.relocated = false;
      wokeAt = null;
      hunt = { e: e, stage: 'alert', t0: now, dodges: rng() < 0.5 ? 1 : 2, a: 0 };
      tether = mode === 'run';
      react = null;
      endAct();
      endermen.panic(e);
    }

    function stage(name) {
      hunt.stage = name;
      hunt.t0 = now;
      hunt.a = 0;
    }

    function endHunt(keepPrey) {
      if (keepPrey) {
        if (hunt.e) hunt.e.marked = false;
      } else if (hunt.stage !== 'laugh') {
        endermen.leave(hunt.e, 30);
      }
      hunt = null;
      runKind = null;
      touch = now;
      plan();
    }

    function stepHunt(home, dt) {
      const h = hunt;
      const e = h.e;
      const tt = now - h.t0;
      back = py < FRONT_Y - 0.5;
      if (h.stage === 'alert') {
        face = e.x < px;
        if (tt > 600) stage('chase');
        return tt > 250;
      }
      if (h.stage === 'chase') {
        if (e.st === 'hop') return true;
        const reach = 13 * zoom + 17;
        let side = px < e.x ? -1 : 1;
        if (e.x + side * reach < 15 || e.x + side * reach > 305) side = -side;
        if (moveTo(e.x + side * reach, home.y, 165, dt)) {
          face = e.x < px;
          stage('breath');
        }
        return true;
      }
      if (h.stage === 'breath') {
        if (tt > 300) breathe(e.st === 'hop' ? h.x : e.x);
        if (tt > 520 && !h.a) {
          h.a = 1;
          h.x = e.x;
          pool(e.x);
        }
        if (h.dodges > 0 && tt > 700) {
          h.dodges--;
          if (endermen.flee(e, px)) stage('lost');
        } else if (tt > 1300) {
          endermen.cry(e);
          stage('watch');
        }
        return true;
      }
      if (h.stage === 'lost') {
        if (tt > 550) stage('chase');
        return true;
      }
      if (h.stage === 'watch') {
        if (tt > 2300) {
          endermen.leave(e, 46);
          stage('laugh');
        }
        return true;
      }
      moveTo(px, home.y, 0, dt);
      if (tt > 2800) endHunt();
      return false;
    }

    function huntFrame(f) {
      const h = hunt;
      const tt = now - h.t0;
      if (h.stage === 'alert') {
        f.eye = 4;
        f.mark = '!';
      } else if (h.stage === 'chase') {
        f.hx = 1;
        f.mouth = 1;
        if (rng() < frameDt / 160) emit(24, 11, 1, { vx: [0.2, 1], vy: [-0.4, 0.3], d: 0.08, k: BREATH });
      } else if (h.stage === 'breath') {
        f.hy = tt < 300 ? -1 : 1;
        f.hx = tt < 300 ? -1 : 1;
        f.mouth = 1;
      } else if (h.stage === 'lost') {
        f.eye = 4;
        f.hy = -1;
        f.turn = tt > 280;
        f.mark = '?';
      } else if (h.stage === 'watch') {
        f.eye = 5;
        f.tail = (tt / 160) & 1 ? 1 : 0;
      } else {
        // Belly laugh: head bobs, wings shake, "HA" floats up.
        const beat = ((tt / 130) | 0) % 2;
        f.eye = 2;
        f.mouth = 1;
        f.hy = beat ? -1 : 1;
        f.oy = beat ? -1 : 0;
        f.pose = tt % 900 > 640 ? 5 : 4;
        if (tt > h.a * 380 && tt < 2300) {
          h.a++;
          const p = at(18, -3);
          parts.push({ x: p[0] + (h.a & 1 ? 8 : -8), y: p[1], a: h.a & 1 ? 0.3 : -0.3, b: -0.6, g: 0, l: 1, d: 0.032, k: h.a & 1 ? '#fff6c9' : '#ff9fe0', shape: 'ha' });
        }
      }
    }

    function runningPillar() {
      return env.layout.items.find((p) => p.state === 'running' || p.state === 'run') || null;
    }

    function crystal() {
      const p = evt ? env.layout.items.find((q) => q.id === evt.id) : runningPillar();
      return p ? { x: p.x, y: env.crystalY(p) } : null;
    }

    // ---- one step ----------------------------------------------------------
    function step(t, e) {
      env = e;
      zoom = e.placement.zoom;
      const home = e.placement;
      if (e.reduced) {
        px = home.x;
        py = home.y;
        face = home.faceLeft;
        back = false;
        act = react = evt = null;
        parts = [];
        clouds = [];
        hunt = null;
        tether = false;
        runId = undefined;
        arrived = false;
        wokeAt = null;
        endermen.clear();
        last = null;
        mode = e.coffee ? 'coffee' : runningPillar() ? 'run' : 'idle';
        beamA = mode === 'run' ? 1 : 0;
        linkA = 0;
        fr = base(false);
        if (mode === 'coffee' && !stillFace) fr.pose = 3;
        if (stillFace) fr.eye = 2;
        return;
      }
      const dt = last === null ? 0 : clamp(t - last, 0, 100);
      last = t;
      now += dt;
      frameDt = dt;
      clouds = clouds.filter((c) => now - c.t0 < CLOUD_MS);
      endermen.step(now, dt, e, px);
      if (hunt && hunt.stage !== 'laugh') {
        const alive = endermen.list().includes(hunt.e);
        const relocated = Boolean(hunt.e.relocated);
        if (relocated) hunt.e.relocated = false;
        if (!alive || relocated || hunt.e.st === 'out') {
          endHunt(true);
        }
      }
      if (!started) {
        started = true;
        touch = now;
        px = home.x;
        py = home.y;
        nextWander = now + rnd(25000, 45000);
        nextBig = now + rnd(18000, 30000);
        plan();
      }

      if (evt && now - evt.t0 > evt.dur) evt = null;
      const target = runningPillar();
      const m = evt ? 'event'
        : e.coffee ? 'coffee'
        : target ? 'run'
        : home.mode.startsWith('arrow-') ? 'arrow'
        : 'idle';
      const prevMode = mode;
      const targetChanged = home.targetId !== homeId;
      // Track the running account id so flipping pages does not look like a new run.
      const runStarted = Boolean(target && target.id !== runId);
      if (runStarted) arrived = false;
      if (target) runId = target.id;
      else if (!e.run) {
        runId = undefined;
        arrived = false;
      }
      const eventStarted = m === 'event' && prevMode !== 'event';
      if (hunt && runStarted) endHunt();
      if (m !== mode || (m !== 'event' && targetChanged)) {
        if (m !== 'event') homeId = home.targetId;
        mode = m;
        runKind = null;
        touch = now;
        // Coffee breaks neither end nor block a hunt; the dragon sleeps after it.
        if (hunt && (eventStarted || runStarted || (targetChanged && !e.run))) endHunt();
        if (targetChanged && !evt) {
          tether = false;
          beamA = 0;
        }
        endAct();
        if (react && !['hop', 'happy', 'spin'].includes(react.name)) react = null;
      }

      let air = false;
      const paused = react && !(act && act.name === 'wander');
      if (mode === 'event') {
        if (py < FRONT_Y) {
          // Glide smoothly out from behind a pillar (max 5 px per 50 ms frame) before the roll.
          const goalY = Math.max(FRONT_Y, home.y);
          const stepY = Math.min((goalY - py) * Math.min(1, dt / 90), (100 * dt) / 1000);
          py = goalY - py <= 0.6 ? goalY : py + stepY;
        }
        back = py < FRONT_Y - 0.5;
        air = py < home.y - 1 || evt.air;
      } else if (hunt) {
        air = stepHunt(home, dt);
      } else if (mode === 'run') {
        air = stepRun(target, home, dt);
      } else if (act && act.name === 'wander') {
        wander(dt);
        air = true;
      } else {
        const arrow = mode === 'arrow';
        const there = act && act.name === 'chase' ? true : moveTo(home.x, home.y, 95, dt);
        back = py < FRONT_Y - 0.5;
        air = !there || arrow;
        if (there && target) arrived = true;
        if (there && !act) face = home.faceLeft;
        if (there && !act && !react && !endermen.marked()) schedule(arrow);
      }

      fr = base(air);
      if (act && ACT[act.name] && !paused) {
        const a = act;
        const tt = now - a.t0;
        ACT[a.name](clamp(tt / DUR[a.name], 0, 1), tt, fr, a.data);
        if (act === a && tt > DUR[a.name]) endAct();
      } else if (act && paused && act.name !== 'sleep') {
        endAct();
      }
      if (react) {
        const r = react;
        const tt = now - r.t0;
        if (tt > r.dur) {
          react = null;
          if (r.name === 'dizzy' && mode === 'idle') setReact('sulk');
        } else {
          REACT[r.name](tt / r.dur, tt, fr, r.data);
        }
      }
      if (evt) stepEvent(now);
      if (hunt) huntFrame(fr);
      else if (!evt && !react && (mode !== 'run' || runKind !== 'arrive') && (!target || arrived)) {
        const prey = endermen.marked();
        if (prey) startHunt(prey);
      }
      if (hovering() && !react && !evt && !hunt && fr.pose !== 3 && !(act && act.name !== 'wander')) {
        fr.hy = -1;
        if (!air) face = e.pointer.x < px - 3 ? true : e.pointer.x > px + 3 ? false : face;
      }
      if (fr.air && !fr.rot) {
        fr.pose = fr.pose === 3 ? 3 : FLAP[((now / (fr.slow ? 210 : 110)) | 0) % 4];
        if (mode !== 'run' || runKind !== 'orbit') fr.oy += Math.round(Math.sin(now / 260) * 1.5);
      }
      if (!back && (fr.air || fr.rot)) {
        // Odd quarter-turns lift the top of the 26x20 sprite by 3*zoom px.
        // Grounded hops/chase/startle are clamped by headroom() instead so they keep their bounce.
        const rotLift = fr.rot & 1 ? 3 * zoom : 0;
        fr.oy = Math.max(fr.oy, FRONT_Y - py + rotLift);
      }

      // Beam: strong while its account runs, faint when just passing by.
      const c = crystal();
      const close = c && Math.abs(c.x - px) < 72;
      if (hunt && mode === 'run') tether = true;
      else if (close) tether = false;
      const near = close || (c && tether);
      const want = near && (mode === 'run' || mode === 'event') ? 1 : 0;
      beamA += (want - beamA) * Math.min(1, dt / 180);
      if (mode !== 'run' && mode !== 'event') {
        beamA = 0;
        tether = false;
      }
      let best = null;
      if (act && act.name === 'wander') {
        for (const p of e.layout.items) {
          const d = Math.abs(p.x - px);
          if (p.state !== 'setup' && p.state !== 'off' && d < 30 && (!best || d < best.d)) best = { d: d, id: p.id };
        }
      }
      if (best) link = best.id;
      linkA += ((best ? 1 : 0) - linkA) * Math.min(1, dt / 220);

      const k = dt / 50;
      parts = parts.filter((q) => (q.l -= q.d * k) > 0);
      for (const q of parts) {
        q.x += q.a * k;
        q.y += q.b * k;
        q.b += q.g * k;
      }
    }

    function base(air) {
      const blink = !env.reduced && now % 3400 < 150;
      return { pose: 4, eye: blink ? 1 : 0, hx: 0, hy: 0, tail: 0, mouth: 0, ox: 0, oy: 0, rot: 0, air: air };
    }

    function schedule(arrow) {
      if (mode === 'coffee') {
        if (prevAct !== 'yawn' && prevAct !== 'sleep') start('yawn');
        else start('sleep');
        return;
      }
      if (arrow) {
        if (now > nextSmall) start(pick(['look', 'shake', 'roll'], prevAct));
        return;
      }
      if (now - touch > DROWSY_MS) start('nod');
      else if (now > nextWander && !env.run) start('wander');
      else if (now > nextBig) start(pick(BIG, prevBig));
      else if (now > nextSmall) start(pick(SMALL, prevSmall));
    }

    // While an account runs: circle it, hover, or land; the beam stays on.
    function stepRun(p, home, dt) {
      if (!runKind) {
        runKind = 'arrive';
        angle = home.faceLeft ? Math.PI : 0;
      }
      if (runKind === 'arrive') {
        const there = moveTo(home.x, home.y, 120, dt);
        back = py < FRONT_Y - 0.5;
        if (there) {
          arrived = true;
          nextRun('orbit');
        }
        return true;
      }
      if (now > runUntil && !act && !react) {
        nextRun(now > nextBig ? 'perch' : pick(['orbit', 'hover', 'perch'], runKind));
      }
      if (runKind === 'orbit' && !act) {
        if (!react) orbit(p, dt);
        return true;
      }
      const there = moveTo(home.x, home.y, 80, dt);
      back = py < FRONT_Y - 0.5;
      if (!there) return true;
      if (!act) face = home.faceLeft;
      if (!act && !react && !endermen.marked()) {
        if (runKind === 'perch') {
          if (now > nextBig) {
            start(pick(RUN_PERCH_BIG, prevBig));
          } else if (now > nextSmall) {
            prevPerchSmall = pick(RUN_PERCH_SMALL, prevPerchSmall);
            start(prevPerchSmall);
          }
        } else if (now > nextSmall) {
          prevRunAir = pick(RUN_AIR, prevRunAir);
          start(prevRunAir);
        }
      }
      return runKind !== 'perch';
    }
    let runUntil = 0;
    function nextRun(kind) {
      runKind = kind;
      angle = env.placement.faceLeft ? Math.PI : 0;
      runUntil = now + (kind === 'orbit' ? rnd(7000, 12000) : rnd(8000, 13000));
      nextSmall = now + rnd(900, 2200);
    }

    function stepEvent(t) {
      const p = (t - evt.t0) / evt.dur;
      if (evt.kind === 'done') {
        fr.eye = 2;
        if (p > 0.45) {
          if (!evt.fired) {
            evt.fired = true;
            emit(13, 8, 34, { vx: [-2.2, 2.2], vy: [-2, 0], g: 0.05, k: ['#c9ffe9', '#3fcf9f', '#fff6c9'] });
          }
          if (p < 0.85) {
            fr.rot = Math.floor(((p - 0.45) / 0.4) * 4) % 4;
            fr.oy = -Math.min(5, headroom());
          }
        }
      } else {
        if (!evt.fired) {
          evt.fired = true;
          emit(13, 6, 22, { vx: [-1.8, 1.8], vy: [-1.5, 0.3], g: 0.04, k: ['#ffd48a', '#c9712f'] });
        }
        if (p < 0.35) {
          fr.eye = 4;
          fr.ox = (t / 50) & 1 ? 2 : -2;
          fr.mark = '!';
        } else {
          fr.eye = 5;
          fr.hy = 2;
        }
      }
    }

    function event(kind, id) {
      if (!env || env.reduced) return;
      if (id === runId) runId = undefined;
      const p = env.layout.items.find((q) => q.id === id);
      if (p && Math.abs(p.x - px) > 72) tether = true;
      evt = { kind: kind, id: id, t0: now, dur: kind === 'done' ? 1700 : 1900, air: true };
      react = null;
    }

    // ---- pointer -------------------------------------------------------------
    function hit(x, y) {
      if (!drawn) return false;
      if (drawn.rot) return Math.abs(x - px) < 12 * zoom && Math.abs(y - py - 10 * zoom) < 10 * zoom;
      let sx = Math.floor((x - drawn.x) / zoom);
      const sy = Math.floor((y - drawn.y) / zoom);
      if (drawn.flip) sx = 25 - sx;
      const m = drawn.mask;
      return Boolean(m[sy] && m[sy][sx]);
    }

    function hovering() {
      return Boolean(env && env.pointer && hit(env.pointer.x, env.pointer.y));
    }

    function setReact(name) {
      react = { name: name, t0: now, dur: DUR[name] * (mode === 'idle' ? 1 : 0.7), data: {} };
      prevReact = name;
    }

    function poke(x, y) {
      if (!env) return;
      if (env.reduced) {
        stillFace = true;
        return;
      }
      // Behind the pillars the dragon is behind any Enderman, so the Enderman wins.
      const prey = back ? endermen.at(x, y) : (!hit(x, y) && endermen.at(x, y));
      if (prey) {
        // Hunted right away, or as soon as the dragon is free.
        prey.marked = true;
        touch = now;
        if (react && (react.name === 'sulk' || react.name === 'dizzy')) react = null;
        return;
      }
      if (evt || hunt) return;
      if (react && react.name === 'sulk') {
        emit(23, 10, 3, { vx: [0.3, 0.9], vy: [-0.6, -0.2], d: 0.05, k: ['#cfc6e6'] });
        return;
      }
      if (react && react.name === 'dizzy') return;
      touch = now;
      clicks = clicks.filter((c) => now - c < 3000);
      clicks.push(now);
      const wasNodding = wokeAt !== null && now - wokeAt <= 1500;
      if (clicks.length >= 5) {
        wokeAt = null;
        clicks = [];
        setReact('dizzy');
      } else if ((act && (act.name === 'sleep' || act.name === 'nod')) || wasNodding) {
        wokeAt = null;
        if (act) endAct();
        setReact('startle');
      } else {
        wokeAt = null;
        setReact(pick(['hop', 'happy', 'spin'], prevReact));
      }
    }

    // ---- drawing ----------------------------------------------------------------
    function beam(g, x0, y0, x1, y1, t, pal, a, o) {
      const dx = x1 - x0;
      const dy = y1 - y0;
      const len = Math.hypot(dx, dy) || 1;
      const nx = -dy / len;
      const ny = dx / len;
      const n = Math.ceil(len / 1.5);
      const pos = (f) => {
        const w = Math.sin(f * Math.PI);
        const s = w * (Math.sin(t / 420) * 3 + Math.sin(f * len * 0.3 - t / 110) * 1.6);
        return [x0 + dx * f + nx * s, y0 + dy * f + ny * s];
      };
      for (let i = 0; i <= n; i++) {
        const f = i / n;
        if (o.cut && Math.abs(f - 0.5) < o.cut / 2) continue;
        const p = pos(f);
        if (o.thin) {
          if ((i + ((t / 90) | 0)) % 3 === 0) continue;
          g.globalAlpha = a;
          R(g, pal[0], p[0], p[1]);
          continue;
        }
        g.globalAlpha = a * 0.22;
        R(g, pal[1], p[0] - 2, p[1] - 2, 5, 5);
        g.globalAlpha = a;
        R(g, (i - ((t / 60) | 0)) & 2 ? pal[0] : pal[1], p[0] - 0.5, p[1] - 0.5, 2, 2);
      }
      if (!o.thin && !o.cut) {
        for (let k = 0; k < 3; k++) {
          const p = pos((t / 900 + k / 3) % 1);
          g.globalAlpha = a;
          R(g, pal[2], p[0] - 1, p[1] - 1, 3, 3);
        }
      }
      g.globalAlpha = 1;
    }

    function drawBeams(g, t) {
      const mouth = at(fr.snack ? 24 : 12, fr.snack ? 9 : 11);
      const c = crystal();
      if (c && beamA > 0.03) {
        let pal = BEAM;
        let a = beamA;
        let cut = 0;
        if (evt) {
          const p = (t - evt.t0) / evt.dur;
          pal = evt.kind === 'done' ? BEAM_DONE : BEAM_FAIL;
          if (evt.kind === 'done') a *= clamp((0.6 - p) * 6, 0, 1);
          else {
            cut = clamp(p * 3.4, 0.05, 1);
            if (p > 0.3) a = 0;
          }
        }
        if (a > 0.03) {
          beam(g, c.x, c.y, mouth[0] + fr.ox, mouth[1] + fr.oy, t, pal, a, { cut: cut });
          if (!cut) kit.glow(pal[1], mouth[0], mouth[1], 9, 8, 0.25 * a);
        }
      }
      if (linkA > 0.05) {
        const p = env.layout.items.find((q) => q.id === link);
        if (p) {
          beam(g, p.x, env.crystalY(p), mouth[0], mouth[1], t, [kit.GL[p.state] ? kit.GL[p.state][0] : '#d6c3fa'], 0.6 * linkA, { thin: true });
        }
      }
    }

    function drawDragon(g, t) {
      const sprite = kit.sprite(fr.pose, fr.eye, fr);
      const flip = Boolean(face) !== Boolean(fr.turn);
      const w = 26 * zoom;
      const h = 20 * zoom;
      const x = Math.round(px - w / 2 + fr.ox);
      const y = Math.round(py + fr.oy);
      kit.glow('#a970ff', px, y + 16, 24, 16, 0.2);
      g.save();
      g.imageSmoothingEnabled = false;
      g.translate(x + w / 2, y + h / 2);
      if (fr.rot) g.rotate((fr.rot * Math.PI) / 2 * (flip ? -1 : 1));
      g.scale(flip ? -zoom : zoom, zoom);
      g.drawImage(sprite, -13, -10);
      g.restore();
      drawn = { x: x, y: y, flip: flip, mask: sprite.mask, rot: fr.rot };
      if (fr.snack || beamA > 0.5) {
        const p = at(12, 11);
        g.globalAlpha = 0.5 + 0.4 * Math.sin(t / 130);
        R(g, '#ffd9fb', p[0] + fr.ox - 1, p[1] + fr.oy - 1, 3, 3);
        g.globalAlpha = 1;
      }
      extras(g, t);
    }

    function extras(g, t) {
      const oy = fr.oy;
      if (fr.mark) {
        const p = at(17, -5);
        R(g, '#1d1928', p[0] - 2, p[1] + oy - 2, 4, 10);
        if (fr.mark === '?') {
          R(g, '#1d1928', p[0] - 3, p[1] + oy - 2, 7, 6);
          R(g, '#fff6c9', p[0] - 2, p[1] + oy - 1, 4, 1);
          R(g, '#fff6c9', p[0] + 1, p[1] + oy, 2, 2);
          R(g, '#fff6c9', p[0] - 1, p[1] + oy + 2, 2, 2);
        } else {
          R(g, '#fff6c9', p[0] - 1, p[1] + oy - 1, 2, 5);
        }
        R(g, '#fff6c9', p[0] - 1, p[1] + oy + 5, 2, 2);
      }
      if (fr.stars) {
        for (let i = 0; i < 3; i++) {
          const a = t / 210 + i * 2.09;
          const p = at(18, 1);
          const x = p[0] + Math.cos(a) * 11;
          const y = p[1] + Math.sin(a) * 3;
          R(g, '#fff6c9', x - 1, y, 3, 1);
          R(g, '#fff6c9', x, y - 1, 1, 3);
        }
      }
      if (fr.zzz) {
        const p = at(20, 5);
        for (let i = 0; i < 3; i++) {
          const f = (t / 2600 + i / 3) % 1;
          const x = p[0] + f * 8;
          const y = p[1] - f * 16;
          g.globalAlpha = 1 - f;
          R(g, '#d6c3fa', x, y, 3, 1);
          R(g, '#d6c3fa', x + 1, y + 1, 1, 1);
          R(g, '#d6c3fa', x, y + 2, 3, 1);
        }
        g.globalAlpha = 1;
      }
      if (fr.bubble || fr.pop) {
        const p = at(24, 15);
        const r = Math.round(fr.bubble || 4);
        const bx = p[0] + (face ? -r : r);
        if (fr.pop) {
          for (const [i, j] of [[-4, 0], [4, 0], [0, -4], [0, 4]]) R(g, '#bfe9ff', bx + i, p[1] + j, 1, 1);
        } else {
          g.globalAlpha = 0.6;
          for (let q = -r; q <= r; q++) {
            const l = Math.round(Math.sqrt(r * r - q * q));
            R(g, '#8fcdf5', bx - l, p[1] + q, l * 2 + 1, 1);
          }
          g.globalAlpha = 1;
          R(g, '#ffffff', bx - r / 2, p[1] - r / 2, 1, 1);
        }
      }
      if (fr.mote) {
        R(g, '#7ef0cd', fr.mote[0] - 1, fr.mote[1], 4, 2);
        R(g, '#7ef0cd', fr.mote[0], fr.mote[1] - 1, 2, 4);
        R(g, '#ffffff', fr.mote[0], fr.mote[1], 2, 2);
      }
    }

    function drawParts(g) {
      for (const q of parts) {
        g.globalAlpha = Math.min(1, q.l * 1.6);
        if (q.shape === 'heart') {
          R(g, q.k, q.x - 2, q.y - 1, 2, 2);
          R(g, q.k, q.x + 1, q.y - 1, 2, 2);
          R(g, q.k, q.x - 2, q.y, 5, 1);
          R(g, q.k, q.x - 1, q.y + 1, 3, 1);
          R(g, q.k, q.x, q.y + 2, 1, 1);
        } else if (q.shape === 'ha') {
          for (const [i, j, w, h] of [[0, 0, 1, 5], [2, 0, 1, 5], [1, 2, 1, 1], [4, 1, 1, 4], [6, 1, 1, 4], [5, 0, 1, 1], [5, 2, 1, 1]]) {
            R(g, '#1d1928', q.x + i - 2, q.y + j + 1, w, h);
            R(g, q.k, q.x + i - 3, q.y + j, w, h);
          }
        } else {
          R(g, q.k, q.x, q.y, q.s, q.s);
        }
      }
      g.globalAlpha = 1;
    }

    // `behind` pass runs before the pillars are painted, the other one after.
    // All animation timings use the mascot's own clock `now`, never raw page time.
    function draw(g, _t, behind) {
      if (!fr) return;
      if (!behind) {
        endermen.draw(g);
        drawClouds(g);
      }
      // A long beam may cross other crystals, so it runs behind the pillars.
      const c = tether && crystal();
      const far = c && Math.abs(c.x - px) >= 72;
      if (far && behind) drawBeams(g, now);
      if (behind === back) {
        // Behind the pillars the body would hide the short beam, so it goes on top.
        if (!back && !far) drawBeams(g, now);
        drawDragon(g, now);
        if (back && !far) drawBeams(g, now);
      }
      if (!behind) drawParts(g);
    }

    return {
      step: step,
      draw: draw,
      hit: (x, y) => hit(x, y) || Boolean(endermen.at(x, y)),
      poke: poke,
      event: event,
      // Pointer activity anywhere in the window keeps the dragon awake.
      stir() {
        touch = now;
        if (act && act.name === 'nod') {
          act = null;
          wokeAt = now;
        }
      },
      clearStillFace() {
        stillFace = false;
      },
      // Force an act or reaction (tests and demo).
      play(name) {
        react = null;
        touch = now;
        if (name === 'enderman' || name === 'hunt') {
          const free = name === 'hunt' && endermen.list().find((q) => q.st === 'idle' && !q.marked);
          const e = free || endermen.spawn(px);
          if (e && name === 'hunt') e.marked = true;
          return;
        }
        if (hunt) endHunt();
        if (REACT[name]) {
          act = null;
          setReact(name);
        } else if (mode === 'run' && ['orbit', 'hover', 'perch'].includes(name)) {
          act = null;
          nextRun(name);
        } else {
          if (mode === 'run' && runKind === 'orbit') nextRun('hover');
          start(name);
        }
      },
      info: () => ({
        mode: mode,
        act: evt ? evt.kind : hunt ? 'hunt-' + hunt.stage : react ? react.name : act ? act.name : mode === 'run' ? runKind || 'arrive' : 'rest',
        x: px,
        y: py + (fr ? fr.oy : 0),
        back: back,
        zoom: zoom,
        beam: beamA,
        link: linkA,
        clouds: clouds.length,
        endermen: endermen.list().length,
        rot: fr ? fr.rot : 0,
      }),
    };
  }

  global.OuterIslandsMascot = { create: create };
})(window);
