"""Tests for the Outer Islands mascot, Endermen, crystal hitboxes, and wiring (AC3-AC35)."""

from __future__ import annotations

import json
import time
import unittest
from typing import Any, Dict, List

from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.keys import Keys

from tests.gui.harness import create_driver, load_page, quit_driver

BASELINE_SPRITE_HASHES: Dict[str, str] = {
    "0_0": "d23a7b77",
    "0_1": "b99a99a7",
    "1_0": "30fbd739",
    "1_1": "fb102cd9",
    "2_0": "a9f819eb",
    "2_1": "cf24695b",
    "3_0": "f1dca431",
    "3_1": "f1dca431",
    "4_0": "aa0da7e8",
    "4_1": "304239e8",
}

# Reusable seeded PRNG and stub drawing helpers injected into simulation tests.
SIM_PREAMBLE = r"""
function makeRng(seed) {
  let s = seed >>> 0;
  return function () {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
function stubCtx() {
  return {
    globalAlpha: 1,
    fillStyle: '',
    imageSmoothingEnabled: false,
    fillRect() {},
    save() {},
    restore() {},
    translate() {},
    rotate() {},
    scale() {},
    drawImage() {},
  };
}
function makeMask() {
  return Array.from({ length: 20 }, () => Array(26).fill(true));
}
function makeAccs(n, runningIdx) {
  const out = [];
  for (let i = 0; i < n; i++) {
    out.push({
      id: 'a' + i,
      label: 'A' + i,
      state: i === runningIdx ? 'running' : 'ready',
      progress: i === runningIdx ? 0.4 : null,
    });
  }
  return out;
}
function makeRig(opts) {
  const o = opts || {};
  const rng = makeRng(o.seed === undefined ? 42 : o.seed);
  const enRng = makeRng(o.enSeed === undefined ? 101 : o.enSeed);
  const wrappedEnRng = o.countEnRng
    ? (() => { o.countEnRng.n++; return enRng(); })
    : enRng;
  const endermen = window.OuterIslandsEndermen.create({
    R: () => {},
    rng: wrappedEnRng,
  });
  const spr = { width: 26, height: 20, mask: makeMask() };
  const mascot = window.OuterIslandsMascot.create({
    R: () => {},
    GL: window.EndSprites.GL,
    glow: () => {},
    sprite: () => spr,
    hs: window.EndSprites.hs,
    endermen: endermen,
    rng: rng,
  });
  const g = stubCtx();
  let t = 0;
  function envFor(cfg) {
    const c = cfg || {};
    const accs = c.accounts || makeAccs(c.n === undefined ? 4 : c.n, c.runningIdx);
    const page = c.page || 0;
    const layout = window.OuterIslandsScene.layoutPillars(accs, page);
    const run = Boolean(c.run);
    const coffee = Boolean(c.coffee);
    const selected = c.selected !== undefined ? c.selected : (accs[0] ? accs[0].id : null);
    const placement = window.OuterIslandsScene.computeDragonPlacement(
      accs, page, selected, run, coffee
    );
    return {
      layout: layout,
      placement: placement,
      run: run,
      coffee: coffee,
      reduced: Boolean(c.reduced),
      pointer: c.pointer === undefined ? null : c.pointer,
      crystalY: (p) => 152 - p.h - 12 + Math.round(Math.sin(t / 420) * 2),
    };
  }
  function tick(dt, cfg, drawPass) {
    t += dt;
    const e = envFor(cfg);
    mascot.step(t, e);
    if (drawPass !== false) {
      mascot.draw(g, t, true);
      mascot.draw(g, t, false);
    }
    return e;
  }
  return { mascot, endermen, g, tick, envFor, getT: () => t, setT: (v) => { t = v; } };
}
"""


def _accounts_js(count: int, setup_idx: int = -1) -> str:
    rows: List[Dict[str, Any]] = []
    for i in range(count):
        rows.append(
            {
                "id": f"acc{i + 1}",
                "label": f"User{i + 1}",
                "first_setup_done": i != setup_idx,
                "is_current": i == 0,
                "created_at": f"2026-01-{(i % 28) + 1:02d}T00:00:00",
                "completed_today": i == 0,
                "unreadable": False,
            }
        )
    return json.dumps(rows)


class MascotTests(unittest.TestCase):
    driver: Any
    profile_dir: Any

    @classmethod
    def setUpClass(cls) -> None:
        cls.driver, cls.profile_dir = create_driver(width=624, height=801)
        load_page(cls.driver, "index.html", width=624, height=801)

    @classmethod
    def tearDownClass(cls) -> None:
        quit_driver(cls.driver, cls.profile_dir)

    def _sim(self, body: str, *args: Any) -> Any:
        return self.driver.execute_script(SIM_PREAMBLE + "\n" + body, *args)

    # ---- Phase 1: Scene draws through mascot ----
    def test_ac3_sprite_modes_and_baseline_hashes(self) -> None:
        res = self.driver.execute_script(r"""
            const hashes = {};
            for (let p = 0; p < 5; p++) {
              for (let s = 0; s < 2; s++) {
                const cv = window.EndSprites.makeDragonSprite(p, s);
                const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
                let h = 2166136261 >>> 0;
                for (let i = 0; i < d.length; i++) { h ^= d[i]; h = Math.imul(h, 16777619) >>> 0; }
                hashes[p + '_' + s] = h.toString(16).padStart(8, '0');
              }
            }
            const missing = [];
            for (const pose of [0, 1, 2, 3, 4, 5]) {
              for (const eye of [0, 1, 2, 3, 4, 5]) {
                for (const hx of [-2, 0, 1]) {
                  for (const hy of [-1, 0, 3]) {
                    for (const tail of [0, 1, 2]) {
                      for (const mouth of [0, 1]) {
                        const cv = window.EndSprites.makeDragonSprite(pose, eye, { hx, hy, tail, mouth });
                        if (!cv || !Array.isArray(cv.mask) || cv.mask.length !== 20 || cv.mask[0].length !== 26) {
                          missing.push([pose, eye, hx, hy, tail, mouth]);
                        }
                      }
                    }
                  }
                }
              }
            }
            return { hashes, missing };
            """)
        self.assertEqual(BASELINE_SPRITE_HASHES, res["hashes"])
        self.assertEqual([], res["missing"])

    def test_ac4_secondary_pages_load_without_mascot(self) -> None:
        for page in ("history.html", "background_logs.html", "dashboard.html"):
            with self.subTest(page=page):
                load_page(self.driver, page)
                info = self.driver.execute_script(
                    "return {"
                    "  hasMascot: Boolean(window.OuterIslandsMascot),"
                    "  hasEndermen: Boolean(window.OuterIslandsEndermen),"
                    "  hasSprites: Boolean(window.EndSprites),"
                    "};"
                )
                logs = self.driver.get_log("browser")
                severe = [entry for entry in logs if entry.get("level") == "SEVERE"]
                self.assertFalse(info["hasMascot"])
                self.assertFalse(info["hasEndermen"])
                self.assertTrue(info["hasSprites"])
                self.assertEqual([], severe, f"JS errors on {page}: {severe}")
        load_page(self.driver, "index.html")

    def test_ac5_no_sky_beam_above_running_crystal(self) -> None:
        diff = self.driver.execute_script(r"""
            const cv = document.getElementById('scene_canvas');
            const ctx = cv.getContext('2d');
            const baseAccs = [{ id: 'a1', label: 'One', state: 'ready', progress: null }];
            const runAccs = [{ id: 'a1', label: 'One', state: 'running', progress: 0.4 }];
            sceneInstance.setState({ accounts: baseAccs, selected: 'a1', run: null, reducedMotion: true });
            sceneInstance.renderOnce(100);
            const p = OuterIslandsScene.layoutPillars(baseAccs, 0).items[0];
            const by = 152 - p.h - 12;
            const y0 = Math.max(0, by - 46);
            // Stop above the crystal's own 15-px glow halo so only the removed sky beam is tested.
            const y1 = Math.max(0, by - 16);
            const readCol = () => Array.from(ctx.getImageData(p.x - 3, y0, 7, y1 - y0).data);
            const before = readCol();
            sceneInstance.setState({ accounts: runAccs, selected: 'a1', run: 'one', reducedMotion: true });
            sceneInstance.renderOnce(100);
            const after = readCol();
            let changed = 0;
            for (let i = 0; i < before.length; i += 4) {
              if (before[i] !== after[i] || before[i+1] !== after[i+1] || before[i+2] !== after[i+2]) changed++;
            }
            return { changed, px: p.x, y0, y1 };
            """)
        self.assertEqual(0, diff["changed"], f"Sky column changed: {diff}")

    # ---- Phase 2: Behaviour simulations ----
    def test_ac6_idle_acts_timing_and_no_back_to_back_repeat(self) -> None:
        res = self._sim(r"""
            const SMALL = new Set(['look', 'follow', 'tail', 'shake']);
            const BIG = new Set(['yawn', 'sneeze', 'chase', 'stretch']);
            const rig = makeRig({ seed: 7 });
            const cfg = { n: 4, pointer: { x: 200, y: 120 } };
            const seenSmall = new Set();
            const seenBig = new Set();
            let sawWander = false;
            let lastSmall = '';
            let lastBig = '';
            let repeatSmall = 0;
            let repeatBig = 0;
            let prevAct = 'rest';
            let bigStarts = [];
            let smallStarts = [];
            let lastBigStart = null;
            let lastSmallStart = null;
            let cleanSmallGap = true;
            // 40 minutes at 100 ms steps, stirring every 20 s so it stays awake.
            for (let i = 0; i < 24000; i++) {
              if (i % 200 === 0) rig.mascot.stir();
              rig.tick(100, cfg, false);
              const act = rig.mascot.info().act;
              const now = rig.getT();
              if (act !== prevAct) {
                if (act === 'wander') sawWander = true;
                if (SMALL.has(act)) {
                  seenSmall.add(act);
                  if (act === lastSmall) repeatSmall++;
                  lastSmall = act;
                  if (lastSmallStart !== null && cleanSmallGap) smallStarts.push(now - lastSmallStart);
                  lastSmallStart = now;
                  cleanSmallGap = true;
                } else if (BIG.has(act)) {
                  seenBig.add(act);
                  if (act === lastBig) repeatBig++;
                  lastBig = act;
                  if (lastBigStart !== null) bigStarts.push(now - lastBigStart);
                  lastBigStart = now;
                  cleanSmallGap = false;
                } else if (act === 'wander') {
                  cleanSmallGap = false;
                }
                prevAct = act;
              }
            }
            const sortedBig = bigStarts.slice().sort((a, b) => a - b);
            const medBig = sortedBig[Math.floor(sortedBig.length / 2)];
            return {
              seenSmall: Array.from(seenSmall).sort(),
              seenBig: Array.from(seenBig).sort(),
              sawWander,
              repeatSmall,
              repeatBig,
              minBig: sortedBig[0],
              medBig,
              maxBig: sortedBig[sortedBig.length - 1],
              bigCount: sortedBig.length,
              smallGapsCount: smallStarts.length,
              minSmall: Math.min(...smallStarts),
            };
            """)
        self.assertEqual(["follow", "look", "shake", "tail"], res["seenSmall"])
        self.assertEqual(["chase", "sneeze", "stretch", "yawn"], res["seenBig"])
        self.assertTrue(res["sawWander"])
        self.assertEqual(0, res["repeatSmall"])
        self.assertEqual(0, res["repeatBig"])
        self.assertGreaterEqual(res["minBig"], 30000)
        self.assertGreaterEqual(res["medBig"], 40000)
        self.assertLessEqual(res["medBig"], 60000)
        self.assertGreaterEqual(res["minSmall"], 5000)

    def test_ac7_idle_nod_sleep_stir_and_pointer_leave(self) -> None:
        res = self._sim(r"""
            const rig = makeRig({ seed: 11 });
            const cfg = { n: 4 };
            let sawNod = false, sawSleep = false;
            for (let i = 0; i < 800; i++) {
              rig.tick(100, cfg, false);
              const a = rig.mascot.info().act;
              if (a === 'nod') sawNod = true;
              if (a === 'sleep') { sawSleep = true; break; }
            }
            // Start a fresh rig to test stir() stops nod.
            const rig2 = makeRig({ seed: 11 });
            for (let i = 0; i < 650; i++) {
              rig2.tick(100, cfg, false);
              if (rig2.mascot.info().act === 'nod') break;
            }
            const beforeStir = rig2.mascot.info().act;
            rig2.mascot.stir();
            rig2.tick(50, cfg, false);
            const afterStir = rig2.mascot.info().act;

            // Pointer moving keeps dragon awake past 90 s.
            const rig3 = makeRig({ seed: 11 });
            let sleptWhileActive = false;
            for (let i = 0; i < 950; i++) {
              if (i % 100 === 0) rig3.mascot.stir();
              rig3.tick(100, cfg, false);
              const a = rig3.mascot.info().act;
              if (a === 'nod' || a === 'sleep') sleptWhileActive = true;
            }

            // Real scene.setPointer(null) must NOT stir/wake a nodding dragon.
            const cv = document.createElement('canvas');
            cv.width = 320; cv.height = 400;
            const sc = window.OuterIslandsScene.createScene(cv, null);
            const accs = makeAccs(4);
            sc.setState({ accounts: accs, selected: 'a0', run: null, reducedMotion: false });
            let t = 1000;
            sc.renderOnce(t);
            for (let i = 0; i < 700; i++) {
              t += 100;
              sc.renderOnce(t);
              if (sc.mascot.info().act === 'nod') break;
            }
            const beforeLeave = sc.mascot.info().act;
            sc.setPointer(null);
            sc.renderOnce(t + 50);
            const afterLeave = sc.mascot.info().act;
            sc.destroy();

            return { sawNod, sawSleep, beforeStir, afterStir, sleptWhileActive, beforeLeave, afterLeave };
            """)
        self.assertTrue(res["sawNod"])
        self.assertTrue(res["sawSleep"])
        self.assertEqual("nod", res["beforeStir"])
        self.assertNotEqual("nod", res["afterStir"])
        self.assertFalse(res["sleptWhileActive"])
        self.assertEqual("nod", res["beforeLeave"])
        self.assertEqual("nod", res["afterLeave"])

    def test_ac8_wander_front_back_home_and_faint_beam(self) -> None:
        res = self._sim(r"""
            const rig = makeRig({ seed: 13 });
            const cfg = { n: 4 };
            rig.tick(50, cfg, false);
            const homeX = rig.mascot.info().x;
            rig.mascot.play('wander');
            let sawFront = false, sawBack = false, maxLink = 0;
            for (let i = 0; i < 400; i++) {
              rig.tick(50, cfg, false);
              const inf = rig.mascot.info();
              if (inf.act === 'wander') {
                if (inf.back) sawBack = true; else sawFront = true;
                maxLink = Math.max(maxLink, inf.link);
              } else if (i > 10) break;
            }
            for (let i = 0; i < 120; i++) rig.tick(50, cfg, false);
            return { sawFront, sawBack, maxLink, endDist: Math.abs(rig.mascot.info().x - homeX) };
            """)
        self.assertTrue(res["sawFront"])
        self.assertTrue(res["sawBack"])
        self.assertGreater(res["maxLink"], 0.1)
        self.assertLess(res["endDist"], 4.0)

    def test_ac9_ac10_run_acts_and_beam_uptime(self) -> None:
        res = self._sim(r"""
            const rig = makeRig({ seed: 19 });
            const cfg = { n: 4, runningIdx: 1, run: true, pointer: { x: 180, y: 120 } };
            const seen = new Set();
            let arriveIdx = null;
            let beamOnAfter = null;
            let maxOffRun = 0;
            let curOff = 0;
            let beamEverOn = false;
            for (let i = 0; i < 12000; i++) {
              rig.tick(100, cfg, false);
              const inf = rig.mascot.info();
              seen.add(inf.act);
              if (arriveIdx === null && inf.act !== 'arrive') arriveIdx = i;
              if (arriveIdx !== null && beamOnAfter === null && inf.beam > 0.5) beamOnAfter = (i - arriveIdx) * 100;
              if (inf.beam > 0.5) beamEverOn = true;
              if (beamEverOn) {
                if (inf.beam < 0.2) curOff += 100; else curOff = 0;
                maxOffRun = Math.max(maxOffRun, curOff);
              }
            }
            return { seen: Array.from(seen).sort(), beamOnAfter, maxOffRun };
            """)
        for name in (
            "orbit",
            "hover",
            "perch",
            "snack",
            "airnod",
            "roll",
            "shake",
            "look",
            "tail",
            "yawn",
            "sneeze",
            "follow",
        ):
            self.assertIn(name, res["seen"], f"Missing run act {name}")
        self.assertIsNotNone(res["beamOnAfter"])
        self.assertLessEqual(res["beamOnAfter"], 1500)
        self.assertLessEqual(res["maxOffRun"], 500)

    def test_ac11_coffee_break_sleeps_with_no_beam(self) -> None:
        res = self._sim(r"""
            const rig = makeRig({ seed: 23 });
            const cfg = { n: 4, runningIdx: 0, run: true, coffee: true };
            let sawSleep = false, maxBeam = 0;
            for (let i = 0; i < 100; i++) {
              rig.tick(100, cfg, false);
              const inf = rig.mascot.info();
              if (inf.act === 'sleep') sawSleep = true;
              maxBeam = Math.max(maxBeam, inf.beam);
            }
            return { sawSleep, maxBeam };
            """)
        self.assertTrue(res["sawSleep"])
        self.assertEqual(0, res["maxBeam"])

    def test_ac12_events_play_in_front_even_from_behind(self) -> None:
        res = self._sim(r"""
            const out = {};
            for (const kind of ['done', 'failed']) {
              const rig = makeRig({ seed: 29 });
              const runCfg = { n: 4, runningIdx: 1, run: true };
              rig.tick(50, runCfg, false);
              let behind = false;
              for (let i = 0; i < 300; i++) {
                rig.tick(50, runCfg, false);
                if (rig.mascot.info().back) { behind = true; break; }
              }
              rig.mascot.event(kind, 'a1');
              const idleCfg = { n: 4, run: false };
              let backDuring = false;
              for (let i = 0; i < 40; i++) {
                rig.tick(50, idleCfg, false);
                const inf = rig.mascot.info();
                // Allow up to 400 ms glide from behind a pillar to the front.
                if (i >= 8 && inf.act === kind && inf.back) backDuring = true;
              }
              out[kind] = { behind, backDuring, after: rig.mascot.info().act };
            }
            return out;
            """)
        for kind in ("done", "failed"):
            self.assertTrue(res[kind]["behind"])
            self.assertFalse(res[kind]["backDuring"])
            self.assertNotEqual(kind, res[kind]["after"])

    def test_ac13_sneeze_single_cloud_duration(self) -> None:
        res = self._sim(r"""
            const rig = makeRig({ seed: 31 });
            const cfg = { n: 4 };
            rig.tick(50, cfg, false);
            rig.mascot.play('sneeze');
            let maxClouds = 0, appearedAt = null, goneAt = null;
            for (let i = 0; i < 120; i++) {
              rig.tick(50, cfg, false);
              const c = rig.mascot.info().clouds;
              if (c > maxClouds) maxClouds = c;
              if (appearedAt === null && c === 1) appearedAt = rig.getT();
              if (appearedAt !== null && goneAt === null && c === 0) goneAt = rig.getT();
            }
            return { maxClouds, life: goneAt - appearedAt };
            """)
        self.assertEqual(1, res["maxClouds"])
        self.assertGreaterEqual(res["life"], 3550)
        self.assertLessEqual(res["life"], 3700)

    def test_ac14_ac15_endermen_spawn_cap_timing_and_single_draw(self) -> None:
        res = self._sim(r"""
            const out = {};
            for (const n of [1, 4, 8]) {
              const times = [];
              let maxSeen = 0;
              for (let s = 0; s < 200; s++) {
                const counter = { n: 0 };
                const en = window.OuterIslandsEndermen.create({ R: () => {}, rng: makeRng(1000 * n + s) });
                const layout = window.OuterIslandsScene.layoutPillars(makeAccs(n), 0);
                const env = { layout, pointer: null };
                let t = 0;
                for (let step = 0; step < 10000; step++) {
                  t += 100;
                  en.step(t, 100, env, 160);
                  if (en.list().length > maxSeen) maxSeen = en.list().length;
                  if (en.list().length === 5) { times.push(t / 1000); break; }
                }
              }
              const mean = times.reduce((a, b) => a + b, 0) / times.length;
              out[n] = { mean, maxSeen, reached: times.length };
            }
            // Verify one scheduling draw per arrival and zero while full (5 present).
            const counter = { n: 0 };
            const baseRng = makeRng(55);
            const en = window.OuterIslandsEndermen.create({
              R: () => {},
              rng: () => { counter.n++; return baseRng(); },
            });
            const layout = window.OuterIslandsScene.layoutPillars(makeAccs(4), 0);
            const env = { layout, pointer: null };
            en.step(100, 100, env, 160);
            const drawsAfterFirstSchedule = counter.n;
            for (let t = 200; t <= 10000; t += 100) en.step(t, 100, env, 160);
            const drawsWhileWaiting = counter.n - drawsAfterFirstSchedule;
            while (en.list().length < 5) en.spawn(160);
            // Silence ambient idle dust so only arrival-scheduling rng draws can fire.
            for (const e of en.list()) e.dust = Infinity;
            const cFull = counter.n;
            for (let t = 10100; t <= 20000; t += 100) en.step(t, 100, env, 160);
            return { out, drawsAfterFirstSchedule, drawsWhileWaiting, fullDraws: counter.n - cFull };
            """)
        for n in ("1", "4", "8"):
            self.assertEqual(5, res["out"][n]["maxSeen"])
            self.assertEqual(200, res["out"][n]["reached"])
            self.assertGreaterEqual(res["out"][n]["mean"], 270)
            self.assertLessEqual(res["out"][n]["mean"], 330)
        self.assertEqual(1, res["drawsAfterFirstSchedule"])
        self.assertEqual(0, res["drawsWhileWaiting"])
        self.assertEqual(0, res["fullDraws"])

    def test_ac16_enderman_standing_spots_spacing(self) -> None:
        res = self._sim(r"""
            let minPillar = 999, minPair = 999, failures = 0;
            for (let n = 1; n <= 8; n++) {
              const layout = window.OuterIslandsScene.layoutPillars(makeAccs(n), 0);
              for (let s = 0; s < 30; s++) {
                const en = window.OuterIslandsEndermen.create({ R: () => {}, rng: makeRng(n * 100 + s) });
                en.step(100, 100, { layout, pointer: null }, 160);
                for (let k = 0; k < 5; k++) {
                  const e = en.spawn(160);
                  if (!e) failures++;
                }
                const list = en.list();
                for (let i = 0; i < list.length; i++) {
                  const a = list[i].st === 'hop' ? list[i].to : list[i].home;
                  for (const p of layout.items) minPillar = Math.min(minPillar, Math.abs(p.x - a));
                  for (let j = i + 1; j < list.length; j++) {
                    const b = list[j].st === 'hop' ? list[j].to : list[j].home;
                    minPair = Math.min(minPair, Math.abs(a - b));
                  }
                }
              }
            }
            return { minPillar, minPair, failures };
            """)
        self.assertEqual(0, res["failures"])
        self.assertGreaterEqual(res["minPillar"], 14)
        self.assertGreaterEqual(res["minPair"], 21)

    def test_ac17_ac18_ac19_hunt_sequence_queue_and_no_dodge_spot(self) -> None:
        res = self._sim(r"""
            // AC17: full hunt stage sequence
            const rig = makeRig({ seed: 3 });
            const cfg = { n: 4 };
            rig.tick(50, cfg, false);
            const e1 = rig.endermen.spawn(rig.mascot.info().x);
            for (let i = 0; i < 6; i++) rig.tick(50, cfg, false);
            e1.marked = true;
            const stages = [];
            for (let i = 0; i < 400; i++) {
              rig.tick(50, cfg, false);
              const a = rig.mascot.info().act;
              if (stages[stages.length - 1] !== a) stages.push(a);
              if (i > 10 && a === 'rest' && rig.mascot.info().endermen === 0) break;
            }
            const endCount = rig.mascot.info().endermen;

            // AC18: two clicked Endermen hunted in turn
            const rig2 = makeRig({ seed: 5 });
            rig2.tick(50, cfg, false);
            const ea = rig2.endermen.spawn(rig2.mascot.info().x);
            const eb = rig2.endermen.spawn(rig2.mascot.info().x);
            for (let i = 0; i < 6; i++) rig2.tick(50, cfg, false);
            ea.marked = true;
            eb.marked = true;
            let laughs = 0, prev2 = '';
            for (let i = 0; i < 900; i++) {
              rig2.tick(50, cfg, false);
              const a = rig2.mascot.info().act;
              if (a === 'hunt-laugh' && prev2 !== 'hunt-laugh') laughs++;
              prev2 = a;
              if (rig2.mascot.info().endermen === 0 && a === 'rest') break;
            }

            // AC19: no free spot to dodge -> still ends hunt
            const rig3 = makeRig({ seed: 9 });
            const cfg3 = { n: 4 };
            rig3.tick(50, cfg3, false);
            const prey = rig3.endermen.spawn(rig3.mascot.info().x);
            for (let i = 0; i < 6; i++) rig3.tick(50, cfg3, false);
            rig3.endermen.flee = () => false;
            prey.marked = true;
            let ended3 = false;
            for (let i = 0; i < 400; i++) {
              rig3.tick(50, cfg3, false);
              if (i > 10 && !rig3.mascot.info().act.startsWith('hunt-')) { ended3 = true; break; }
            }
            return { stages, endCount, laughs, remaining2: rig2.mascot.info().endermen, ended3 };
            """)
        stages = res["stages"]
        self.assertEqual(0, res["endCount"])
        self.assertEqual(
            ["hunt-alert", "hunt-chase", "hunt-breath"],
            [s for s in stages if s.startswith("hunt-")][:3],
        )
        self.assertEqual(["hunt-watch", "hunt-laugh"], stages[-3:-1])
        self.assertEqual("rest", stages[-1])
        lost_count = stages.count("hunt-lost")
        self.assertIn(lost_count, (1, 2))
        self.assertEqual(2, res["laughs"])
        self.assertEqual(0, res["remaining2"])
        self.assertTrue(res["ended3"])

    def test_ac20_ac21_hunt_interrupts_coffee_and_beam_tether(self) -> None:
        res = self._sim(r"""
            function startActiveHunt(rig, cfg) {
              rig.tick(50, cfg, false);
              const e = rig.endermen.spawn(rig.mascot.info().x);
              for (let i = 0; i < 6; i++) rig.tick(50, cfg, false);
              e.marked = true;
              for (let i = 0; i < 40; i++) {
                rig.tick(50, cfg, false);
                if (rig.mascot.info().act === 'hunt-chase' || rig.mascot.info().act === 'hunt-breath') break;
              }
              return e;
            }
            // Done event interrupts hunt and plays event
            const rDone = makeRig({ seed: 2 });
            const runCfg = { n: 4, runningIdx: 0, run: true, selected: 'a0' };
            for (let i = 0; i < 40; i++) rDone.tick(50, runCfg, false);
            startActiveHunt(rDone, runCfg);
            const beamInHunt = rDone.mascot.info().beam;
            rDone.mascot.event('done', 'a0');
            rDone.tick(50, { n: 4, run: false, selected: 'a0' }, false);
            const doneAct = rDone.mascot.info().act;
            for (let i = 0; i < 8; i++) rDone.tick(50, { n: 4, run: false, selected: 'a0' }, false);
            const doneEndermen = rDone.mascot.info().endermen;

            // Failed event interrupts hunt
            const rFail = makeRig({ seed: 2 });
            for (let i = 0; i < 40; i++) rFail.tick(50, runCfg, false);
            startActiveHunt(rFail, runCfg);
            rFail.mascot.event('failed', 'a0');
            rFail.tick(50, { n: 4, run: false, selected: 'a0' }, false);
            const failAct = rFail.mascot.info().act;

            // Selection change interrupts hunt
            const rSel = makeRig({ seed: 2 });
            startActiveHunt(rSel, { n: 4, selected: 'a0' });
            rSel.tick(50, { n: 4, selected: 'a2' }, false);
            const selAct = rSel.mascot.info().act;

            // Run start interrupts hunt
            const rRun = makeRig({ seed: 2 });
            startActiveHunt(rRun, { n: 4, selected: 'a0' });
            rRun.tick(50, { n: 4, runningIdx: 1, run: true, selected: 'a1' }, false);
            const runAct = rRun.mascot.info().act;

            // Coffee break starting during hunt lets hunt finish, then sleeps
            const rCof = makeRig({ seed: 2 });
            startActiveHunt(rCof, { n: 4, selected: 'a0' });
            rCof.tick(50, { n: 4, selected: 'a0', coffee: true }, false);
            const cofDuring = rCof.mascot.info().act;
            let cofAfter = '';
            for (let i = 0; i < 400; i++) {
              rCof.tick(50, { n: 4, selected: 'a0', coffee: true }, false);
              if (rCof.mascot.info().act === 'sleep') { cofAfter = 'sleep'; break; }
            }

            // Click during coffee break hunts, then sleeps
            const rCof2 = makeRig({ seed: 2 });
            for (let i = 0; i < 80; i++) rCof2.tick(100, { n: 4, selected: 'a0', coffee: true }, false);
            const eC = rCof2.endermen.spawn(rCof2.mascot.info().x);
            for (let i = 0; i < 6; i++) rCof2.tick(50, { n: 4, selected: 'a0', coffee: true }, false);
            eC.marked = true;
            let sawHuntInCoffee = false, sleptAfterCoffeeHunt = false;
            for (let i = 0; i < 400; i++) {
              rCof2.tick(50, { n: 4, selected: 'a0', coffee: true }, false);
              const a = rCof2.mascot.info().act;
              if (a.startsWith('hunt-')) sawHuntInCoffee = true;
              if (sawHuntInCoffee && a === 'sleep') { sleptAfterCoffeeHunt = true; break; }
            }

            // AC21: no tether leak on next far run after interrupted hunt
            const rTeth = makeRig({ seed: 2 });
            const cfg8_0 = { n: 8, runningIdx: 0, run: true, selected: 'a0' };
            for (let i = 0; i < 40; i++) rTeth.tick(50, cfg8_0, false);
            startActiveHunt(rTeth, cfg8_0);
            rTeth.mascot.event('done', 'a0');
            for (let i = 0; i < 60; i++) rTeth.tick(50, { n: 8, run: false, selected: 'a0' }, false);
            // Now start run on far pillar a7
            rTeth.tick(50, { n: 8, runningIdx: 7, run: true, selected: 'a7' }, false);
            const farBeam = rTeth.mascot.info().beam;

            return {
              beamInHunt, doneAct, doneEndermen, failAct, selAct, runAct,
              cofDuring, cofAfter, sawHuntInCoffee, sleptAfterCoffeeHunt, farBeam,
            };
            """)
        self.assertGreater(res["beamInHunt"], 0.5)
        self.assertEqual("done", res["doneAct"])
        self.assertEqual(0, res["doneEndermen"])
        self.assertEqual("failed", res["failAct"])
        self.assertFalse(res["selAct"].startswith("hunt-"))
        self.assertFalse(res["runAct"].startswith("hunt-"))
        self.assertTrue(res["cofDuring"].startswith("hunt-"))
        self.assertEqual("sleep", res["cofAfter"])
        self.assertTrue(res["sawHuntInCoffee"])
        self.assertTrue(res["sleptAfterCoffeeHunt"])
        self.assertEqual(0, res["farBeam"])

    def test_ac22_g1_ten_minute_gap_clamped_and_event_beam_draws(self) -> None:
        res = self._sim(r"""
            const rig = makeRig({ seed: 17 });
            const cfg = { n: 4 };
            rig.tick(50, cfg, false);
            for (let i = 0; i < 5; i++) rig.endermen.spawn(rig.mascot.info().x);
            for (let i = 0; i < 6; i++) rig.tick(50, cfg, false);
            rig.mascot.play('sneeze');
            for (let i = 0; i < 30; i++) rig.tick(50, cfg, false);
            const before = { endermen: rig.mascot.info().endermen, clouds: rig.mascot.info().clouds, act: rig.mascot.info().act };
            // 10 minute gap (600,000 ms)
            rig.tick(600000, cfg, false);
            const after = { endermen: rig.mascot.info().endermen, clouds: rig.mascot.info().clouds, act: rig.mascot.info().act };

            // Event beam must still draw after the gap (check using a real R callback)!
            let beamRects = 0;
            const drawRig = window.OuterIslandsMascot.create({
              R: (g, k, x, y, w, h) => { if (g.counting) g.count++; },
              GL: window.EndSprites.GL,
              glow: () => {},
              sprite: () => ({ width: 26, height: 20, mask: makeMask() }),
              hs: window.EndSprites.hs,
              endermen: window.OuterIslandsEndermen.create({ R: () => {}, rng: makeRng(77) }),
              rng: makeRng(17),
            });
            const gCount = {
              counting: true, count: 0, globalAlpha: 1, fillStyle: '',
              imageSmoothingEnabled: false,
              save() {}, restore() {}, translate() {}, rotate() {}, scale() {}, drawImage() {},
            };
            let tt = 0;
            const accs4 = makeAccs(4, 0);
            const layout4 = window.OuterIslandsScene.layoutPillars(accs4, 0);
            const mkEnv = (run) => ({
              layout: layout4,
              placement: window.OuterIslandsScene.computeDragonPlacement(accs4, 0, 'a0', run, false),
              run, coffee: false, reduced: false, pointer: null,
              crystalY: (p) => 152 - p.h - 12,
            });
            for (let i = 0; i < 40; i++) { tt += 50; drawRig.step(tt, mkEnv(true)); }
            // 10 minute gap before events
            tt += 600000;
            drawRig.step(tt, mkEnv(true));
            const drawn = {};
            for (const kind of ['done', 'failed']) {
              tt += 50; drawRig.step(tt, mkEnv(true));
              drawRig.event(kind, 'a0');
              tt += 50; drawRig.step(tt, mkEnv(false));
              gCount.count = 0;
              drawRig.draw(gCount, tt, false);
              drawn[kind] = gCount.count;
            }
            return { before, after, drawn };
            """)
        self.assertEqual(5, res["before"]["endermen"])
        self.assertEqual(5, res["after"]["endermen"])
        self.assertEqual(1, res["before"]["clouds"])
        self.assertEqual(1, res["after"]["clouds"])
        self.assertEqual("sneeze", res["after"]["act"])
        self.assertGreater(res["drawn"]["done"], 0)
        self.assertGreater(res["drawn"]["failed"], 0)

    def test_ac23_g2_layout_change_relocates_clears_and_ends_every_hunt_stage(
        self,
    ) -> None:
        res = self._sim(r"""
            // Relocate on layout change
            const rig = makeRig({ seed: 41 });
            rig.tick(50, { n: 4 }, false);
            for (let i = 0; i < 5; i++) rig.endermen.spawn(rig.mascot.info().x);
            for (let i = 0; i < 10; i++) rig.tick(50, { n: 4 }, false);
            for (let i = 0; i < 10; i++) rig.tick(50, { n: 8 }, false);
            const layout8 = window.OuterIslandsScene.layoutPillars(makeAccs(8), 0);
            let minPillar = 999;
            for (const e of rig.endermen.list()) {
              if (e.st === 'out') continue;
              const spot = e.st === 'hop' ? e.to : e.home;
              for (const p of layout8.items) minPillar = Math.min(minPillar, Math.abs(p.x - spot));
            }
            // Zero accounts clears all Endermen
            rig.tick(50, { n: 0 }, false);
            const zeroCount = rig.endermen.list().length;

            // Layout change (forcing removal or relocation) in EVERY hunt stage ends the hunt
            const stagesToTest = ['hunt-alert', 'hunt-chase', 'hunt-breath', 'hunt-lost', 'hunt-watch', 'hunt-laugh'];
            const stuckStages = [];
            for (const target of stagesToTest) {
              const r = makeRig({ seed: 43 });
              r.tick(50, { n: 4 }, false);
              const e = r.endermen.spawn(r.mascot.info().x);
              for (let i = 0; i < 6; i++) r.tick(50, { n: 4 }, false);
              e.marked = true;
              let reached = false;
              for (let i = 0; i < 400; i++) {
                r.tick(50, { n: 4 }, false);
                if (r.mascot.info().act === target) { reached = true; break; }
              }
              if (!reached) { stuckStages.push(target + ':unreached'); continue; }
              // Shift accounts to 0 (clears prey) — must exit hunt immediately.
              r.tick(50, { n: 0 }, false);
              if (r.mascot.info().act.startsWith('hunt-')) stuckStages.push(target + ':still-' + r.mascot.info().act);
            }
            return { minPillar, zeroCount, stuckStages };
            """)
        self.assertGreaterEqual(res["minPillar"], 14)
        self.assertEqual(0, res["zeroCount"])
        self.assertEqual([], res["stuckStages"])

    def test_ac24_mr3_rotated_dragon_never_overlaps_crystals(self) -> None:
        res = self._sim(r"""
            const overlaps = [];
            const badNums = [];
            for (let n = 0; n <= 8; n++) {
              const rig = makeRig({ seed: 100 + n });
              const sel = n ? 'a' + Math.min(n - 1, Math.floor(n / 2)) : null;
              const cfgs = [
                { n, selected: sel, run: false, coffee: false },
                { n, selected: sel, runningIdx: n ? Math.min(n - 1, Math.floor(n / 2)) : undefined, run: n > 0, coffee: false },
                { n, selected: sel, run: false, coffee: true },
              ];
              for (const cfg of cfgs) {
                const layout = window.OuterIslandsScene.layoutPillars(makeAccs(n, cfg.runningIdx), 0);
                for (let step = 0; step < 180; step++) {
                  if (step === 20) rig.mascot.play('roll');
                  if (step === 50 && n > 0) rig.mascot.event('done', sel);
                  if (step === 90) rig.mascot.poke(rig.mascot.info().x, rig.mascot.info().y + 10);
                  if (step === 110) rig.mascot.play('hop');
                  if (step === 135) rig.mascot.play('chase');
                  if (step === 160) rig.mascot.play('startle');
                  rig.tick(50, cfg, true);
                  const inf = rig.mascot.info();
                  if (![inf.x, inf.y, inf.zoom, inf.beam, inf.link].every(Number.isFinite)) {
                    badNums.push({ n, inf });
                    break;
                  }
                  if (inf.back) continue;
                  const w = 26 * inf.zoom, h = 20 * inf.zoom;
                  const effW = (inf.rot & 1) ? h : w;
                  const effH = (inf.rot & 1) ? w : h;
                  const cy = Math.round(inf.y) + h / 2;
                  const top = cy - effH / 2;
                  const left = inf.x - effW / 2, right = inf.x + effW / 2;
                  for (const p of layout.items) {
                    const cBottom = 152 - p.h - 12 + 2 + 7;
                    if (right > p.x - 6 && left < p.x + 6 && top < cBottom) {
                      overlaps.push({ n, pIdx: layout.items.indexOf(p), act: inf.act, rot: inf.rot, top, cBottom });
                      break;
                    }
                  }
                  if (overlaps.length > 5) break;
                }
              }
            }
            return { overlaps, badNums };
            """)
        self.assertEqual([], res["badNums"])
        self.assertEqual([], res["overlaps"])

    # ---- Phase 3: Real DOM, pointer, clicks, crystal hitboxes ----
    def _click_scene(self, sx: float, sy: float) -> None:
        rect = self.driver.execute_script(
            "const r = document.getElementById('main_scene').getBoundingClientRect();"
            "return { left: r.left, top: r.top, width: r.width, height: r.height };"
        )
        cx = int(round(rect["left"] + rect["width"] * sx / 320.0))
        cy = int(round(rect["top"] + rect["height"] * sy / 400.0))
        el = self.driver.find_element("id", "main_scene")
        # Move relative to #main_scene center.
        ox = int(round(cx - (rect["left"] + rect["width"] / 2.0)))
        oy = int(round(cy - (rect["top"] + rect["height"] / 2.0)))
        ActionChains(self.driver).move_to_element_with_offset(
            el, ox, oy
        ).click().perform()

    def _move_scene(self, sx: float, sy: float) -> None:
        rect = self.driver.execute_script(
            "const r = document.getElementById('main_scene').getBoundingClientRect();"
            "return { left: r.left, top: r.top, width: r.width, height: r.height };"
        )
        el = self.driver.find_element("id", "main_scene")
        ox = int(round(rect["width"] * sx / 320.0 - rect["width"] / 2.0))
        oy = int(round(rect["height"] * sy / 400.0 - rect["height"] / 2.0))
        ActionChains(self.driver).move_to_element_with_offset(el, ox, oy).perform()

    def test_ac25_ac26_real_click_dragon_and_enderman(self) -> None:
        load_page(self.driver, "index.html", width=624, height=801, wait_s=0.7)
        self.driver.execute_script("window.__arApiCalls = [];")
        inf = self.driver.execute_script("return sceneInstance.mascot.info();")
        self._click_scene(inf["x"], inf["y"] + 12 * inf["zoom"])
        time.sleep(0.1)
        after = self.driver.execute_script(
            "return { act: sceneInstance.mascot.info().act, calls: window.__arApiCalls.length };"
        )
        self.assertIn(after["act"], ("hop", "happy", "spin"))
        self.assertEqual(0, after["calls"])

        # AC26: click an Enderman (and also with dragon behind pillars)
        ex = self.driver.execute_script(
            "window.__arApiCalls = [];"
            "sceneInstance.mascot.play('enderman');"
            "sceneInstance.renderOnce(performance.now());"
            "return sceneInstance.mascot.info().endermen;"
        )
        self.assertEqual(1, ex)
        # Find where the Enderman is by probing hit/at via DOM coordinates
        pos = self.driver.execute_script(
            "for (let x = 24; x <= 296; x += 2) {"
            "  if (sceneInstance.mascot.hit(x, 140) && Math.abs(x - sceneInstance.mascot.info().x) > 30) return x;"
            "}"
            "return null;"
        )
        if pos is not None:
            self._click_scene(pos, 140)
            time.sleep(0.2)
            hunt = self.driver.execute_script(
                "return { act: sceneInstance.mascot.info().act, calls: window.__arApiCalls.length };"
            )
            self.assertTrue(
                hunt["act"].startswith("hunt-"), f"Expected hunt, got {hunt}"
            )
            self.assertEqual(0, hunt["calls"])

        # Also verify Enderman wins the click when the dragon is behind the pillars (back === true).
        behind_win = self._sim(r"""
            const rig = makeRig({ seed: 12 });
            const cfg = { n: 4, runningIdx: 1, run: true, selected: 'a1' };
            let backPos = null;
            for (let i = 0; i < 200; i++) {
              rig.tick(50, cfg, true);
              if (rig.mascot.info().back) { backPos = rig.mascot.info(); break; }
            }
            const e = rig.endermen.spawn(300);
            for (let i = 0; i < 6; i++) rig.tick(50, cfg, true);
            // Force overlap by moving dragon behind and clicking where the Enderman stands.
            e.x = e.home = backPos ? backPos.x : e.x;
            rig.tick(50, cfg, true);
            rig.mascot.poke(e.x, 140);
            return { back: rig.mascot.info().back, marked: e.marked };
            """)
        self.assertTrue(behind_win["marked"])

    def test_ac27_ac28_cursor_and_click_routing(self) -> None:
        # Empty state overlay: no hand cursor
        preload = "window.__arTestApiOverrides = { list_accounts: () => [] };"
        load_page(self.driver, "index.html", preload_js=preload, width=624, height=801)
        time.sleep(0.2)
        self._move_scene(160, 130)
        hot_empty = self.driver.execute_script(
            "return document.getElementById('main_scene').classList.contains('hot');"
        )
        self.assertFalse(hot_empty)

        # Normal page: hand over dragon only, gone on leave and when dragon flies off
        load_page(self.driver, "index.html", width=624, height=801, wait_s=0.7)
        inf = self.driver.execute_script("return sceneInstance.mascot.info();")
        self._move_scene(inf["x"], inf["y"] + 12 * inf["zoom"])
        hot_on = self.driver.execute_script(
            "return document.getElementById('main_scene').classList.contains('hot');"
        )
        self.assertTrue(hot_on)

        # Clear when dragon flies away under still mouse
        self.driver.execute_script(
            "sceneInstance.mascot.play('wander');"
            "for (let i = 0; i < 40; i++) sceneInstance.renderOnce(performance.now() + i * 50);"
        )
        hot_after_move = self.driver.execute_script(
            "return document.getElementById('main_scene').classList.contains('hot');"
        )
        self.assertFalse(hot_after_move)

        # Leave clears .hot
        inf2 = self.driver.execute_script("return sceneInstance.mascot.info();")
        self._move_scene(inf2["x"], inf2["y"] + 12 * inf2["zoom"])
        self.driver.execute_script(
            "document.getElementById('main_scene').dispatchEvent(new Event('pointerleave'));"
        )
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('main_scene').classList.contains('hot');"
            )
        )

        # Opening modal clears .hot and blocks clicks
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.1)
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('main_scene').classList.contains('hot');"
            )
        )
        self.driver.execute_script("close_settings_modal();")

        # Clicks on log/switches/portals/points never trigger dragon reaction
        self.driver.execute_script("sceneInstance.setState({ selected: 'acc1' });")
        for sel in ("#log_area", "#dailyOnlyToggle", "#points_btn"):
            self.driver.execute_script(f"document.querySelector('{sel}').click();")
        act = self.driver.execute_script("return sceneInstance.mascot.info().act;")
        self.assertNotIn(act, ("hop", "happy", "spin", "dizzy"))

    def test_ac29_fast_clicks_dizzy_sulk_and_user_select(self) -> None:
        load_page(self.driver, "index.html", width=624, height=801, wait_s=0.7)
        inf = self.driver.execute_script("return sceneInstance.mascot.info();")
        rect = self.driver.execute_script(
            "const r = document.getElementById('main_scene').getBoundingClientRect();"
            "return { left: r.left, top: r.top, width: r.width, height: r.height };"
        )
        el = self.driver.find_element("id", "main_scene")
        ox = int(round(rect["width"] * inf["x"] / 320.0 - rect["width"] / 2.0))
        oy = int(
            round(
                rect["height"] * (inf["y"] + 12 * inf["zoom"]) / 400.0
                - rect["height"] / 2.0
            )
        )
        chain = ActionChains(self.driver).move_to_element_with_offset(el, ox, oy)
        for _ in range(5):
            chain.click()
        chain.perform()
        res = self.driver.execute_script(
            "return {"
            "  act: sceneInstance.mascot.info().act,"
            "  sel: String(window.getSelection()),"
            "  winSel: getComputedStyle(document.getElementById('main_scene')).userSelect,"
            "  logSel: getComputedStyle(document.getElementById('log_area')).userSelect,"
            "};"
        )
        self.assertEqual("dizzy", res["act"])
        self.assertEqual("", res["sel"])
        self.assertEqual("none", res["winSel"])
        self.assertEqual("text", res["logSel"])
        # Verify dizzy transitions to sulk in idle mode.
        sulk_after = self.driver.execute_script(
            "const t0 = performance.now();"
            "for (let i = 1; i <= 45; i++) sceneInstance.renderOnce(t0 + i * 50);"
            "return sceneInstance.mascot.info().act;"
        )
        self.assertEqual("sulk", sulk_after)

    def test_ac30_click_during_run_reacts_and_keeps_run_state(self) -> None:
        load_page(self.driver, "index.html", width=624, height=801, wait_s=0.7)
        self.driver.execute_script(
            "singleRunActive = true;"
            "update_account_run_state('acc1', 'running', 0.3);"
            "sceneInstance.mascot.play('perch');"
            "for (let i = 0; i < 20; i++) sceneInstance.renderOnce(performance.now() + i * 60);"
        )
        inf = self.driver.execute_script("return sceneInstance.mascot.info();")
        self._click_scene(inf["x"], inf["y"] + 12 * inf["zoom"])
        res = self.driver.execute_script(
            "return { act: sceneInstance.mascot.info().act, mode: sceneInstance.mascot.info().mode, run: singleRunActive };"
        )
        self.assertIn(res["act"], ("hop", "happy", "spin"))
        self.assertEqual("run", res["mode"])
        self.assertTrue(res["run"])

    def test_ac31_reduced_motion_click_happy_then_back_no_loop(self) -> None:
        drv, prof = create_driver(reduced_motion=True)
        try:
            load_page(drv, "index.html", width=624, height=801)
            time.sleep(0.1)
            c0 = drv.execute_script("return sceneInstance.getRenderCount();")
            img0 = drv.execute_script(
                "return document.getElementById('scene_canvas').toDataURL();"
            )
            inf = drv.execute_script("return sceneInstance.mascot.info();")
            drv.execute_script(
                "sceneInstance.pokeAt(arguments[0], arguments[1]);",
                inf["x"],
                inf["y"] + 10 * inf["zoom"],
            )
            c1 = drv.execute_script("return sceneInstance.getRenderCount();")
            img1 = drv.execute_script(
                "return document.getElementById('scene_canvas').toDataURL();"
            )
            time.sleep(1.4)
            c2 = drv.execute_script("return sceneInstance.getRenderCount();")
            img2 = drv.execute_script(
                "return document.getElementById('scene_canvas').toDataURL();"
            )
            self.assertEqual(c0 + 1, c1)
            self.assertEqual(c1 + 1, c2)
            self.assertNotEqual(img0, img1)
            self.assertEqual(img0, img2)
        finally:
            quit_driver(drv, prof)

    def test_ac32_crystal_only_switches_account_and_setup(self) -> None:
        preload = f"window.__arTestApiOverrides = {{ list_accounts: () => ({_accounts_js(4, setup_idx=2)}) }};"
        load_page(self.driver, "index.html", preload_js=preload, width=624, height=801)
        time.sleep(0.2)
        self.driver.execute_script("window.__arApiCalls = [];")
        p2 = self.driver.execute_script(
            "return OuterIslandsScene.layoutPillars(accountsCache, 0).items[1];"
        )
        # Clicking pillar body does NOT switch account
        self._click_scene(p2["x"], 140)
        # Clicking name label does NOT switch account
        self._click_scene(p2["x"], 166)
        time.sleep(0.1)
        calls_before = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'switch_account').length;"
        )
        self.assertEqual(0, calls_before)

        # Clicking crystal switches account
        self._click_scene(p2["x"], 152 - p2["h"] - 12)
        time.sleep(0.15)
        switched = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'switch_account').map(c => c.args[0]);"
        )
        self.assertEqual(["acc2"], switched)

        # Setup account crystal opens setup
        p3 = self.driver.execute_script(
            "return OuterIslandsScene.layoutPillars(accountsCache, 0).items[2];"
        )
        self.driver.execute_script("window.__arApiCalls = [];")
        self._click_scene(p3["x"], 152 - p3["h"] - 12)
        time.sleep(0.15)
        setup_calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'rerun_setup').map(c => c.args[0]);"
        )
        self.assertEqual(["acc3"], setup_calls)

    def test_ac33_crystal_buttons_geometry_labels_and_keyboard(self) -> None:
        sizes = [(416, 534), (499, 641), (624, 801)]
        for w, h in sizes:
            for n in range(1, 9):
                with self.subTest(size=f"{w}x{h}", n=n):
                    preload = f"window.__arTestApiOverrides = {{ list_accounts: () => ({_accounts_js(n)}) }};"
                    load_page(
                        self.driver,
                        "index.html",
                        preload_js=preload,
                        width=w,
                        height=h,
                        wait_s=0.1,
                    )
                    report = self.driver.execute_script(r"""
                        const win = document.getElementById('main_scene').getBoundingClientRect();
                        const layout = OuterIslandsScene.layoutPillars(accountsCache, 0);
                        const btns = Array.from(document.querySelectorAll('#pillars_layer .ac-pillar'));
                        const spans = Array.from(document.querySelectorAll('#pillars_layer .ac-pillar span'));
                        const issues = [];
                        const rects = btns.map(b => b.getBoundingClientRect());
                        if (btns.length !== layout.items.length) issues.push('btn-count');
                        if (spans.length !== layout.items.length) issues.push('span-count');
                        const expectedBottom = win.top + win.height * 0.4275 - win.width * 0.006;
                        for (let i = 0; i < layout.items.length; i++) {
                          const p = layout.items[i];
                          const r = rects[i];
                          const sr = spans[i].getBoundingClientRect();
                          if (r.width < 24 || r.height < 24) {
                            issues.push('too-small-' + i + ':' + r.width.toFixed(1) + 'x' + r.height.toFixed(1));
                          }
                          const cx = win.left + (p.x / 320) * win.width;
                          const cy = win.top + ((152 - p.h - 12) / 400) * win.height;
                          if (Math.abs((r.left + r.width / 2) - cx) > 1.0) issues.push('cx-' + i);
                          if (Math.abs((r.top + r.height / 2) - cy) > 1.0) issues.push('cy-' + i);
                          if (Math.abs(sr.bottom - expectedBottom) > 1.0) {
                            issues.push('label-y-' + i + ':' + (sr.bottom - expectedBottom).toFixed(2));
                          }
                          if (Math.abs((sr.left + sr.width / 2) - cx) > 1.0) issues.push('label-x-' + i);
                          for (let j = i + 1; j < rects.length; j++) {
                            const o = rects[j];
                            if (r.left < o.right && r.right > o.left && r.top < o.bottom && r.bottom > o.top) {
                              issues.push('overlap-' + i + '-' + j);
                            }
                          }
                        }
                        return issues;
                        """)
                    self.assertEqual([], report, f"Issues at {w}x{h} n={n}: {report}")
        # Keyboard Enter switches account
        load_page(self.driver, "index.html", width=624, height=801)
        self.driver.execute_script("window.__arApiCalls = [];")
        btn2 = self.driver.find_elements("css selector", "#pillars_layer .ac-pillar")[1]
        btn2.send_keys(Keys.ENTER)
        time.sleep(0.15)
        switches = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'switch_account').map(c => c.args[0]);"
        )
        self.assertEqual(["acc2"], switches)

    def test_ac35_daily_only_done_plays_done_event_once(self) -> None:
        load_page(self.driver, "index.html", width=624, height=801)
        res = self.driver.execute_script(r"""
            accountsCache = [{ id: 'acc1', label: 'One', first_setup_done: true, is_current: true, completed_today: false }];
            currentAccountId = 'acc1';
            sync_scene_state();
            update_account_run_state('acc1', 'running', null);
            let calls = 0;
            const orig = sceneInstance.mascot.event;
            sceneInstance.mascot.event = function (k, id) {
              if (k === 'done') calls++;
              return orig.apply(this, arguments);
            };
            update_account_run_state('acc1', 'done', null);
            const actAfter = sceneInstance.mascot.info().act;
            const completed = accountsCache[0].completed_today;
            // Sending done a second time must not fire again.
            update_account_run_state('acc1', 'done', null);
            sceneInstance.mascot.event = orig;
            return { calls, actAfter, completed };
            """)
        self.assertEqual(1, res["calls"])
        self.assertEqual("done", res["actAfter"])
        self.assertFalse(res["completed"])

    # ---- Phase 4: Frame cost ----
    def test_ac34_frame_time_with_five_endermen(self) -> None:
        load_page(self.driver, "index.html", width=624, height=801)
        res = self.driver.execute_script(r"""
            function measure() {
              const out = [];
              for (let i = 0; i < 25; i++) {
                const t0 = performance.now();
                sceneInstance.renderOnce(1000 + i * 60);
                out.push(performance.now() - t0);
              }
              out.sort((a, b) => a - b);
              return out[Math.floor(out.length / 2)];
            }
            const none = measure();
            for (let i = 0; i < 5; i++) sceneInstance.mascot.play('enderman');
            for (let i = 0; i < 6; i++) sceneInstance.renderOnce(2500 + i * 60);
            const five = measure();
            return { none, five, count: sceneInstance.mascot.info().endermen };
            """)
        self.assertEqual(5, res["count"])
        self.assertLess(res["five"], 16.0)
        self.assertLessEqual(res["five"] - res["none"], 2.0)

    def test_ac36_grounded_hop_chase_startle_heights(self) -> None:
        res = self._sim(r"""
            function roomAbove(layout, px, py, zoom) {
              let top = 84;
              const half = 13 * zoom;
              for (const p of layout.items) {
                if (Math.abs(p.x - px) < half + 8) {
                  top = Math.max(top, 152 - p.h - 12 + 2 + 7);
                }
              }
              return Math.max(0, py - top);
            }
            const out = {};
            for (const n of [1, 4, 8]) {
              out[n] = {};
              const layout = window.OuterIslandsScene.layoutPillars(makeAccs(n), 0);
              for (const [actName, ticks] of [['hop', 22], ['chase', 80], ['startle', 10]]) {
                const rig = makeRig({ seed: 200 + n });
                const cfg = { n, selected: 'a0', run: false };
                // Let the dragon settle on the island first.
                for (let i = 0; i < 40; i++) rig.tick(50, cfg, false);
                const base = rig.mascot.info();
                const room = roomAbove(layout, base.x, base.y, base.zoom);
                rig.mascot.play(actName);
                let minY = base.y;
                for (let i = 0; i < ticks; i++) {
                  rig.tick(50, cfg, false);
                  minY = Math.min(minY, rig.mascot.info().y);
                }
                out[n][actName] = { rise: base.y - minY, room, baseY: base.y };
              }
            }
            return out;
            """)
        for n in ("1", "4", "8"):
            hop = res[n]["hop"]
            self.assertGreaterEqual(
                hop["rise"],
                min(8, hop["room"]),
                f"n={n} hop rise too flat: {hop}",
            )
            for act_name in ("chase", "startle"):
                item = res[n][act_name]
                self.assertGreaterEqual(
                    item["rise"],
                    min(4, item["room"]),
                    f"n={n} {act_name} rise too flat: {item}",
                )

    def test_ac37_event_glides_from_behind_without_snap(self) -> None:
        res = self._sim(r"""
            const out = {};
            for (const kind of ['done', 'failed']) {
              const rig = makeRig({ seed: 29 });
              const runCfg = { n: 4, runningIdx: 1, run: true };
              rig.tick(50, runCfg, false);
              let startedBehind = false;
              let prevY = rig.mascot.info().y;
              for (let i = 0; i < 300; i++) {
                rig.tick(50, runCfg, false);
                const inf = rig.mascot.info();
                prevY = inf.y;
                // Wait until clearly behind a pillar (y well above FRONT_Y=121).
                if (inf.back && inf.y < 110) { startedBehind = true; break; }
              }
              rig.mascot.event(kind, 'a1');
              const idleCfg = { n: 4, run: false };
              let maxDeltaY = 0;
              let frontAtMs = null;
              let backAfterFront = false;
              for (let i = 1; i <= 20; i++) {
                rig.tick(50, idleCfg, false);
                const inf = rig.mascot.info();
                maxDeltaY = Math.max(maxDeltaY, Math.abs(inf.y - prevY));
                prevY = inf.y;
                if (frontAtMs === null && !inf.back) frontAtMs = i * 50;
                else if (frontAtMs !== null && inf.back) backAfterFront = true;
              }
              out[kind] = { startedBehind, maxDeltaY, frontAtMs, backAfterFront };
            }
            return out;
            """)
        for kind in ("done", "failed"):
            info = res[kind]
            self.assertTrue(info["startedBehind"], f"{kind}: never got behind")
            self.assertLessEqual(
                info["maxDeltaY"],
                8.0,
                f"{kind}: y snapped too fast: {info}",
            )
            self.assertIsNotNone(info["frontAtMs"], f"{kind}: never came to front")
            self.assertLessEqual(
                info["frontAtMs"],
                400,
                f"{kind}: took too long to come to front: {info}",
            )
            self.assertFalse(info["backAfterFront"], f"{kind}: went back behind")

    # ---- Fix round 1 (FR1-FR11) ----
    def test_af1_laugh_full_duration_and_ha_particles(self) -> None:
        res = self._sim(r"""
            const out = [];
            for (let seed = 1; seed <= 20; seed++) {
              const haPositions = new Set();
              const rng = makeRng(seed);
              const en = window.OuterIslandsEndermen.create({ R: () => {}, rng: makeRng(seed + 100) });
              const g = stubCtx();
              g.trackHa = false;
              let haBarsFrame = [];
              let prevHa = [];
              let haBirths = 0;
              const origMascot = window.OuterIslandsMascot.create({
                R: (ctx, k, x, y, w, h) => {
                  // Collect the leftmost vertical bar of each HA glyph drawn this frame.
                  if (ctx.trackHa && (k === '#fff6c9' || k === '#ff9fe0') && w === 1 && h === 5) {
                    const isSecondBar = haBarsFrame.some(
                      (b) => b.k === k && Math.abs(b.y - y) < 0.01 && Math.abs((x - b.x) - 2) < 0.01
                    );
                    if (!isSecondBar) haBarsFrame.push({ x, y, k });
                  }
                },
                GL: window.EndSprites.GL,
                glow: () => {},
                sprite: () => ({ width: 26, height: 20, mask: makeMask() }),
                hs: window.EndSprites.hs,
                endermen: en,
                rng,
              });
              let t = 0;
              const accs = makeAccs(4);
              const layout = window.OuterIslandsScene.layoutPillars(accs, 0);
              const mkEnv = () => ({
                layout,
                placement: window.OuterIslandsScene.computeDragonPlacement(accs, 0, 'a0', false, false),
                run: false, coffee: false, reduced: false, pointer: null,
                crystalY: (p) => 152 - p.h - 12,
              });
              t += 50; origMascot.step(t, mkEnv());
              const e = en.spawn(origMascot.info().x);
              for (let i = 0; i < 6; i++) { t += 50; origMascot.step(t, mkEnv()); }
              e.marked = true;
              let laughStart = null, laughEnd = null;
              for (let i = 0; i < 450; i++) {
                t += 50;
                origMascot.step(t, mkEnv());
                const act = origMascot.info().act;
                if (act === 'hunt-laugh') {
                  if (laughStart === null) laughStart = t;
                  haBarsFrame = [];
                  g.trackHa = true;
                  origMascot.draw(g, t, false);
                  g.trackHa = false;
                  // Count only genuine new HA births (not a single drifting particle).
                  for (const b of haBarsFrame) {
                    const matched = prevHa.some(
                      (p) => p.k === b.k && Math.abs(b.x - p.x) < 1.2 && Math.abs((p.y - b.y) - 0.6) < 0.8
                    );
                    if (!matched) haBirths++;
                  }
                  prevHa = haBarsFrame;
                } else if (laughStart !== null && laughEnd === null) {
                  laughEnd = t;
                  break;
                }
              }
              out.push({ seed, dur: laughEnd - laughStart, haBirths });
            }
            return out;
            """)
        self.assertEqual(20, len(res))
        for item in res:
            self.assertGreaterEqual(item["dur"], 2500, f"laugh cut short: {item}")
            self.assertLessEqual(item["dur"], 3100, f"laugh too long: {item}")
            self.assertGreaterEqual(
                item["haBirths"], 5, f"too few HA particles emitted: {item}"
            )

    def test_af2_relocated_enderman_never_stuck_in_panic(self) -> None:
        res = self._sim(r"""
            function findCollidingEnderman(n4, n5, en, dragonX) {
              const l5 = window.OuterIslandsScene.layoutPillars(makeAccs(n5), 0);
              for (let tries = 0; tries < 40; tries++) {
                const e = en.spawn(dragonX);
                if (!e) break;
                if (l5.items.some((p) => Math.abs(p.x - e.home) < 14)) return e;
              }
              return null;
            }
            // AF2a: relocated on 4 -> 5, clicked later -> full hunt (not aborted on frame 1).
            const rigA = makeRig({ seed: 10 });
            rigA.tick(50, { n: 4 }, false);
            const eA = findCollidingEnderman(4, 5, rigA.endermen, rigA.mascot.info().x);
            // Force exact collision with pillar 0 of n=5 if RNG missed.
            const l5 = window.OuterIslandsScene.layoutPillars(makeAccs(5), 0);
            const preyA = eA || rigA.endermen.spawn(rigA.mascot.info().x);
            preyA.x = preyA.home = l5.items[0].x;
            for (let i = 0; i < 6; i++) rigA.tick(50, { n: 4 }, false);
            for (let i = 0; i < 8; i++) rigA.tick(50, { n: 5 }, false);
            preyA.marked = true;
            let sawLaughA = false;
            for (let i = 0; i < 400; i++) {
              rigA.tick(50, { n: 5 }, false);
              if (rigA.mascot.info().act === 'hunt-laugh') sawLaughA = true;
            }
            const stuckA = rigA.endermen.list().some((e) => e.st === 'panic');

            // AF2b: queued marked Enderman relocated during active hunt -> stays queued and hunted.
            const rigB = makeRig({ seed: 12 });
            rigB.tick(50, { n: 4 }, false);
            const e1 = rigB.endermen.spawn(rigB.mascot.info().x);
            const e2 = rigB.endermen.spawn(rigB.mascot.info().x);
            e1.x = e1.home = 24;
            e2.x = e2.home = l5.items[2].x; // Collides with n=5 middle pillar.
            for (let i = 0; i < 6; i++) rigB.tick(50, { n: 4 }, false);
            e1.marked = true;
            e2.marked = true;
            rigB.tick(50, { n: 4 }, false); // e1 starts being hunted.
            for (let i = 0; i < 6; i++) rigB.tick(50, { n: 5 }, false);
            const e2AfterReloc = { st: e2.st, marked: e2.marked };
            let laughsB = 0, prevActB = '';
            for (let i = 0; i < 900; i++) {
              rigB.tick(50, { n: 5 }, false);
              const a = rigB.mascot.info().act;
              if (a === 'hunt-laugh' && prevActB !== 'hunt-laugh') laughsB++;
              prevActB = a;
            }

            // AF2c: 15 simulated minutes after relocation with no un-hunted Enderman stuck in panic.
            let panicAfter15m = 0;
            for (let i = 0; i < 9000; i++) {
              rigB.tick(100, { n: 5 }, false);
            }
            for (const e of rigB.endermen.list()) {
              if (e.st === 'panic' && !rigB.mascot.info().act.startsWith('hunt-')) panicAfter15m++;
            }
            return {
              sawLaughA, stuckA, e2AfterReloc, laughsB, panicAfter15m,
              e2Left: !rigB.endermen.list().includes(e2),
            };
            """)
        self.assertTrue(res["sawLaughA"], f"AF2a hunt aborted: {res}")
        self.assertFalse(res["stuckA"], f"AF2a stuck in panic: {res}")
        self.assertTrue(res["e2AfterReloc"]["marked"], f"AF2b dropped queue: {res}")
        self.assertEqual(2, res["laughsB"], f"AF2b queued prey not hunted: {res}")
        self.assertTrue(res["e2Left"], f"AF2b prey never left: {res}")
        self.assertEqual(0, res["panicAfter15m"], f"AF2c panic leak: {res}")

    def test_af3_interrupted_big_act_or_flight_reschedules(self) -> None:
        res = self._sim(r"""
            const BIG = new Set(['yawn', 'sneeze', 'chase', 'stretch']);
            const bigGaps = [];
            for (const actName of ['yawn', 'sneeze', 'chase', 'stretch']) {
              const rig = makeRig({ seed: 21 });
              const cfg = { n: 4 };
              for (let i = 0; i < 20; i++) rig.tick(50, cfg, false);
              rig.mascot.play(actName);
              rig.tick(50, cfg, false);
              const tStart = rig.getT();
              rig.mascot.poke(rig.mascot.info().x, rig.mascot.info().y + 12 * rig.mascot.info().zoom);
              let nextBigAt = null;
              for (let i = 0; i < 1600; i++) {
                if (i % 200 === 0) rig.mascot.stir();
                rig.tick(50, cfg, false);
                const a = rig.mascot.info().act;
                if (BIG.has(a)) { nextBigAt = rig.getT(); break; }
              }
              bigGaps.push({ actName, gap: nextBigAt === null ? null : nextBigAt - tStart });
            }
            // Hunt interrupting wander: next wander must be 40-70 s later.
            const rigW = makeRig({ seed: 22 });
            const cfgW = { n: 4 };
            for (let i = 0; i < 20; i++) rigW.tick(50, cfgW, false);
            rigW.mascot.play('wander');
            for (let i = 0; i < 10; i++) rigW.tick(50, cfgW, false);
            const tWander = rigW.getT();
            const eW = rigW.endermen.spawn(rigW.mascot.info().x);
            for (let i = 0; i < 6; i++) rigW.tick(50, cfgW, false);
            eW.marked = true;
            let nextWanderAt = null;
            for (let i = 0; i < 2000; i++) {
              if (i % 200 === 0) rigW.mascot.stir();
              rigW.tick(50, cfgW, false);
              if (rigW.getT() > tWander + 5000 && rigW.mascot.info().act === 'wander') {
                nextWanderAt = rigW.getT();
                break;
              }
            }
            // Hunt interrupting nod: dragon stays awake after hunt ends (no instant re-nod).
            const rigN = makeRig({ seed: 23 });
            const cfgN = { n: 4 };
            for (let i = 0; i < 700; i++) {
              rigN.tick(100, cfgN, false);
              if (rigN.mascot.info().act === 'nod') break;
            }
            const sawNod = rigN.mascot.info().act === 'nod';
            const eN = rigN.endermen.spawn(rigN.mascot.info().x);
            for (let i = 0; i < 6; i++) rigN.tick(50, cfgN, false);
            eN.marked = true;
            let instantRenod = false;
            let huntEnded = false;
            for (let i = 0; i < 400; i++) {
              rigN.tick(50, cfgN, false);
              const a = rigN.mascot.info().act;
              if (huntEnded && a === 'nod') { instantRenod = true; break; }
              if (i > 10 && !a.startsWith('hunt-') && !huntEnded) huntEnded = true;
            }
            // BF7b: big act cut short by account change or mode change reschedules 30-60 s later.
            const modeGaps = [];
            for (const actName of ['yawn', 'sneeze', 'chase', 'stretch']) {
              const rigM = makeRig({ seed: 24 });
              const cfg0 = { n: 4, selected: 'a0', run: false };
              for (let i = 0; i < 20; i++) rigM.tick(50, cfg0, false);
              rigM.mascot.play(actName);
              rigM.tick(50, cfg0, false);
              const tCut = rigM.getT();
              // Interrupt via target account change.
              const cfg1 = { n: 4, selected: 'a1', run: false };
              let nextBigAt = null;
              for (let i = 0; i < 1600; i++) {
                if (i % 200 === 0) rigM.mascot.stir();
                rigM.tick(50, cfg1, false);
                if (BIG.has(rigM.mascot.info().act)) { nextBigAt = rigM.getT(); break; }
              }
              modeGaps.push({ actName, gap: nextBigAt === null ? null : nextBigAt - tCut });
            }
            // EF3: pointer cuts a nod, a due big act or flight starts, click within 1.5 s startles.
            const startleBigGaps = [];
            for (const actName of ['yawn', 'sneeze', 'chase', 'stretch']) {
              const rigS = makeRig({ seed: 25 });
              const cfgS = { n: 4 };
              for (let i = 0; i < 700; i++) {
                rigS.tick(100, cfgS, false);
                if (rigS.mascot.info().act === 'nod') break;
              }
              const sawNodS = rigS.mascot.info().act === 'nod';
              rigS.mascot.stir();
              rigS.mascot.play(actName);
              // Advance 0.8 s (< 1.5 s window), then click to trigger startle.
              for (let i = 0; i < 16; i++) rigS.tick(50, cfgS, false);
              const tClick = rigS.getT();
              rigS.mascot.poke(rigS.mascot.info().x, rigS.mascot.info().y + 12 * rigS.mascot.info().zoom);
              rigS.tick(50, cfgS, false);
              const gotStartle = rigS.mascot.info().act === 'startle';
              let nextBigAt = null;
              for (let i = 0; i < 1600; i++) {
                if (i % 200 === 0) rigS.mascot.stir();
                rigS.tick(50, cfgS, false);
                if (BIG.has(rigS.mascot.info().act)) { nextBigAt = rigS.getT(); break; }
              }
              startleBigGaps.push({
                actName, sawNodS, gotStartle,
                gap: nextBigAt === null ? null : nextBigAt - tClick,
              });
            }
            const rigSW = makeRig({ seed: 26 });
            const cfgSW = { n: 4 };
            for (let i = 0; i < 700; i++) {
              rigSW.tick(100, cfgSW, false);
              if (rigSW.mascot.info().act === 'nod') break;
            }
            rigSW.mascot.stir();
            rigSW.mascot.play('wander');
            for (let i = 0; i < 16; i++) rigSW.tick(50, cfgSW, false);
            const tSW = rigSW.getT();
            rigSW.mascot.poke(rigSW.mascot.info().x, rigSW.mascot.info().y + 12 * rigSW.mascot.info().zoom);
            rigSW.tick(50, cfgSW, false);
            const startleWanderOk = rigSW.mascot.info().act === 'startle';
            let nextStartleWander = null;
            for (let i = 0; i < 2000; i++) {
              if (i % 200 === 0) rigSW.mascot.stir();
              rigSW.tick(50, cfgSW, false);
              if (rigSW.getT() > tSW + 5000 && rigSW.mascot.info().act === 'wander') {
                nextStartleWander = rigSW.getT();
                break;
              }
            }
            return {
              bigGaps,
              modeGaps,
              startleBigGaps,
              startleWanderOk,
              startleWanderGap: nextStartleWander === null ? null : nextStartleWander - tSW,
              wanderGap: nextWanderAt === null ? null : nextWanderAt - tWander,
              sawNod,
              instantRenod,
            };
            """)
        for item in res["bigGaps"]:
            self.assertIsNotNone(item["gap"], f"no next big act after {item}")
            self.assertGreaterEqual(item["gap"], 30000, f"too soon after click: {item}")
            self.assertLessEqual(item["gap"], 65000, f"too late after click: {item}")
        for item in res["modeGaps"]:
            self.assertIsNotNone(item["gap"], f"no next big act after switch {item}")
            self.assertGreaterEqual(
                item["gap"], 30000, f"too soon after account switch: {item}"
            )
            self.assertLessEqual(
                item["gap"], 65000, f"too late after account switch: {item}"
            )
        for item in res["startleBigGaps"]:
            self.assertTrue(item["sawNodS"], f"EF3 never nodded: {item}")
            self.assertTrue(item["gotStartle"], f"EF3 did not startle: {item}")
            self.assertIsNotNone(item["gap"], f"EF3 no next big act: {item}")
            self.assertGreaterEqual(
                item["gap"], 30000, f"EF3 too soon after startle: {item}"
            )
            self.assertLessEqual(
                item["gap"], 65000, f"EF3 too late after startle: {item}"
            )
        self.assertTrue(res["startleWanderOk"], "EF3 wander click did not startle")
        self.assertIsNotNone(
            res["startleWanderGap"], "EF3 no next wander after startle"
        )
        self.assertGreaterEqual(res["startleWanderGap"], 40000)
        self.assertLessEqual(res["startleWanderGap"], 75000)
        self.assertIsNotNone(res["wanderGap"])
        self.assertGreaterEqual(res["wanderGap"], 40000)
        self.assertLessEqual(res["wanderGap"], 75000)
        self.assertTrue(res["sawNod"])
        self.assertFalse(res["instantRenod"])

    def test_af4_beam_stays_on_flying_home_from_far_hunt(self) -> None:
        res = self._sim(r"""
            const bad = [];
            for (let seed = 1; seed <= 20; seed++) {
              const rig = makeRig({ seed });
              const runCfg = { n: 8, runningIdx: 0, run: true, selected: 'a0' };
              for (let i = 0; i < 40; i++) rig.tick(50, runCfg, false);
              const e = rig.endermen.spawn(290);
              e.x = e.home = 288;
              for (let i = 0; i < 6; i++) rig.tick(50, runCfg, false);
              e.marked = true;
              let maxOff = 0, curOff = 0, sawLaugh = false, sawReturn = false;
              for (let i = 0; i < 450; i++) {
                rig.tick(50, runCfg, false);
                const inf = rig.mascot.info();
                if (inf.act === 'hunt-laugh') sawLaugh = true;
                if (sawLaugh && !inf.act.startsWith('hunt-')) sawReturn = true;
                if (inf.beam < 0.2) curOff += 50; else curOff = 0;
                maxOff = Math.max(maxOff, curOff);
                if (sawReturn && Math.abs(inf.x - 45) < 40) break;
              }
              if (!sawLaugh || maxOff > 150) bad.push({ seed, sawLaugh, maxOff });
            }
            // Switching target immediately after a far hunt clears the tether immediately.
            const rigS = makeRig({ seed: 1 });
            const run0 = { n: 8, runningIdx: 0, run: true, selected: 'a0' };
            for (let i = 0; i < 40; i++) rigS.tick(50, run0, false);
            const eS = rigS.endermen.spawn(290);
            eS.x = eS.home = 288;
            for (let i = 0; i < 6; i++) rigS.tick(50, run0, false);
            eS.marked = true;
            for (let i = 0; i < 60; i++) rigS.tick(50, run0, false);
            // Switch to a2 (far from dragon at x~288), so tether must clear immediately.
            rigS.tick(50, { n: 8, runningIdx: 2, run: true, selected: 'a2' }, false);
            const switchBeam = rigS.mascot.info().beam;
            return { bad, switchBeam };
            """)
        self.assertEqual(
            [], res["bad"], f"Beam dropped during far hunt/return: {res['bad']}"
        )
        self.assertLess(res["switchBeam"], 0.99)

    def test_af5_run_big_act_pace_and_no_repeats(self) -> None:
        res = self._sim(r"""
            const BIG = new Set(['yawn', 'sneeze']);
            const SMALL = new Set(['look', 'tail', 'follow', 'snack']);
            const AIR = new Set(['snack', 'airnod', 'roll', 'shake']);
            const STRUCT = new Set(['orbit', 'hover', 'perch', 'arrive', 'rest']);
            const failures = [];
            for (let seed = 1; seed <= 10; seed++) {
              const rig = makeRig({ seed });
              const cfg = { n: 4, runningIdx: 1, run: true, pointer: { x: 180, y: 120 } };
              let prevState = '';
              let lastPlayed = '';
              let lastNonBig = '';
              let lastBigStart = null, lastSmall = '', lastBig = '', lastAir = '';
              let minBigGap = Infinity, maxBigGap = 0;
              let repSmall = 0, repBig = 0, repAir = 0, repAny = 0, repSmallAcrossBig = 0;
              const seen = new Set();
              // 1 simulated hour at 100 ms steps.
              for (let i = 0; i < 36000; i++) {
                rig.tick(100, cfg, false);
                const inf = rig.mascot.info();
                const a = inf.act;
                seen.add(a);
                if (a !== prevState) {
                  if (!STRUCT.has(a)) {
                    if (a === lastPlayed) repAny++;
                    lastPlayed = a;
                    if (!BIG.has(a)) {
                      if (a === lastNonBig) repSmallAcrossBig++;
                      lastNonBig = a;
                    }
                  }
                  if (BIG.has(a)) {
                    if (lastBigStart !== null) {
                      const gap = rig.getT() - lastBigStart;
                      minBigGap = Math.min(minBigGap, gap);
                      maxBigGap = Math.max(maxBigGap, gap);
                    }
                    if (a === lastBig) repBig++;
                    lastBig = a;
                    lastBigStart = rig.getT();
                  } else if (prevState === 'perch' && SMALL.has(a)) {
                    if (a === lastSmall) repSmall++;
                    lastSmall = a;
                  } else if (prevState === 'hover' && AIR.has(a)) {
                    if (a === lastAir) repAir++;
                    lastAir = a;
                  }
                  prevState = a;
                }
              }
              const missing = [
                'orbit', 'hover', 'perch', 'snack', 'airnod', 'roll',
                'shake', 'look', 'tail', 'yawn', 'sneeze', 'follow',
              ].filter((k) => !seen.has(k));
              if (
                minBigGap < 30000 || maxBigGap > 75000 ||
                repSmall || repBig || repAir || repAny || repSmallAcrossBig || missing.length
              ) {
                failures.push({
                  seed, minBigGap, maxBigGap, repSmall, repBig, repAir,
                  repAny, repSmallAcrossBig, missing,
                });
              }
            }
            return failures;
            """)
        self.assertEqual([], res, f"AF5 failures: {res}")

        # DF4: alternate 3 min idle and 3 min run (10 seeds, >= 40 run starts total).
        alt = self._sim(r"""
            const SKIP = new Set([
              'orbit', 'hover', 'perch', 'arrive', 'rest',
              'yawn', 'sneeze', 'chase', 'stretch',
              'wander', 'nod', 'sleep',
            ]);
            const repeats = [];
            let runStarts = 0;
            for (let seed = 1; seed <= 10; seed++) {
              const rig = makeRig({ seed });
              let prevState = '';
              let lastSmall = '';
              let prevRun = false;
              // 10 cycles of (3 min idle + 3 min run) at 100 ms steps = 60 min? Use 5 cycles = 30 min (50 run starts).
              for (let i = 0; i < 18000; i++) {
                const isRun = Math.floor(i / 1800) % 2 === 1;
                if (isRun && !prevRun) runStarts++;
                prevRun = isRun;
                const cfg = isRun
                  ? { n: 4, runningIdx: 1, run: true, pointer: { x: 180, y: 120 } }
                  : { n: 4, selected: 'a0', run: false, pointer: { x: 180, y: 120 } };
                rig.tick(100, cfg, false);
                const a = rig.mascot.info().act;
                if (a !== prevState) {
                  if (!SKIP.has(a) && !a.startsWith('hunt-')) {
                    if (a === lastSmall) repeats.push({ seed, t: rig.getT(), act: a, prevState });
                    lastSmall = a;
                  }
                  prevState = a;
                }
              }
            }
            return { runStarts, repeats: repeats.slice(0, 10), repeatCount: repeats.length };
            """)
        self.assertGreaterEqual(alt["runStarts"], 40)
        self.assertEqual(0, alt["repeatCount"], f"DF4 repeats: {alt}")

    def test_af6_pointer_activity_on_controls_keeps_dragon_awake(self) -> None:
        load_page(self.driver, "index.html", width=624, height=801, wait_s=0.6)
        res = self.driver.execute_script(r"""
            const pts = document.getElementById('points_btn');
            const log = document.getElementById('log_area');
            let t = performance.now() + 1000;
            let nodded = false;
            for (let i = 0; i < 900; i++) {
              t += 100;
              if (i % 10 === 0) {
                const target = (i / 10) % 2 === 0 ? pts : log;
                const r = target.getBoundingClientRect();
                target.dispatchEvent(new PointerEvent('pointermove', {
                  clientX: r.left + r.width / 2,
                  clientY: r.top + r.height / 2,
                  bubbles: true,
                }));
              }
              sceneInstance.renderOnce(t);
              const act = sceneInstance.mascot.info().act;
              if (act === 'nod' || act === 'sleep') { nodded = true; break; }
            }
            return { nodded, finalAct: sceneInstance.mascot.info().act };
            """)
        self.assertFalse(
            res["nodded"], f"Dragon nodded while mouse moved on controls: {res}"
        )

    def test_af7_far_done_and_failed_still_play(self) -> None:
        res = self._sim(r"""
            const out = {};
            for (const kind of ['done', 'failed']) {
              const rig = makeRig({ seed: 3 });
              // Settle dragon at pillar 8 (index 7).
              const idle8 = { n: 8, selected: 'a7', run: false };
              for (let i = 0; i < 40; i++) rig.tick(50, idle8, false);
              // Start pillar 1 (index 0) running and end it after 0.5 s while dragon is still far.
              const run0 = { n: 8, runningIdx: 0, run: true, selected: 'a0' };
              for (let i = 0; i < 10; i++) rig.tick(50, run0, false);
              const dist = Math.abs(rig.mascot.info().x - 45);
              rig.mascot.event(kind, 'a0');
              let firstAct = null;
              let maxBeam = 0;
              for (let i = 0; i < 9; i++) {
                rig.tick(50, { n: 8, run: false, selected: 'a0' }, false);
                const inf = rig.mascot.info();
                if (firstAct === null) firstAct = inf.act;
                maxBeam = Math.max(maxBeam, inf.beam);
              }
              out[kind] = { dist, act: firstAct, maxBeam };
            }
            return out;
            """)
        for kind in ("done", "failed"):
            self.assertGreater(res[kind]["dist"], 72)
            self.assertEqual(kind, res[kind]["act"])
            self.assertGreater(
                res[kind]["maxBeam"], 0.5, f"BF7c far {kind} lost beam: {res[kind]}"
            )

    def test_af8_no_plan_reschedule_during_event(self) -> None:
        res = self._sim(r"""
            let rngCalls = 0;
            const base = makeRng(99);
            const en = window.OuterIslandsEndermen.create({ R: () => {}, rng: makeRng(101) });
            const mascot = window.OuterIslandsMascot.create({
              R: () => {},
              GL: window.EndSprites.GL,
              glow: () => {},
              sprite: () => ({ width: 26, height: 20, mask: makeMask() }),
              hs: window.EndSprites.hs,
              endermen: en,
              rng: () => { rngCalls++; return base(); },
            });
            const accsRun = makeAccs(4, 0);
            const accsIdle = makeAccs(4);
            const layoutRun = window.OuterIslandsScene.layoutPillars(accsRun, 0);
            const layoutIdle = window.OuterIslandsScene.layoutPillars(accsIdle, 0);
            const env = (sel, run) => ({
              layout: run ? layoutRun : layoutIdle,
              placement: window.OuterIslandsScene.computeDragonPlacement(
                run ? accsRun : accsIdle, 0, sel, run, false
              ),
              run, coffee: false, reduced: false, pointer: null,
              crystalY: (p) => 152 - p.h - 12,
            });
            let t = 50;
            mascot.step(t, env('a0', true));
            mascot.event('done', 'a0');
            t += 50;
            mascot.step(t, env('a1', false));
            const c0 = rngCalls;
            for (let i = 0; i < 10; i++) {
              t += 50;
              mascot.step(t, env('a1', false));
            }
            return { act: mascot.info().act, calls: rngCalls - c0 };
            """)
        self.assertEqual("done", res["act"])
        self.assertEqual(0, res["calls"])

    def test_af9_guard_tests_control_click_step_aside_hover(self) -> None:
        # AF9a: click on a control with the dragon/Enderman right under it only triggers the control.
        load_page(self.driver, "index.html", width=624, height=801, wait_s=0.6)
        res_a = self.driver.execute_script(r"""
            const btn = document.getElementById('dailyOnlyToggle');
            const br = btn.getBoundingClientRect();
            const wr = document.getElementById('main_scene').getBoundingClientRect();
            const sx = ((br.left + br.width / 2) - wr.left) / wr.width * 320;
            const sy = ((br.top + br.height / 2) - wr.top) / wr.height * 400;
            // Make hit() report a dragon directly under #dailyOnlyToggle while keeping click routing real.
            const origHit = sceneInstance.mascot.hit;
            let pokeCalled = 0;
            const origPoke = sceneInstance.mascot.poke;
            sceneInstance.mascot.hit = (x, y) => (Math.abs(x - sx) < 10 && Math.abs(y - sy) < 10) || origHit(x, y);
            sceneInstance.mascot.poke = function () {
              pokeCalled++;
              return origPoke.apply(this, arguments);
            };
            const checkedBefore = btn.getAttribute('aria-checked');
            btn.dispatchEvent(new MouseEvent('click', {
              clientX: br.left + br.width / 2,
              clientY: br.top + br.height / 2,
              bubbles: true,
            }));
            const checkedAfter = btn.getAttribute('aria-checked');
            sceneInstance.mascot.hit = origHit;
            sceneInstance.mascot.poke = origPoke;
            return { checkedBefore, checkedAfter, pokeCalled };
            """)
        self.assertNotEqual(res_a["checkedBefore"], res_a["checkedAfter"])
        self.assertEqual(0, res_a["pokeCalled"])

        # AF9b: Enderman steps aside when dragon rests on it for 1.5 s.
        res_b = self._sim(r"""
            const rig = makeRig({ seed: 5 });
            rig.tick(50, { n: 4 }, false);
            const dx = rig.mascot.info().x;
            const e = rig.endermen.spawn(300);
            e.x = e.home = dx;
            for (let i = 0; i < 6; i++) rig.tick(50, { n: 4 }, false);
            const startHome = e.home;
            let moved = false;
            for (let i = 0; i < 60; i++) {
              rig.tick(50, { n: 4 }, false);
              if (e.st === 'hop' || Math.abs(e.home - startHome) >= 20) { moved = true; break; }
            }
            return { startHome, endHome: e.home, st: e.st, moved };
            """)
        self.assertTrue(res_b["moved"], f"Enderman did not step aside: {res_b}")

        # AF9c: hovering an Enderman changes its drawn pixels (jaw drops, trembles).
        res_c = self._sim(r"""
            const cv = document.createElement('canvas');
            cv.width = 320; cv.height = 400;
            const g = cv.getContext('2d');
            const R = (ctx, k, x, y, w, h) => {
              ctx.fillStyle = k;
              ctx.fillRect(x | 0, y | 0, w === undefined ? 1 : w, h === undefined ? 1 : h);
            };
            const en = window.OuterIslandsEndermen.create({ R, rng: makeRng(7) });
            const layout = window.OuterIslandsScene.layoutPillars(makeAccs(4), 0);
            const e = en.spawn(300);
            e.x = e.home = 160;
            for (let i = 0; i < 8; i++) en.step(i * 50 + 50, 50, { layout, pointer: null }, 300);
            g.clearRect(0, 0, 320, 400);
            en.step(500, 50, { layout, pointer: null }, 300);
            en.draw(g);
            const idlePx = Array.from(g.getImageData(145, 120, 30, 35).data);
            g.clearRect(0, 0, 320, 400);
            en.step(500, 0, { layout, pointer: { x: 160, y: 140 } }, 300);
            en.draw(g);
            const hoverPx = Array.from(g.getImageData(145, 120, 30, 35).data);
            let diff = 0;
            for (let i = 0; i < idlePx.length; i += 4) {
              if (idlePx[i] !== hoverPx[i] || idlePx[i+1] !== hoverPx[i+1] || idlePx[i+2] !== hoverPx[i+2]) diff++;
            }
            return { diff };
            """)
        self.assertGreater(
            res_c["diff"], 0, "Hovering an Enderman did not change its drawing"
        )

    def test_fr11_minimal_exports(self) -> None:
        keys = self.driver.execute_script(
            "return {"
            "  mascot: Object.keys(window.OuterIslandsMascot).sort(),"
            "  endermen: Object.keys(window.OuterIslandsEndermen).sort(),"
            "};"
        )
        self.assertEqual(["create"], keys["mascot"])
        self.assertEqual(["create"], keys["endermen"])

    # ---- Fix round 2 (GR1-GR6) ----
    def test_bf1_no_beam_leak_on_immediate_target_change(self) -> None:
        res = self._sim(r"""
            const leaks = [];
            for (let seed = 1; seed <= 5; seed++) {
              // Case A: pillar 1 done, pillar 7 runs immediately during the celebration.
              const rigA = makeRig({ seed });
              const run0 = { n: 8, runningIdx: 0, run: true, selected: 'a0' };
              for (let i = 0; i < 40; i++) rigA.tick(50, run0, false);
              rigA.mascot.event('done', 'a0');
              const run6 = { n: 8, runningIdx: 6, run: true, selected: 'a6' };
              const l8 = window.OuterIslandsScene.layoutPillars(makeAccs(8, 6), 0);
              const x6 = l8.items[6].x;
              for (let i = 0; i < 30; i++) {
                rigA.tick(50, run6, false);
                const inf = rigA.mascot.info();
                if (inf.mode === 'run' && Math.abs(inf.x - x6) > 72 && inf.beam > 0.03) {
                  leaks.push({ case: 'done-to-run', seed, step: i, beam: inf.beam, x: inf.x });
                  break;
                }
              }
              // Case B: target changes mid-hunt to far pillar 7.
              const rigB = makeRig({ seed });
              for (let i = 0; i < 40; i++) rigB.tick(50, run0, false);
              const e = rigB.endermen.spawn(160);
              e.x = e.home = 160;
              for (let i = 0; i < 6; i++) rigB.tick(50, run0, false);
              e.marked = true;
              for (let i = 0; i < 20; i++) rigB.tick(50, run0, false);
              for (let i = 0; i < 10; i++) {
                rigB.tick(50, run6, false);
                const inf = rigB.mascot.info();
                if (inf.mode === 'run' && Math.abs(inf.x - x6) > 72 && inf.beam > 0.03) {
                  leaks.push({ case: 'hunt-switch', seed, step: i, beam: inf.beam, x: inf.x });
                  break;
                }
              }
            }
            return leaks;
            """)
        self.assertEqual([], res, f"Beam leaked to new account pillar: {res}")

    def test_bf2_beam_returns_when_coffee_ends_mid_far_hunt(self) -> None:
        res = self._sim(r"""
            const bad = [];
            for (let seed = 1; seed <= 20; seed++) {
              const rig = makeRig({ seed });
              const run0 = { n: 8, runningIdx: 0, run: true, selected: 'a0' };
              const cof0 = { n: 8, runningIdx: 0, run: true, coffee: true, selected: 'a0' };
              for (let i = 0; i < 40; i++) rig.tick(50, run0, false);
              // Start coffee break, spawn far Enderman, click it.
              for (let i = 0; i < 6; i++) rig.tick(50, cof0, false);
              const e = rig.endermen.spawn(290);
              e.x = e.home = 288;
              for (let i = 0; i < 6; i++) rig.tick(50, cof0, false);
              e.marked = true;
              // Run 2.5 s of coffee break while chasing far away.
              for (let i = 0; i < 50; i++) rig.tick(50, cof0, false);
              // Resume run while still hunting far away.
              let fadedIn = false, curOff = 0, maxOff = 0;
              for (let i = 0; i < 450; i++) {
                rig.tick(50, run0, false);
                const inf = rig.mascot.info();
                if (!fadedIn && inf.beam > 0.5) fadedIn = true;
                if (fadedIn) {
                  if (inf.beam < 0.2) curOff += 50; else curOff = 0;
                  maxOff = Math.max(maxOff, curOff);
                } else if (i > 20) {
                  maxOff += 50;
                }
                if (fadedIn && !inf.act.startsWith('hunt-') && Math.abs(inf.x - 45) < 40) break;
              }
              if (!fadedIn || maxOff > 150) bad.push({ seed, fadedIn, maxOff });
            }
            return bad;
            """)
        self.assertEqual([], res, f"Beam did not return after coffee break: {res}")

    def test_bf5_pointer_in_dialogs_keeps_dragon_awake(self) -> None:
        load_page(self.driver, "index.html", width=624, height=801, wait_s=0.6)
        res = self.driver.execute_script(r"""
            const out = {};
            for (const [label, openFn, closeFn, targetId] of [
              ['settings', 'open_settings_modal', 'close_settings_modal', 'settings_modal'],
              ['accounts', 'open_accounts_modal', 'close_accounts_modal', 'accounts_modal'],
            ]) {
              window[openFn]();
              const target = document.getElementById(targetId);
              const r = target.getBoundingClientRect();
              let t = performance.now() + 2000;
              let nodded = false;
              sceneInstance.mascot.stir();
              for (let i = 0; i < 900; i++) {
                t += 100;
                if (i % 10 === 0) {
                  target.dispatchEvent(new PointerEvent('pointermove', {
                    clientX: r.left + r.width / 2,
                    clientY: r.top + r.height / 2,
                    bubbles: true,
                  }));
                }
                sceneInstance.renderOnce(t);
                const act = sceneInstance.mascot.info().act;
                if (act === 'nod' || act === 'sleep') { nodded = true; break; }
              }
              window[closeFn]();
              out[label] = { nodded };
            }
            // Reduced motion and missing mascot must not throw on document pointermove.
            let safe = true;
            const origScene = sceneInstance;
            try {
              origScene.setState({ reducedMotion: true });
              document.dispatchEvent(new PointerEvent('pointermove', { clientX: 10, clientY: 10, bubbles: true }));
              origScene.setState({ reducedMotion: false });
              sceneInstance = null;
              document.dispatchEvent(new PointerEvent('pointermove', { clientX: 10, clientY: 10, bubbles: true }));
            } catch (err) {
              safe = false;
            } finally {
              sceneInstance = origScene;
            }
            return { out, safe };
            """)
        self.assertFalse(res["out"]["settings"]["nodded"], f"Nodded in Settings: {res}")
        self.assertFalse(res["out"]["accounts"]["nodded"], f"Nodded in Accounts: {res}")
        self.assertTrue(res["safe"])

    def test_bf6_offpage_done_and_failed_play_without_beam(self) -> None:
        preload = f"window.__arTestApiOverrides = {{ list_accounts: () => ({_accounts_js(10)}) }};"
        load_page(
            self.driver,
            "index.html",
            preload_js=preload,
            width=624,
            height=801,
            wait_s=0.6,
        )
        res = self.driver.execute_script(r"""
            const out = {};
            for (const kind of ['done', 'failed']) {
              update_account_run_state('acc10', 'running', 0.5);
              // Switch back to page 1 while acc10 (page 2) is running.
              currentPage = 0;
              sync_scene_state();
              let t = performance.now() + 1000;
              sceneInstance.renderOnce(t);
              let threw = false;
              try {
                sceneInstance.mascot.event(kind, 'acc10');
              } catch (err) {
                threw = true;
              }
              let maxBeam = 0;
              let firstAct = null;
              for (let i = 0; i < 10; i++) {
                t += 50;
                sceneInstance.renderOnce(t);
                const inf = sceneInstance.mascot.info();
                if (firstAct === null) firstAct = inf.act;
                maxBeam = Math.max(maxBeam, inf.beam);
              }
              update_account_run_state('acc10', 'idle', null);
              out[kind] = { threw, firstAct, maxBeam };
            }
            return out;
            """)
        for kind in ("done", "failed"):
            self.assertFalse(res[kind]["threw"])
            self.assertEqual(kind, res[kind]["firstAct"])
            self.assertLessEqual(res[kind]["maxBeam"], 0.03)

    # ---- Fix round 3 (HR1-HR4) ----
    def test_cf1_page_switch_keeps_hunt_and_counter_cases_end_it(self) -> None:
        res = self._sim(r"""
            function mk10(runningIdx) {
              const out = [];
              for (let i = 0; i < 10; i++) {
                out.push({
                  id: 'a' + i,
                  label: 'A' + i,
                  state: i === runningIdx ? 'running' : 'ready',
                  progress: i === runningIdx ? 0.5 : null,
                });
              }
              return out;
            }
            // Pick a standing spot that is >= 14 from every pillar on both page 0 (8 pillars) and page 1 (2 pillars).
            const p0 = window.OuterIslandsScene.layoutPillars(mk10(9), 0).items;
            const p1 = window.OuterIslandsScene.layoutPillars(mk10(9), 1).items;
            let safeX = 24;
            for (let x = 24; x <= 296; x += 4) {
              if (p0.every((p) => Math.abs(p.x - x) >= 14) && p1.every((p) => Math.abs(p.x - x) >= 14)) {
                safeX = x;
                break;
              }
            }
            function mkEnv(accs, page, sel, run, coffee) {
              const layout = window.OuterIslandsScene.layoutPillars(accs, page);
              return {
                layout,
                placement: window.OuterIslandsScene.computeDragonPlacement(accs, page, sel, run, Boolean(coffee)),
                run: Boolean(run),
                coffee: Boolean(coffee),
                reduced: false,
                pointer: null,
                crystalY: (p) => 152 - p.h - 12,
              };
            }
            function runKeepCase(selectedId, withCoffee, extraFlip) {
              const rig = makeRig({ seed: 15 });
              const accs = mk10(9);
              let t = 0;
              const step = (page, coffee) => {
                t += 50;
                rig.mascot.step(t, mkEnv(accs, page, selectedId, true, coffee));
              };
              for (let i = 0; i < 10; i++) step(1, false);
              // Flip to page 0, spawn Enderman at safeX, click it.
              step(0, false);
              const e = rig.endermen.spawn(rig.mascot.info().x);
              e.x = e.home = safeX;
              for (let i = 0; i < 6; i++) step(0, false);
              e.marked = true;
              step(0, false);
              const started = rig.mascot.info().act.startsWith('hunt-');
              if (withCoffee) { step(0, true); step(1, true); step(1, false); }
              else if (extraFlip) { step(1, false); step(0, false); step(1, false); }
              else { step(1, false); }
              const survivedFlip = rig.mascot.info().act.startsWith('hunt-');
              let sawLaugh = false;
              for (let i = 0; i < 450; i++) {
                step(1, false);
                if (rig.mascot.info().act === 'hunt-laugh') { sawLaugh = true; break; }
              }
              return { started, survivedFlip, sawLaugh };
            }
            const keepSelected = runKeepCase('a9', false, false);
            const keepRunAll = runKeepCase('a0', false, false);
            const keepCoffee = runKeepCase('a0', true, false);
            const keepExtraFlip = runKeepCase('a9', false, true);

            // Counter cases MUST still end the hunt immediately.
            function startHuntWith(accs, page, sel, run) {
              const rig = makeRig({ seed: 16 });
              let t = 0;
              const s = (a, pg, sl, r) => { t += 50; rig.mascot.step(t, mkEnv(a, pg, sl, r, false)); };
              for (let i = 0; i < 6; i++) s(accs, page, sel, run);
              const e = rig.endermen.spawn(rig.mascot.info().x);
              e.x = e.home = safeX;
              for (let i = 0; i < 6; i++) s(accs, page, sel, run);
              e.marked = true;
              s(accs, page, sel, run);
              return { rig, e, s };
            }
            // C1: a run starts from idle.
            const c1 = startHuntWith(mk10(-1), 0, 'a0', false);
            c1.s(mk10(0), 0, 'a0', true);
            const endedOnRunStart = !c1.rig.mascot.info().act.startsWith('hunt-');
            // C2: next account in Run all (same page).
            const c2 = startHuntWith(mk10(8), 1, 'a8', true);
            c2.s(mk10(9), 1, 'a9', true);
            const endedNextSamePage = !c2.rig.mascot.info().act.startsWith('hunt-');
            // C3: next account in Run all (other page).
            const c3 = startHuntWith(mk10(9), 1, 'a0', true);
            c3.s(mk10(0), 0, 'a0', true);
            const endedNextOtherPage = !c3.rig.mascot.info().act.startsWith('hunt-');
            // C4: selected account changes while nothing runs.
            const c4 = startHuntWith(mk10(-1), 0, 'a0', false);
            c4.s(mk10(-1), 0, 'a2', false);
            const endedOnSelectChange = !c4.rig.mascot.info().act.startsWith('hunt-');
            // C5: done / failed event.
            const c5 = startHuntWith(mk10(0), 0, 'a0', true);
            c5.rig.mascot.event('done', 'a0');
            c5.s(mk10(-1), 0, 'a0', false);
            const endedOnDone = c5.rig.mascot.info().act === 'done';
            const c6 = startHuntWith(mk10(0), 0, 'a0', true);
            c6.rig.mascot.event('failed', 'a0');
            c6.s(mk10(-1), 0, 'a0', false);
            const endedOnFailed = c6.rig.mascot.info().act === 'failed';
            // C6: hunted Enderman collides on page 1 -> G2 relocates and ends hunt.
            const c7 = startHuntWith(mk10(9), 0, 'a9', true);
            c7.e.x = c7.e.home = p1[0].x;
            c7.s(mk10(9), 1, 'a9', true);
            const endedOnG2 = !c7.rig.mascot.info().act.startsWith('hunt-');

            // DF2a: retry of the account that just failed (no coffee countdown) ends hunt immediately.
            const rA = startHuntWith(mk10(0), 0, 'a0', true);
            rA.rig.mascot.event('failed', 'a0');
            for (let i = 0; i < 40; i++) rA.s(mk10(-1), 0, 'a0', true);
            const eRetryA = rA.rig.endermen.spawn(rA.rig.mascot.info().x);
            eRetryA.x = eRetryA.home = safeX;
            for (let i = 0; i < 6; i++) rA.s(mk10(-1), 0, 'a0', true);
            eRetryA.marked = true;
            rA.s(mk10(-1), 0, 'a0', true);
            const retryAStarted = rA.rig.mascot.info().act.startsWith('hunt-');
            rA.s(mk10(0), 0, 'a0', true);
            const endedOnRetryNoCoffee = retryAStarted && !rA.rig.mascot.info().act.startsWith('hunt-');

            // DF2b: same retry while coffee countdown still shows (e.coffee = true) ends hunt immediately.
            const rB = startHuntWith(mk10(0), 0, 'a0', true);
            rB.rig.mascot.event('failed', 'a0');
            let tb = 5000;
            const sb = (accs, cof) => {
              tb += 50;
              rB.rig.mascot.step(tb, mkEnv(accs, 0, 'a0', true, cof));
            };
            for (let i = 0; i < 40; i++) sb(mk10(-1), true);
            const eRetryB = rB.rig.endermen.spawn(rB.rig.mascot.info().x);
            eRetryB.x = eRetryB.home = safeX;
            for (let i = 0; i < 6; i++) sb(mk10(-1), true);
            eRetryB.marked = true;
            sb(mk10(-1), true);
            const retryBStarted = rB.rig.mascot.info().act.startsWith('hunt-');
            sb(mk10(0), true);
            const endedOnRetryCoffee = retryBStarted && !rB.rig.mascot.info().act.startsWith('hunt-');

            return {
              safeX, keepSelected, keepRunAll, keepCoffee, keepExtraFlip,
              endedOnRunStart, endedNextSamePage, endedNextOtherPage,
              endedOnSelectChange, endedOnDone, endedOnFailed, endedOnG2,
              endedOnRetryNoCoffee, endedOnRetryCoffee,
            };
            """)
        for name in ("keepSelected", "keepRunAll", "keepCoffee", "keepExtraFlip"):
            item = res[name]
            self.assertTrue(item["started"], f"{name}: {item}")
            self.assertTrue(item["survivedFlip"], f"{name}: {item}")
            self.assertTrue(item["sawLaugh"], f"{name}: {item}")
        for key in (
            "endedOnRunStart",
            "endedNextSamePage",
            "endedNextOtherPage",
            "endedOnSelectChange",
            "endedOnDone",
            "endedOnFailed",
            "endedOnG2",
            "endedOnRetryNoCoffee",
            "endedOnRetryCoffee",
        ):
            self.assertTrue(res[key], f"Counter case failed: {key} ({res})")

    def test_cf2_pointerdown_and_wheel_keep_dragon_awake(self) -> None:
        load_page(self.driver, "index.html", width=624, height=801, wait_s=0.6)
        res = self.driver.execute_script(r"""
            function runCase(mode) {
              const target = mode === 'bg'
                ? document.getElementById('main_scene')
                : mode === 'plus'
                ? document.querySelector('[data-target="count_pc"][data-delta="1"]')
                : document.getElementById('log_area');
              const r = target.getBoundingClientRect();
              const cx = r.left + r.width / 2;
              const cy = r.top + r.height / 2;
              sceneInstance.mascot.stir();
              // Reset time offset cleanly per case.
              let t = performance.now() + 2000;
              window.__cf2T = Math.max(window.__cf2T || 0, t);
              t = window.__cf2T;
              sceneInstance.renderOnce(t);
              sceneInstance.mascot.stir();
              let nodded = false;
              for (let i = 1; i <= 900; i++) {
                t += 100;
                if (mode !== 'none' && i % 50 === 0) {
                  if (mode === 'wheel') {
                    target.dispatchEvent(new WheelEvent('wheel', {
                      deltaY: 40, clientX: cx, clientY: cy, bubbles: true,
                    }));
                  } else {
                    target.dispatchEvent(new PointerEvent('pointerdown', {
                      clientX: cx, clientY: cy, bubbles: true,
                    }));
                  }
                }
                sceneInstance.renderOnce(t);
                const act = sceneInstance.mascot.info().act;
                if (act === 'nod' || act === 'sleep') { nodded = true; break; }
              }
              window.__cf2T = t + 1000;
              return nodded;
            }
            return {
              bg: runCase('bg'),
              plus: runCase('plus'),
              wheel: runCase('wheel'),
              none: runCase('none'),
            };
            """)
        self.assertFalse(res["bg"], f"Nodded despite background pointerdown: {res}")
        self.assertFalse(res["plus"], f"Nodded despite + button pointerdown: {res}")
        self.assertFalse(res["wheel"], f"Nodded despite log wheel: {res}")
        self.assertTrue(res["none"], f"Failed to nod with no activity: {res}")

    # ---- Fix round 4 (IR1-IR5) ----
    def test_df1_run_all_exit_clears_running_accounts(self) -> None:
        preload = f"window.__arTestApiOverrides = {{ list_accounts: () => ({_accounts_js(4)}) }};"
        load_page(
            self.driver,
            "index.html",
            preload_js=preload,
            width=624,
            height=801,
            wait_s=0.5,
        )
        res = self.driver.execute_script(r"""
            function resetAccounts() {
              batchRunning = false;
              singleRunActive = false;
              accountRunStates = {};
              sync_scene_state();
            }
            async function runScenario(label, setupRunning, apiFn) {
              resetAccounts();
              setupRunning();
              window.__arOrigRunAll = pywebview.api.run_all_accounts;
              pywebview.api.run_all_accounts = apiFn;
              try {
                await start_all_accounts();
              } finally {
                pywebview.api.run_all_accounts = window.__arOrigRunAll;
              }
              const t0 = performance.now() + 1000;
              sceneInstance.renderOnce(t0);
              sceneInstance.renderOnce(t0 + 60);
              const states = {};
              for (const a of accountsCache) states[a.id] = get_account_visual_state(a);
              const inf = sceneInstance.mascot.info();
              return {
                label,
                states,
                rawAcc2: accountRunStates.acc2 && accountRunStates.acc2.state,
                rawAcc1: accountRunStates.acc1 && accountRunStates.acc1.state,
                mode: inf.mode,
                beam: inf.beam,
              };
            }
            return (async () => {
              const sStopFirst = await runScenario(
                'stop-first-pass',
                () => { update_account_run_state('acc2', 'running', 0.4); },
                () => Promise.resolve({
                  status: 'stopped',
                  completed_account_ids: [],
                  skipped_account_ids: [],
                  failed_accounts: [],
                  daily_task_failure_accounts: [],
                  failed_account_id: 'acc2',
                  error: null,
                }),
              );
              const sStopRetry = await runScenario(
                'stop-during-retry',
                () => { update_account_run_state('acc2', 'running', 0.2); },
                () => Promise.resolve({
                  status: 'stopped',
                  completed_account_ids: [],
                  skipped_account_ids: [],
                  failed_accounts: [],
                  daily_task_failure_accounts: [],
                  retried_account_ids: ['acc2'],
                  failed_account_id: 'acc2',
                  error: null,
                }),
              );
              const sError = await runScenario(
                'error-answer',
                () => { update_account_run_state('acc2', 'running', 0.3); },
                () => Promise.resolve({
                  status: 'error',
                  completed_account_ids: [],
                  skipped_account_ids: [],
                  failed_accounts: [],
                  daily_task_failure_accounts: [],
                  failed_account_id: null,
                  error: 'settings_unreadable',
                }),
              );
              const sReject = await runScenario(
                'rejected-call',
                () => { update_account_run_state('acc2', 'running', 0.3); },
                () => Promise.reject(new Error('ipc failed')),
              );
              const sBusy = await runScenario(
                'busy-preserves-single-run',
                () => {
                  singleRunActive = true;
                  update_account_run_state('acc1', 'running', 0.5);
                },
                () => Promise.resolve({ status: 'busy' }),
              );
              return { sStopFirst, sStopRetry, sError, sReject, sBusy };
            })();
            """)
        for key in ("sStopFirst", "sStopRetry", "sError", "sReject"):
            item = res[key]
            self.assertNotIn("running", item["states"].values(), f"{key}: {item}")
            self.assertNotEqual("run", item["mode"], f"{key}: {item}")
            self.assertLessEqual(item["beam"], 0.03, f"{key}: {item}")
        self.assertEqual("ready", res["sStopFirst"]["states"]["acc2"])
        self.assertEqual("failed", res["sStopRetry"]["states"]["acc2"])
        self.assertEqual("running", res["sBusy"]["states"]["acc1"])

    def test_df3_clicking_nodding_dragon_startles_real_mouse(self) -> None:
        load_page(self.driver, "index.html", width=624, height=801, wait_s=0.7)
        el = self.driver.find_element("id", "main_scene")

        def force_nod() -> Dict[str, Any]:
            return self.driver.execute_script(
                "sceneInstance.mascot.play('nod');"
                "sceneInstance.renderOnce(performance.now() + 2000);"
                "const r = document.getElementById('main_scene').getBoundingClientRect();"
                "const inf = sceneInstance.mascot.info();"
                "return { act: inf.act, x: inf.x, y: inf.y + 12 * inf.zoom, w: r.width, h: r.height };"
            )

        # Case A: pointer resting on the dragon while it nods -> click startles.
        info_a = force_nod()
        ox = int(round(info_a["w"] * info_a["x"] / 320.0 - info_a["w"] / 2.0))
        oy = int(round(info_a["h"] * info_a["y"] / 400.0 - info_a["h"] / 2.0))
        ActionChains(self.driver).move_to_element_with_offset(el, ox, oy).perform()
        info_a2 = force_nod()
        self.assertEqual("nod", info_a2["act"])
        ActionChains(self.driver).click().perform()
        act_resting = self.driver.execute_script(
            "return sceneInstance.mascot.info().act;"
        )
        self.assertEqual(
            "startle", act_resting, "Resting pointer click did not startle"
        )

        # Case C: immediate second click gives a normal reaction (not startle).
        self.driver.execute_script(
            "sceneInstance.renderOnce(performance.now() + 10000);"
            "sceneInstance.renderOnce(performance.now() + 13000);"
        )
        ActionChains(self.driver).click().perform()
        act_second = self.driver.execute_script(
            "return sceneInstance.mascot.info().act;"
        )
        self.assertIn(
            act_second, ("hop", "happy", "spin"), f"Second click: {act_second}"
        )

        # Case B: pointer starts away, moves onto nodding dragon, clicks within 1.5 s -> startles.
        self._move_scene(280, 300)
        info_b = force_nod()
        ox_b = int(round(info_b["w"] * info_b["x"] / 320.0 - info_b["w"] / 2.0))
        oy_b = int(round(info_b["h"] * info_b["y"] / 400.0 - info_b["h"] / 2.0))
        ActionChains(self.driver).move_to_element_with_offset(
            el, ox_b, oy_b
        ).click().perform()
        act_moved = self.driver.execute_script(
            "return sceneInstance.mascot.info().act;"
        )
        self.assertEqual(
            "startle", act_moved, "Moved-onto pointer click did not startle"
        )

        # Case D: moved onto nodding dragon, wait > 1.5 s, then click -> normal reaction.
        self._move_scene(280, 300)
        info_d = force_nod()
        ox_d = int(round(info_d["w"] * info_d["x"] / 320.0 - info_d["w"] / 2.0))
        oy_d = int(round(info_d["h"] * info_d["y"] / 400.0 - info_d["h"] / 2.0))
        ActionChains(self.driver).move_to_element_with_offset(el, ox_d, oy_d).perform()
        # Advance mascot clock past 1.5 s via renderOnce steps (no sleeping).
        self.driver.execute_script(
            "let t = performance.now() + 20000;"
            "for (let i = 0; i < 20; i++) { t += 100; sceneInstance.renderOnce(t); }"
        )
        ActionChains(self.driver).click().perform()
        act_late = self.driver.execute_script("return sceneInstance.mascot.info().act;")
        self.assertIn(
            act_late, ("hop", "happy", "spin"), f"Late click startled: {act_late}"
        )

        # Case E: sleeping dragon still startles on real click.
        self.driver.execute_script(
            "sceneInstance.mascot.play('sleep');"
            "sceneInstance.renderOnce(performance.now() + 25000);"
        )
        ActionChains(self.driver).click().perform()
        act_sleep = self.driver.execute_script(
            "return sceneInstance.mascot.info().act;"
        )
        self.assertEqual("startle", act_sleep, "Sleeping dragon click did not startle")

    # ---- Fix round 5 (JR1-JR6) ----
    def test_ef2_queued_enderman_waits_for_arrival_under_countdown(self) -> None:
        res = self._sim(r"""
            const bad = [];
            for (let seed = 1; seed <= 20; seed++) {
              const rig = makeRig({ seed });
              const waitCfg = { n: 8, run: true, coffee: true, selected: 'a0' };
              for (let i = 0; i < 20; i++) rig.tick(50, waitCfg, false);
              // Spawn 2 Endermen during the wait between accounts and click both.
              const e1 = rig.endermen.spawn(rig.mascot.info().x);
              const e2 = rig.endermen.spawn(rig.mascot.info().x);
              e2.x = e2.home = Math.abs(e1.x - 40) >= 24 ? 40 : 280;
              for (let i = 0; i < 6; i++) rig.tick(50, waitCfg, false);
              e1.marked = true;
              e2.marked = true;
              rig.tick(50, waitCfg, false);
              const hunt1Started = rig.mascot.info().act.startsWith('hunt-');
              // Next account (a7, far from default) starts while countdown (coffee) still shows.
              const nextWaitCfg = { n: 8, runningIdx: 7, run: true, coffee: true, selected: 'a7' };
              const home7 = window.OuterIslandsScene.computeDragonPlacement(
                makeAccs(8, 7), 0, 'a7', true, false
              );
              let huntEndedOnStart = true;
              let prematureHunt = false;
              let sawArrive = false;
              let sawHunt2 = false;
              let arrivedBeforeHunt2 = false;
              for (let i = 0; i < 44; i++) {
                rig.tick(50, nextWaitCfg, false);
                const inf = rig.mascot.info();
                if (Math.hypot(inf.x - home7.x, inf.y - home7.y) < 12) sawArrive = true;
                if (i === 0 && inf.act.startsWith('hunt-')) huntEndedOnStart = false;
                if (!sawArrive && inf.act.startsWith('hunt-')) prematureHunt = true;
                if (sawArrive && inf.act.startsWith('hunt-') && !sawHunt2) {
                  sawHunt2 = true;
                  arrivedBeforeHunt2 = true;
                }
              }
              // Countdown ends; dragon must arrive at a7 before hunting e2.
              const runCfg = { n: 8, runningIdx: 7, run: true, coffee: false, selected: 'a7' };
              const layout = rig.envFor(runCfg).layout;
              const p7 = layout.items[7];
              if (!sawHunt2) {
                for (let i = 0; i < 200; i++) {
                  rig.tick(50, runCfg, false);
                  const inf = rig.mascot.info();
                  if (Math.hypot(inf.x - home7.x, inf.y - home7.y) < 12) sawArrive = true;
                  if (inf.act.startsWith('hunt-')) {
                    sawHunt2 = true;
                    arrivedBeforeHunt2 = sawArrive || Math.abs(inf.x - p7.x) < 40;
                    break;
                  }
                }
              }
              if (!hunt1Started || !huntEndedOnStart || prematureHunt || !sawHunt2 || !arrivedBeforeHunt2) {
                bad.push({ seed, hunt1Started, huntEndedOnStart, prematureHunt, sawHunt2, arrivedBeforeHunt2 });
              }
            }
            // Real coffee break between accounts (no running pillar yet): click starts a hunt.
            const rigCoffeeBetween = makeRig({ seed: 30 });
            const cbCfg = { n: 4, run: true, coffee: true, selected: 'a0' };
            for (let i = 0; i < 10; i++) rigCoffeeBetween.tick(50, cbCfg, false);
            const ec1 = rigCoffeeBetween.endermen.spawn(rigCoffeeBetween.mascot.info().x);
            for (let i = 0; i < 6; i++) rigCoffeeBetween.tick(50, cbCfg, false);
            ec1.marked = true;
            rigCoffeeBetween.tick(50, cbCfg, false);
            const coffeeBetweenHunted = rigCoffeeBetween.mascot.info().act.startsWith('hunt-');

            // Real coffee break within same account after arrival: click starts a hunt.
            const rigCoffeeSame = makeRig({ seed: 31 });
            const runSame = { n: 4, runningIdx: 0, run: true, coffee: false, selected: 'a0' };
            for (let i = 0; i < 40; i++) rigCoffeeSame.tick(50, runSame, false);
            const coffeeSame = { n: 4, runningIdx: 0, run: true, coffee: true, selected: 'a0' };
            for (let i = 0; i < 10; i++) rigCoffeeSame.tick(50, coffeeSame, false);
            const ec2 = rigCoffeeSame.endermen.spawn(rigCoffeeSame.mascot.info().x);
            for (let i = 0; i < 6; i++) rigCoffeeSame.tick(50, coffeeSame, false);
            ec2.marked = true;
            rigCoffeeSame.tick(50, coffeeSame, false);
            const coffeeSameHunted = rigCoffeeSame.mascot.info().act.startsWith('hunt-');

            // Running pillar on another page (10 accounts, a9 running, page 0 shown): click starts a hunt.
            const rigOff = makeRig({ seed: 32 });
            const accs10 = makeAccs(10, 9);
            const offCfg = { accounts: accs10, page: 0, run: true, coffee: false, selected: 'a0' };
            for (let i = 0; i < 10; i++) rigOff.tick(50, offCfg, false);
            const ec3 = rigOff.endermen.spawn(rigOff.mascot.info().x);
            for (let i = 0; i < 6; i++) rigOff.tick(50, offCfg, false);
            ec3.marked = true;
            rigOff.tick(50, offCfg, false);
            const offPageHunted = rigOff.mascot.info().act.startsWith('hunt-');

            // After a0 ALREADY arrived (arrived === true), transition via wait countdown to a7:
            // hunt 1 ends on start and hunt 2 must wait until arrival at a7.
            const rigAfter = makeRig({ seed: 33 });
            const runA0 = { n: 8, runningIdx: 0, run: true, coffee: false, selected: 'a0' };
            for (let i = 0; i < 40; i++) rigAfter.tick(50, runA0, false);
            const waitMid = { n: 8, run: true, coffee: true, selected: 'a0' };
            for (let i = 0; i < 10; i++) rigAfter.tick(50, waitMid, false);
            const ea1 = rigAfter.endermen.spawn(rigAfter.mascot.info().x);
            const ea2 = rigAfter.endermen.spawn(rigAfter.mascot.info().x);
            ea2.x = ea2.home = Math.abs(ea1.x - 40) >= 24 ? 40 : 280;
            for (let i = 0; i < 6; i++) rigAfter.tick(50, waitMid, false);
            ea1.marked = true;
            ea2.marked = true;
            rigAfter.tick(50, waitMid, false);
            const afterHunt1 = rigAfter.mascot.info().act.startsWith('hunt-');
            const nextA7Wait = { n: 8, runningIdx: 7, run: true, coffee: true, selected: 'a7' };
            const homeA7 = window.OuterIslandsScene.computeDragonPlacement(
              makeAccs(8, 7), 0, 'a7', true, false
            );
            let afterArrived = false;
            let afterPremature = false;
            for (let i = 0; i < 44; i++) {
              rigAfter.tick(50, nextA7Wait, false);
              const infA = rigAfter.mascot.info();
              if (Math.hypot(infA.x - homeA7.x, infA.y - homeA7.y) < 12) afterArrived = true;
              if (!afterArrived && infA.act.startsWith('hunt-')) afterPremature = true;
            }
            const afterResetOk = afterHunt1 && !afterPremature;

            return { bad, coffeeBetweenHunted, coffeeSameHunted, offPageHunted, afterResetOk };
            """)
        self.assertEqual([], res["bad"], f"EF2 failed seeds: {res['bad']}")
        self.assertTrue(
            res["coffeeBetweenHunted"], "Coffee break between accounts blocked hunt"
        )
        self.assertTrue(
            res["coffeeSameHunted"], "Same-account coffee break blocked hunt"
        )
        self.assertTrue(res["offPageHunted"], "Off-page running pillar blocked hunt")
        self.assertTrue(
            res["afterResetOk"],
            "After prior arrival, second Enderman hunted before arriving at next account",
        )

    def test_ef4_startle_respects_60s_inactivity_before_nod(self) -> None:
        res = self._sim(r"""
            function runCase(initial, moveAfterMs) {
              const rig = makeRig({ seed: 41 });
              const cfg = { n: 4 };
              for (let i = 0; i < 20; i++) rig.tick(50, cfg, false);
              rig.mascot.play(initial);
              rig.tick(50, cfg, false);
              const inf0 = rig.mascot.info();
              rig.mascot.poke(inf0.x, inf0.y + 12 * inf0.zoom);
              let lastActivity = rig.getT();
              rig.tick(50, cfg, false);
              const startled = rig.mascot.info().act === 'startle';
              let firstNodAt = null;
              for (let i = 1; i <= 1600; i++) {
                rig.tick(50, cfg, false);
                const elapsed = i * 50;
                if (moveAfterMs > 0 && elapsed <= moveAfterMs && elapsed % 100 === 0) {
                  rig.mascot.stir();
                  lastActivity = rig.getT();
                }
                const a = rig.mascot.info().act;
                if (a === 'nod' || a === 'sleep') {
                  firstNodAt = rig.getT();
                  break;
                }
              }
              return {
                initial,
                moveAfterMs,
                startled,
                gap: firstNodAt === null ? null : firstNodAt - lastActivity,
              };
            }
            return {
              nodStill: runCase('nod', 0),
              sleepStill: runCase('sleep', 0),
              nodMove2300: runCase('nod', 2300),
              sleepMove2300: runCase('sleep', 2300),
            };
            """)
        for name, item in res.items():
            self.assertTrue(item["startled"], f"{name} did not startle: {item}")
            self.assertIsNotNone(item["gap"], f"{name} never nodded: {item}")
            self.assertGreaterEqual(
                item["gap"], 60000, f"{name} nodded too soon: {item}"
            )

    def test_ef5_soak_design_timing_invariants(self) -> None:
        res = self._sim(r"""
            const BIG = new Set(['yawn', 'sneeze', 'chase', 'stretch']);
            const SMALL_AIR = new Set(['look', 'follow', 'tail', 'shake', 'snack', 'airnod', 'roll']);
            const BEAM_COLS = new Set([
              '#ffd9fb', '#b45cff', '#ffffff',
              '#c9ffe9', '#3fcf9f',
              '#ffd48a', '#c9712f', '#fff6c9',
            ]);
            const violations = [];
            const stats = { bigs: 0, smalls: 0, nods: 0, sleeps: 0, startles: 0, hunts: 0, events: 0, retries: 0, frames: 0 };
            function makeRng(seed) {
              let s = seed >>> 0;
              return () => {
                s = (s * 1664525 + 1013904223) >>> 0;
                return s / 4294967296;
              };
            }
            function pushViolation(v) {
              if (violations.length < 25) violations.push(v);
            }
            const tWall0 = performance.now();
            for (let seed = 1; seed <= 40; seed++) {
              const rng = makeRng(seed * 7919);
              const simRng = makeRng(seed * 104729);
              const g = stubCtx();
              let inDraw = false;
              let drawBeams = [];
              let firstDrawCrystal = null;
              let drawCrystalCalls = 0;
              const endermen = window.OuterIslandsEndermen.create({
                R: () => {},
                rng: rng,
              });
              const spr = { w: 26, h: 20, mask: Array.from({ length: 20 }, () => Array(26).fill(1)) };
              const mascot = window.OuterIslandsMascot.create({
                R: (_g, col, x, y) => {
                  if (inDraw && firstDrawCrystal && drawCrystalCalls === 1 && BEAM_COLS.has(col)) {
                    drawBeams.push({ id: firstDrawCrystal.id, col, x, y });
                  }
                },
                GL: window.EndSprites.GL,
                glow: () => {},
                sprite: () => spr,
                hs: window.EndSprites.hs,
                endermen: endermen,
                rng: rng,
              });
              let t = 0;
              let totalAccs = 10;
              let page = 0;
              let runningIdx = -1;
              let runFlag = false;
              let coffee = false;
              let selectedId = 'a0';
              let pointer = null;
              let lastUserActivity = 0;
              let prevAct = null;
              let prevRawAct = null;
              let lastBigAt = null;
              let lastSmallSeen = null;
              let prevRunId = undefined;
              let arrived = false;
              let evtActive = null;
              let lastFailedId = null;
              const panicSince = new Map();
              let quietUntil = 0;
              let phaseUntil = 8000 + Math.floor(simRng() * 12000);
              const totalFrames = 12000; // 10 simulated minutes at 50 ms

              for (let step = 0; step < totalFrames; step++) {
                t += 50;
                stats.frames++;
                if (evtActive && t >= evtActive.until) evtActive = null;

                // Mix idle (including quiet stretches so nod/sleep/startle happen), runs, coffee, page flips, retries, events.
                if (t >= phaseUntil) {
                  const roll = simRng();
                  if (roll < 0.24) {
                    // Go idle; half of idle phases stay quiet for 75-135 s to exercise nod/sleep/startle.
                    runFlag = false;
                    runningIdx = -1;
                    coffee = false;
                    const dur = simRng() < 0.6
                      ? 75000 + Math.floor(simRng() * 60000)
                      : 10000 + Math.floor(simRng() * 25000);
                    phaseUntil = t + dur;
                    quietUntil = dur >= 75000 ? phaseUntil : 0;
                  } else if (roll < 0.48) {
                    quietUntil = 0;
                    // Start or switch running account (may also be a retry of lastFailedId).
                    totalAccs = simRng() < 0.35 ? 4 : simRng() < 0.5 ? 8 : 10;
                    if (lastFailedId && simRng() < 0.45) {
                      const fIdx = parseInt(lastFailedId.slice(1), 10);
                      runningIdx = fIdx < totalAccs ? fIdx : 0;
                      lastFailedId = null;
                      stats.retries++;
                    } else {
                      runningIdx = Math.floor(simRng() * totalAccs);
                    }
                    runFlag = true;
                    coffee = simRng() < 0.35;
                    selectedId = 'a' + Math.min(runningIdx, totalAccs - 1);
                    if (runningIdx >= 8) page = 1;
                    else if (simRng() < 0.5) page = 0;
                    phaseUntil = t + 8000 + Math.floor(simRng() * 18000);
                  } else if (roll < 0.62) {
                    quietUntil = 0;
                    // Toggle coffee break (keeping run state).
                    coffee = !coffee;
                    phaseUntil = t + 3000 + Math.floor(simRng() * 8000);
                  } else if (roll < 0.74) {
                    // Flip page between 0 and 1.
                    page = totalAccs > 8 ? (page === 0 ? 1 : 0) : 0;
                    phaseUntil = t + 4000 + Math.floor(simRng() * 10000);
                  } else if (roll < 0.88 && runningIdx >= 0 && runningIdx < totalAccs) {
                    quietUntil = 0;
                    // Fire done or failed event for the running account.
                    const kind = simRng() < 0.5 ? 'done' : 'failed';
                    const eid = 'a' + runningIdx;
                    mascot.event(kind, eid);
                    evtActive = { id: eid, until: t + (kind === 'done' ? 1700 : 1900) };
                    if (kind === 'failed') lastFailedId = eid;
                    runningIdx = -1;
                    coffee = simRng() < 0.45;
                    runFlag = coffee;
                    stats.events++;
                    phaseUntil = t + 2500 + Math.floor(simRng() * 6000);
                  } else {
                    quietUntil = 0;
                    // Change selected account / account count.
                    totalAccs = simRng() < 0.3 ? 4 : simRng() < 0.5 ? 8 : 10;
                    if (runningIdx >= totalAccs) runningIdx = -1;
                    page = totalAccs > 8 ? page : 0;
                    selectedId = 'a' + Math.floor(simRng() * totalAccs);
                    phaseUntil = t + 5000 + Math.floor(simRng() * 12000);
                  }
                }

                // Mix pointer moves (outside quiet stretches), dragon clicks (awake, nodding, asleep), and Enderman clicks.
                const curInf = mascot.info();
                const inQuiet = t < quietUntil;
                if (!inQuiet) {
                  const pRoll = simRng();
                  if (pRoll < 0.03) {
                    pointer = { x: 20 + simRng() * 280, y: 40 + simRng() * 120 };
                    mascot.stir();
                    lastUserActivity = t;
                  } else if (pRoll < 0.04) {
                    pointer = null;
                  }
                } else if ((curInf.act === 'nod' || curInf.act === 'sleep') && simRng() < 0.004) {
                  // Occasionally wake a nodding/sleeping dragon with pointer or click.
                  if (simRng() < 0.4) {
                    mascot.stir();
                    lastUserActivity = t;
                  } else {
                    mascot.poke(curInf.x, curInf.y + 12 * curInf.zoom);
                    lastUserActivity = t;
                  }
                }
                if (!inQuiet && simRng() < 0.008) {
                  mascot.poke(curInf.x, curInf.y + 12 * curInf.zoom);
                  lastUserActivity = t;
                } else if (simRng() < (inQuiet ? 0.002 : 0.015)) {
                  const list = endermen.list().filter((q) => q.st === 'idle' && !q.marked);
                  if (list.length > 0) {
                    const pickE = list[Math.floor(simRng() * list.length)];
                    mascot.poke(pickE.x, 144);
                    lastUserActivity = t;
                  }
                }

                const accs = makeAccs(totalAccs, runningIdx >= 0 ? runningIdx : undefined);
                const layout = window.OuterIslandsScene.layoutPillars(accs, page);
                const placement = window.OuterIslandsScene.computeDragonPlacement(
                  accs, page, selectedId, runFlag, coffee
                );
                const target = layout.items.find((p) => p.state === 'running') || null;
                const runStarted = Boolean(target && target.id !== prevRunId);
                const hadHuntBefore = curInf.act.startsWith('hunt-');
                if (target) prevRunId = target.id;
                else if (!runFlag) prevRunId = undefined;
                if (runStarted) arrived = false;
                if (!runFlag) arrived = false;

                firstDrawCrystal = null;
                drawCrystalCalls = 0;
                const env = {
                  layout,
                  placement,
                  run: runFlag,
                  coffee,
                  reduced: false,
                  pointer,
                  crystalY: (p) => {
                    if (inDraw) {
                      drawCrystalCalls++;
                      if (!firstDrawCrystal) firstDrawCrystal = p;
                    }
                    return 152 - p.h - 12 + Math.round(Math.sin(t / 420) * 2);
                  },
                };
                mascot.step(t, env);
                drawBeams = [];
                inDraw = true;
                mascot.draw(g, t, true);
                mascot.draw(g, t, false);
                inDraw = false;

                const inf = mascot.info();
                const isHunt = inf.act.startsWith('hunt-');
                if (
                  target &&
                  (inf.mode === 'run' || inf.mode === 'coffee') &&
                  Math.hypot(inf.x - placement.x, inf.y - placement.y) < 12
                ) {
                  arrived = true;
                }

                // Rule 8: no NaN / Infinity.
                if (![inf.x, inf.y, inf.zoom, inf.beam, inf.link, inf.rot].every(Number.isFinite)) {
                  pushViolation({ rule: 8, seed, t, inf });
                  break;
                }
                for (const e of endermen.list()) {
                  if (!Number.isFinite(e.x) || !Number.isFinite(e.home) || (e.to !== undefined && !Number.isFinite(e.to))) {
                    pushViolation({ rule: 8, seed, t, enderman: { x: e.x, home: e.home, to: e.to } });
                  }
                }

                // Rule 4: a run start ends a hunt, and no hunt starts before arrival.
                if (runStarted && hadHuntBefore && isHunt) {
                  pushViolation({ rule: 4, kind: 'hunt-survived-run-start', seed, t, act: inf.act });
                }
                if (target && !arrived && isHunt && !hadHuntBefore) {
                  pushViolation({
                    rule: 4, kind: 'hunt-before-arrival', seed, t,
                    mode: inf.mode, act: inf.act,
                    dist: Math.hypot(inf.x - placement.x, inf.y - placement.y),
                  });
                }

                // Act-transition checks (rules 1, 2, 3).
                if (inf.act !== prevAct) {
                  if (isHunt && !hadHuntBefore) stats.hunts++;
                  if (inf.act === 'sleep') stats.sleeps++;
                  if (inf.act === 'startle') stats.startles++;
                  if (inf.act === 'nod') {
                    stats.nods++;
                    // Rule 3: no nod within 60 s of pointer activity or a click.
                    if (t - lastUserActivity < 60000) {
                      pushViolation({ rule: 3, seed, t, sinceActivity: t - lastUserActivity });
                    }
                  }
                  if (BIG.has(inf.act)) {
                    const isNapOpen = inf.act === 'yawn' && inf.mode === 'coffee';
                    const isNapClose = inf.act === 'stretch' && prevRawAct === 'sleep';
                    if (!isNapOpen && !isNapClose) {
                      stats.bigs++;
                      if (lastBigAt !== null && t - lastBigAt < 30000) {
                        pushViolation({ rule: 1, seed, t, act: inf.act, gap: t - lastBigAt });
                      }
                      lastBigAt = t;
                    }
                  }
                  if (SMALL_AIR.has(inf.act)) {
                    stats.smalls++;
                    if (lastSmallSeen === inf.act) {
                      pushViolation({ rule: 2, seed, t, act: inf.act });
                    }
                    lastSmallSeen = inf.act;
                  }
                  if (inf.act !== 'startle' && !inf.act.startsWith('hunt-')) {
                    prevRawAct = inf.act;
                  }
                  prevAct = inf.act;
                }

                // Rule 5: no beam to a pillar that is not running or being celebrated.
                if (inf.beam > 0.03) {
                  const allowedId = evtActive ? evtActive.id : (runningIdx >= 0 ? 'a' + runningIdx : null);
                  if (!allowedId) {
                    pushViolation({ rule: 5, seed, t, beam: inf.beam, mode: inf.mode, evtActive });
                  } else if (firstDrawCrystal && firstDrawCrystal.id !== allowedId) {
                    pushViolation({ rule: 5, seed, t, beamId: firstDrawCrystal.id, allowedId });
                  }
                  for (const b of drawBeams) {
                    if (b.id !== allowedId) {
                      pushViolation({ rule: 5, seed, t, beamId: b.id, allowedId, col: b.col });
                    }
                  }
                }

                // Rule 6: no Enderman in panic > 5 s unless queued or hunted.
                const liveSet = new Set(endermen.list());
                for (const [k] of panicSince) {
                  if (!liveSet.has(k)) panicSince.delete(k);
                }
                for (const e of liveSet) {
                  if (e.st === 'panic' && !e.marked && !isHunt) {
                    if (!panicSince.has(e)) panicSince.set(e, t);
                    else if (t - panicSince.get(e) > 5000) {
                      pushViolation({ rule: 6, seed, t, dur: t - panicSince.get(e) });
                    }
                  } else {
                    panicSince.delete(e);
                  }
                }

                // Rule 7: dragon never covers a crystal while in front.
                if (!inf.back) {
                  const w = 26 * inf.zoom, h = 20 * inf.zoom;
                  const effW = (inf.rot & 1) ? h : w;
                  const effH = (inf.rot & 1) ? w : h;
                  const cy = Math.round(inf.y) + h / 2;
                  const top = cy - effH / 2;
                  const left = inf.x - effW / 2, right = inf.x + effW / 2;
                  for (const p of layout.items) {
                    const cBottom = 152 - p.h - 12 + 2 + 7;
                    if (right > p.x - 6 && left < p.x + 6 && top < cBottom) {
                      pushViolation({ rule: 7, seed, t, act: inf.act, rot: inf.rot, top, cBottom });
                      break;
                    }
                  }
                }
              }
            }
            const elapsedMs = performance.now() - tWall0;
            return { violations, stats, elapsedMs };
            """)
        self.assertEqual(
            [], res["violations"], f"EF5 soak violations: {res['violations']}"
        )
        self.assertGreater(
            res["stats"]["bigs"], 0, f"EF5 exercised no big acts: {res['stats']}"
        )
        self.assertGreater(
            res["stats"]["smalls"], 0, f"EF5 exercised no small acts: {res['stats']}"
        )
        self.assertGreater(
            res["stats"]["nods"], 0, f"EF5 exercised no nods: {res['stats']}"
        )
        self.assertGreater(
            res["stats"]["sleeps"], 0, f"EF5 exercised no sleeps: {res['stats']}"
        )
        self.assertGreater(
            res["stats"]["startles"], 0, f"EF5 exercised no startles: {res['stats']}"
        )
        self.assertGreater(
            res["stats"]["hunts"], 0, f"EF5 exercised no hunts: {res['stats']}"
        )
        self.assertGreater(
            res["stats"]["events"], 0, f"EF5 exercised no events: {res['stats']}"
        )
        self.assertGreater(
            res["stats"]["retries"], 0, f"EF5 exercised no retries: {res['stats']}"
        )
        self.assertLessEqual(
            res["elapsedMs"], 10000, f"EF5 soak too slow: {res['elapsedMs']} ms"
        )

    # ---- Fix round 6 (KR1-KR4) ----
    def test_gf1_hidden_tab_arrives_during_coffee_still_hunts(self) -> None:
        res = self._sim(r"""
            // Dragon starts at a0; a7 (far) starts running with a few sparse frames (like a hidden tab),
            // then enters coffee break before the dragon reaches a7. Once it arrives during coffee,
            // clicking an Enderman must start a hunt within 1 s.
            const rig = makeRig({ seed: 61 });
            const runA0 = { n: 8, runningIdx: 0, run: true, coffee: false, selected: 'a0' };
            for (let i = 0; i < 40; i++) rig.tick(50, runA0, false);
            const runA7 = { n: 8, runningIdx: 7, run: true, coffee: false, selected: 'a7' };
            // Simulate sparse hidden-tab updates (still moving partially toward a7).
            for (let i = 0; i < 5; i++) rig.tick(100, runA7, false);
            // First frame back is in coffee break for a7.
            const coffeeA7 = { n: 8, runningIdx: 7, run: true, coffee: true, selected: 'a7' };
            const homeA7 = window.OuterIslandsScene.computeDragonPlacement(
              makeAccs(8, 7), 0, 'a7', true, true
            );
            for (let i = 0; i < 120; i++) {
              rig.tick(50, coffeeA7, false);
              const inf = rig.mascot.info();
              if (Math.hypot(inf.x - homeA7.x, inf.y - homeA7.y) < 2) break;
            }
            const arrivedDist = Math.hypot(rig.mascot.info().x - homeA7.x, rig.mascot.info().y - homeA7.y);
            const e = rig.endermen.spawn(rig.mascot.info().x);
            for (let i = 0; i < 6; i++) rig.tick(50, coffeeA7, false);
            e.marked = true;
            let huntedMs = null;
            for (let i = 1; i <= 20; i++) {
              rig.tick(50, coffeeA7, false);
              if (rig.mascot.info().act.startsWith('hunt-')) {
                huntedMs = i * 50;
                break;
              }
            }
            return { arrivedDist, huntedMs, mode: rig.mascot.info().mode, act: rig.mascot.info().act };
            """)
        self.assertLess(
            res["arrivedDist"], 5, f"Dragon never reached a7 in coffee: {res}"
        )
        self.assertIsNotNone(
            res["huntedMs"], f"Click blocked during coffee after arrival: {res}"
        )
        self.assertLessEqual(res["huntedMs"], 1000, f"Hunt took too long: {res}")

    def test_gf3_small_act_not_swallowed_by_same_frame_hunt(self) -> None:
        # Idle path: exact reviewer seed 11 case. The run path has its own test below.
        res = self._sim(r"""
            const SMALL_AIR = new Set(['look', 'follow', 'tail', 'shake', 'snack', 'airnod', 'roll']);
            function makeLocalRng(seed) {
              let s = seed >>> 0;
              return () => {
                s = (s * 1664525 + 1013904223) >>> 0;
                return s / 4294967296;
              };
            }
            const rng = makeLocalRng(11 * 7919);
            const simRng = makeLocalRng(11 * 104729);
            const endermen = window.OuterIslandsEndermen.create({ R: () => {}, rng });
            const spr = { w: 26, h: 20, mask: Array.from({ length: 20 }, () => Array(26).fill(1)) };
            const mascot = window.OuterIslandsMascot.create({
              R: () => {}, GL: window.EndSprites.GL, glow: () => {}, sprite: () => spr,
              hs: window.EndSprites.hs, endermen, rng,
            });
            let t = 0, totalAccs = 10, page = 0, runningIdx = -1, runFlag = false, coffee = false;
            let selectedId = 'a0', pointer = null, quietUntil = 0;
            let phaseUntil = 8000 + Math.floor(simRng() * 12000);
            let prevAct = null, lastSmallSeen = null;
            const repeats = [];
            for (let step = 0; step < 3000; step++) {
              t += 50;
              if (t >= phaseUntil) {
                const roll = simRng();
                if (roll < 0.24) {
                  runFlag = false; runningIdx = -1; coffee = false;
                  const dur = simRng() < 0.6 ? 75000 + Math.floor(simRng() * 60000) : 10000 + Math.floor(simRng() * 25000);
                  phaseUntil = t + dur; quietUntil = dur >= 75000 ? phaseUntil : 0;
                } else if (roll < 0.48) {
                  quietUntil = 0;
                  totalAccs = simRng() < 0.35 ? 4 : simRng() < 0.5 ? 8 : 10;
                  runningIdx = Math.floor(simRng() * totalAccs);
                  runFlag = true; coffee = simRng() < 0.35;
                  selectedId = 'a' + Math.min(runningIdx, totalAccs - 1);
                  if (runningIdx >= 8) page = 1; else if (simRng() < 0.5) page = 0;
                  phaseUntil = t + 8000 + Math.floor(simRng() * 18000);
                } else if (roll < 0.62) {
                  quietUntil = 0; coffee = !coffee; phaseUntil = t + 3000 + Math.floor(simRng() * 8000);
                } else if (roll < 0.74) {
                  page = totalAccs > 8 ? (page === 0 ? 1 : 0) : 0; phaseUntil = t + 4000 + Math.floor(simRng() * 10000);
                } else if (roll < 0.88 && runningIdx >= 0 && runningIdx < totalAccs) {
                  quietUntil = 0;
                  const kind = simRng() < 0.5 ? 'done' : 'failed';
                  mascot.event(kind, 'a' + runningIdx);
                  runningIdx = -1; coffee = simRng() < 0.45; runFlag = coffee;
                  phaseUntil = t + 2500 + Math.floor(simRng() * 6000);
                } else {
                  quietUntil = 0;
                  totalAccs = simRng() < 0.3 ? 4 : simRng() < 0.5 ? 8 : 10;
                  if (runningIdx >= totalAccs) runningIdx = -1;
                  page = totalAccs > 8 ? page : 0;
                  selectedId = 'a' + Math.floor(simRng() * totalAccs);
                  phaseUntil = t + 5000 + Math.floor(simRng() * 12000);
                }
              }
              const curInf = mascot.info();
              const inQuiet = t < quietUntil;
              if (!inQuiet) {
                const pRoll = simRng();
                if (pRoll < 0.03) { pointer = { x: 20 + simRng() * 280, y: 40 + simRng() * 120 }; mascot.stir(); }
                else if (pRoll < 0.04) pointer = null;
              } else if ((curInf.act === 'nod' || curInf.act === 'sleep') && simRng() < 0.004) {
                if (simRng() < 0.4) mascot.stir();
                else mascot.poke(curInf.x, curInf.y + 12 * curInf.zoom);
              }
              if (!inQuiet && simRng() < 0.008) mascot.poke(curInf.x, curInf.y + 12 * curInf.zoom);
              else if (simRng() < (inQuiet ? 0.002 : 0.015)) {
                const list = endermen.list().filter((q) => q.st === 'idle' && !q.marked);
                if (list.length > 0) mascot.poke(list[Math.floor(simRng() * list.length)].x, 144);
              }
              const accs = makeAccs(totalAccs, runningIdx >= 0 ? runningIdx : undefined);
              mascot.step(t, {
                layout: window.OuterIslandsScene.layoutPillars(accs, page),
                placement: window.OuterIslandsScene.computeDragonPlacement(accs, page, selectedId, runFlag, coffee),
                run: runFlag, coffee, reduced: false, pointer,
                crystalY: (p) => 152 - p.h - 12,
              });
              const act = mascot.info().act;
              if (act !== prevAct) {
                if (SMALL_AIR.has(act)) {
                  if (lastSmallSeen === act) repeats.push({ t, act });
                  lastSmallSeen = act;
                }
                prevAct = act;
              }
            }
            return { repeats };
            """)
        self.assertEqual(
            [], res["repeats"], f"GF3 seed 11 repeated small act: {res['repeats']}"
        )

    def test_gf3_run_small_act_not_swallowed_by_same_frame_hunt(self) -> None:
        # Run path: the click lands on the very frame a small act is due.
        res = self._sim(r"""
            const SMALL_AIR = new Set(['look', 'follow', 'tail', 'shake', 'snack', 'airnod', 'roll']);
            const repeats = [];
            let hunts = 0;
            for (let clickAt = 540; clickAt <= 552; clickAt++) {
              const rig = makeRig({ seed: 12, enSeed: 21 });
              const cfg = { n: 4, runningIdx: 1, run: true, selected: 'a1' };
              let e = null, prev = null, last = null, hunted = false;
              for (let i = 0; i < 1200; i++) {
                if (i === 5) e = rig.endermen.spawn(rig.mascot.info().x);
                if (i === clickAt) e.marked = true;
                rig.tick(50, cfg, false);
                const act = rig.mascot.info().act;
                if (act.startsWith('hunt-')) hunted = true;
                if (act !== prev && SMALL_AIR.has(act)) {
                  if (act === last) repeats.push({ clickAt, i, act });
                  last = act;
                }
                prev = act;
              }
              if (hunted) hunts++;
            }
            return { repeats, hunts };
            """)
        self.assertEqual(13, res["hunts"])
        self.assertEqual([], res["repeats"], f"Small act repeated: {res}")


if __name__ == "__main__":
    unittest.main()
