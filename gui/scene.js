/* Outer Islands pixel-art scene & original sprites.
 * Ported from approved mockups outer-islands-v6.html & windows-v1.html.
 * Pure rendering from a state object; zero Mojang assets.
 */
(function (global) {
  'use strict';

  const W = 320;
  const H = 400;
  const PAGE_SIZE = 8;
  const FRAME_INTERVAL_MS = 50; // <= 20 fps

  const BY = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
  const SKY = ['#0a0614', '#100a20', '#181030', '#221740', '#302056', '#452c74', '#5f3a92'];
  const ST = ['#f7f5c4', '#e6e3a6', '#cfc98d', '#a69c78', '#786a80', '#51436e', '#33274f'];
  const FAR_ST = ['#6a5490', '#5a4680', '#4d3b70', '#3f3060', '#33274f', '#281e40', '#1e1633'];
  const PC = ['#7ef0cd', '#a970ff', '#ff9fe0', '#4d6fe0', '#fff6c9'];
  const EW = [2, 4, 5, 5, 6, 6, 6, 6, 6, 5, 5, 4, 2];
  const PU = ['.###.', '#####', '#####', '#####', '#####', '.###.'];

  const GL = {
    ready: ['#ff9fe8', '#b45cff'],
    running: ['#ffffff', '#ff9fe8'],
    run: ['#ffffff', '#ff9fe8'],
    done: ['#c9ffe9', '#3fcf9f'],
    failed: ['#ffd48a', '#c9712f'],
    fail: ['#ffd48a', '#c9712f'],
    setup: ['#c4bdd6', '#6d6385'],
    off: ['#c4bdd6', '#6d6385'],
  };

  const DC = {
    0: '#0b0911',
    1: '#1d1928',
    2: '#383148',
    3: '#4b4260',
    g: '#9a96a3',
    G: '#c9c6d0',
    m: '#2a1b45',
    M: '#3d2866',
    e: '#f3a6ff',
    E: '#cc22fa',
    o: '#6d57ad',
    s: '#7a3f96',
    w: '#ffffff',
    k: '#ff7fb8',
  };

  function hs(x, y) {
    const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
    return n - Math.floor(n);
  }

  function R(g, k, x, y, w, h) {
    g.fillStyle = k;
    g.fillRect(x | 0, y | 0, w === undefined ? 1 : w, h === undefined ? 1 : h);
  }

  function sm(x, y) {
    const i = Math.floor(x);
    const j = Math.floor(y);
    let u = x - i;
    let v = y - j;
    u *= u * (3 - 2 * u);
    v *= v * (3 - 2 * v);
    return (
      (hs(i, j) * (1 - u) + hs(i + 1, j) * u) * (1 - v) +
      (hs(i, j + 1) * (1 - u) + hs(i + 1, j + 1) * u) * v
    );
  }

  function mkc(w, h) {
    const c = document.createElement('canvas');
    c.width = w;
    c.height = h;
    return c;
  }

  function island(g, cx, top, w, d, lip, far) {
    const pal = far || ST;
    for (let x = -w / 2; x < w / 2; x += 2) {
      const t = Math.abs(x) / (w / 2);
      const n = sm(x * 0.12 + cx, top * 0.3);
      const q = Math.round((t * t * 5 + n * 2) / 2) * 2;
      const y0 = top + (t > 0.82 ? q : n > 0.62 ? -2 : 0);
      const D =
        lip * (1 - t * t * 0.7) +
        (d - lip) * Math.pow(Math.max(0, 1 - t), 0.65) * (0.55 + n * 0.8);
      for (let y = 0; y < D; y += 2) {
        let k =
          y < 2
            ? 0
            : y < lip
            ? hs(x + cx, y) > 0.8
              ? 2
              : 1
            : 2 +
              Math.floor(
                Math.max(0, (y - lip) / Math.max(1, d - lip)) * 4 +
                  BY[((x / 2) & 3) + ((y / 2) & 3) * 4] / 16
              );
        R(g, pal[Math.min(6, Math.max(0, k))], cx + x, y0 + y, 2, 2);
      }
    }
  }

  function chorus(g, x, y, h, s) {
    const P = ['#5c3b78', '#7e5599', '#9d74b3'];
    for (let i = 0; i < h; i++) R(g, P[hs(s, i) > 0.6 ? 2 : 1], x, y - i, 3, 1);
    R(g, P[0], x + 2, y - h, 1, h);
    for (const [dx, at, l] of [
      [-7, 0.45, 8],
      [7, 0.6, 10],
      [-5, 0.85, 5],
    ]) {
      const yy = (y - h * at) | 0;
      R(g, P[1], Math.min(x, x + dx), yy, Math.abs(dx) + 2, 2);
      R(g, P[1], x + dx, yy - l, 3, l);
      R(g, '#c9a4dc', x + dx - 1, yy - l - 4, 5, 5);
      R(g, '#f3dcff', x + dx, yy - l - 3, 2, 2);
    }
    R(g, '#c9a4dc', x - 1, y - h - 4, 5, 5);
    R(g, '#f3dcff', x, y - h - 3, 2, 2);
  }

  function ridge(g, width, height) {
    const D = ['#4b3578', '#2c1f4d', '#1b1233', '#120b24'];
    for (let x = 0; x < width; x += 2) {
      const e = Math.min(x, width - x);
      const h =
        Math.max(0, 58 - e * 1.25) +
        (e < 54 ? sm(x * 0.09, 5) * 12 * (1 - e / 54) : 0);
      for (let y = 0; y < h; y += 2) {
        const n = hs(x, y);
        R(g, D[y < 2 ? 0 : n > 0.93 ? 0 : n > 0.5 ? 2 : 3], x, height - h + y, 2, 2);
      }
    }
    chorus(g, 8, 352, 34, 9);
    chorus(g, 24, 372, 20, 12);
    chorus(g, 309, 350, 38, 15);
    chorus(g, 293, 376, 18, 11);
    for (const [x, y, h] of [
      [17, 362, 11],
      [2, 344, 9],
      [301, 362, 12],
      [316, 340, 10],
    ]) {
      for (let q = 0; q < h; q++) {
        const l = Math.min(2, q);
        R(g, q & 1 ? '#ff9fe8' : '#b45cff', x - l, y - h + q, l * 2 + 1, 1);
      }
    }
  }

  function drawWindowSky(g, width, height, seed) {
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const v =
          sm(x * 0.014 + seed, y * 0.02) * 0.6 +
          sm(x * 0.04, y * 0.05 + seed) * 0.4;
        const band =
          Math.exp(-Math.pow((y - 40 - (x - width / 2) * 0.15) / 70, 2)) +
          0.55 * Math.exp(-Math.pow((height - y) / 60, 2));
        const k = Math.floor(v * band * 5 + 0.3 + BY[(x & 3) + (y & 3) * 4] / 16);
        R(g, SKY[Math.min(5, Math.max(0, k))], x, y);
      }
    }
    const count = Math.floor((width * height) / 900);
    for (let i = 0; i < count; i++) {
      g.globalAlpha = 0.2 + hs(i, 4) * 0.35;
      R(
        g,
        PC[i % 5],
        hs(i, seed) * width,
        hs(i, seed + 2) * height,
        i % 11 ? 1 : 2,
        i % 11 ? 1 : 2
      );
    }
    g.globalAlpha = 1;
  }

  function drawGround(g, width, height, h) {
    const D = ['#4b3578', '#2c1f4d', '#1b1233', '#120b24'];
    for (let x = 0; x < width; x += 2) {
      const t =
        height - h - sm(x * 0.05, h) * 10 - Math.max(0, 24 - Math.min(x, width - x)) * 0.5;
      for (let y = t | 0; y < height; y += 2) {
        const n = hs(x, y);
        R(g, D[y < t + 2 ? 0 : n > 0.93 ? 0 : n > 0.5 ? 2 : 3], x, y, 2, 2);
      }
    }
  }

  // eye: 0 open, 1 shut, 2 happy, 3 dizzy, 4 wide, 5 half. opt: head offset, tail, mouth.
  function makeDragonSprite(pose, eye, opt) {
    const o = opt || {};
    const hx = o.hx || 0;
    const hy = o.hy || 0;
    const GW = 26;
    const GH = 20;
    const G = Array.from({ length: GH }, () => Array(GW).fill(''));
    const f = (k, x, y, w, h) => {
      const ww = w === undefined ? 1 : w;
      const hh = h === undefined ? 1 : h;
      for (let j = y; j < y + hh; j++) {
        for (let i = x; i < x + ww; i++) {
          if (G[j + 2] && i + 2 >= 0 && i + 2 < GW) G[j + 2][i + 2] = k;
        }
      }
    };
    const tri = (k, A, C, D) => {
      const o = (a, c, x, y) => (c[0] - a[0]) * (y - a[1]) - (c[1] - a[1]) * (x - a[0]);
      for (let y = -2; y < 18; y++) {
        for (let x = -2; x < 24; x++) {
          const q = [o(A, C, x, y), o(C, D, x, y), o(D, A, x, y)];
          if (q.every((v) => v >= 0) || q.every((v) => v <= 0)) f(k, x, y);
        }
      }
    };
    const ln = (k, a, c) => {
      for (let i = 0; i <= 14; i++) {
        f(
          k,
          Math.round(a[0] + ((c[0] - a[0]) * i) / 14),
          Math.round(a[1] + ((c[1] - a[1]) * i) / 14)
        );
      }
    };
    const wing = (o, a, p, z) => {
      const q = [Math.round((p[0] + z[0]) / 2 + 1), Math.round((p[1] + z[1]) / 2)];
      tri('m', o, a, p);
      tri('m', o, p, z);
      ln('M', o, q);
      ln('g', a, p);
      ln('g', a, z);
      ln('G', o, a);
      f('G', a[0], a[1]);
    };
    const head = (x, y) => {
      f('g', x + 1, y - 2, 1, 2);
      f('g', x + 5, y - 2, 1, 2);
      f('G', x + 1, y - 2);
      f('G', x + 5, y - 2);
      f('1', x, y, 8, 7);
      f('2', x, y, 8, 1);
      f('3', x + 3, y, 2, 1);
      f('2', x, y + 1, 1, 3);
      f('2', x + 3, y + 5, 6, 3);
      f('3', x + 3, y + 5, 6, 1);
      f('g', x + 4, y + 5);
      f('g', x + 7, y + 5);
      f('0', x + 3, y + 7, 6);
      if (o.mouth) {
        f('k', x + 4, y + 7, 4, 2);
        f('0', x + 3, y + 9, 6);
      }
      for (const [i, wx] of [[x + 1, x], [x + 6, x + 5]]) {
        if (eye === 1) {
          f('s', i, y + 3, 2);
        } else if (eye === 2) {
          f('e', wx, y + 3);
          f('e', wx + 1, y + 2);
          f('e', wx + 2, y + 3);
        } else if (eye === 3) {
          for (const [a, b] of [[0, 2], [2, 2], [1, 3], [0, 4], [2, 4]]) f('e', wx + a, y + b);
        } else if (eye === 4) {
          f('w', i, y + 1, 2, 3);
          f('E', i, y + 2, 2, 2);
        } else if (eye === 5) {
          f('s', i, y + 2, 2);
          f('E', i, y + 3, 2);
        } else {
          f('e', i, y + 2, 2);
          f('E', i, y + 3, 2);
        }
      }
    };
    if (pose === 3) {
      eye = 1;
      f('1', 2, 10, 12, 5);
      f('2', 3, 9, 10, 1);
      for (const x of [4, 6, 8, 10]) f('g', x, 8);
      f('0', 2, 14, 12);
      wing([9, 10], [5, 7], [1, 12], [7, 13]);
      head(12, 7);
      f('1', 4, 15, 9);
      f('2', 4, 15, 9);
      for (const x of [5, 8, 11]) f('g', x, 14);
    } else {
      const fly = pose < 3;
      const tip = [0, -3, 2][o.tail || 0];
      const mid = [0, -1, 1][o.tail || 0];
      f('1', 0, 7 + tip, 2, 2);
      f('1', 2, 8 + mid, 2, 2);
      f('1', 4, 9, 3, 2);
      f('g', 0, 6 + tip);
      f('g', 2, 7 + mid);
      f('g', 4, 8);
      f('2', 2, 8 + mid);
      f('1', 7, 9, 8, 5);
      f('2', 7, 9, 8, 1);
      f('0', 8, 13, 6);
      for (const x of [8, 10, 12]) f('g', x, 8);
      f('1', 7, 14, 2, fly ? 1 : 2);
      f('1', 12, 14, 2, fly ? 1 : 2);
      if (!fly) {
        f('g', 8, 15);
        f('g', 13, 15);
      }
      f('2', 13, 9, 2, 3);
      const wingArgs = [
        [[7, 1], [0, 0], [2, 7]],
        [[5, 5], [-2, 8], [4, 11]],
        [[7, 14], [0, 14], [6, 17]],
        null,
        [[6, 4], [0, 9], [5, 12]],
        [[7, 1], [0, 1], [3, 8]],
      ][pose];
      wing([10, 10], wingArgs[0], wingArgs[1], wingArgs[2]);
      head(13 + hx, 3 + hy);
    }
    const cv = mkc(GW, GH);
    const g = cv.getContext('2d');
    G.forEach((row, y) => {
      row.forEach((k, x) => {
        if (k) {
          R(g, DC[k], x, y);
        } else if (
          [
            [0, 1],
            [1, 0],
            [0, -1],
            [-1, 0],
          ].some(([i, j]) => G[y + j] && G[y + j][x + i])
        ) {
          R(g, DC.o, x, y);
        }
      });
    });
    cv.mask = G.map((row) => row.map(Boolean));
    return cv;
  }

  const _poses = new Map();
  function dragonFrame(pose, eye, o) {
    const key = [pose, eye, o.hx, o.hy, o.tail, o.mouth].join();
    if (!_poses.has(key)) _poses.set(key, makeDragonSprite(pose, eye, o));
    return _poses.get(key);
  }

  let _DR = null;
  function getDR() {
    if (!_DR) {
      _DR = [0, 1, 2, 3, 4].map((p) => [makeDragonSprite(p, 0), makeDragonSprite(p, 1)]);
    }
    return _DR;
  }

  function putDragon(g, pose, x, y, shut, flip, zoom) {
    const z = zoom || 1;
    const DR = getDR();
    g.save();
    g.imageSmoothingEnabled = false;
    g.translate(Math.round(x) + (flip ? 26 * z : 0), Math.round(y));
    g.scale(flip ? -z : z, z);
    g.drawImage(DR[pose][shut ? 1 : 0], 0, 0);
    g.restore();
  }

  function drawGem(g, x, y, A, D, r) {
    const rad = r === undefined ? 7 : r;
    for (let q = -rad; q <= rad; q++) {
      const l = Math.round((rad - Math.abs(q)) * 0.8);
      R(g, D, x - l, y + q, l * 2 + 1, 1);
      if (l > 1) R(g, q < 0 ? A : D, x - l + 1, y + q, l, 1);
    }
    R(g, '#fff', x - 1, y - 2, 2, 3);
  }

  function drawEyeSprite(g, on, opts) {
    const cx = opts && opts.cx !== undefined ? opts.cx : 7;
    const cy = opts && opts.cy !== undefined ? opts.cy : 7;
    const scale = opts && opts.scale !== undefined ? opts.scale : 1;
    const lookX = opts && opts.lookX !== undefined ? opts.lookX : 0;
    const wink = Boolean(opts && opts.wink);
    const open = on && !wink;
    if (!opts || opts.clear !== false) g.clearRect(0, 0, g.canvas.width, g.canvas.height);
    const P = (k, x, y, w, h) => {
      const ww = w === undefined ? 1 : w;
      const hh = h === undefined ? 1 : h;
      R(g, k, cx + x * scale, cy + y * scale, ww * scale, hh * scale);
    };
    for (let y = -6; y <= 6; y++) {
      const w = EW[y + 6];
      const u = EW[y + 5] || 0;
      const d = EW[y + 7] || 0;
      for (let x = -w; x <= w; x++) {
        const a = Math.abs(x);
        const edge = a === w || a > u || a > d;
        const r = Math.hypot(x, y);
        const k = on
          ? edge
            ? '#2f8577'
            : r > 4.9
            ? '#6fd3b4'
            : y < -2
            ? '#8fe07a'
            : y > 1
            ? '#e2ff9a'
            : '#b9f27c'
          : edge
          ? '#4b3d78'
          : y < -3
          ? '#a792d8'
          : '#8671bb';
        P(k, x, y);
      }
    }
    if (open) {
      PU.forEach((row, y) => {
        for (let x = 0; x < row.length; x++) {
          if (row[x] === '#') P(y > 3 ? '#1f6b52' : '#123b35', x - 2 + lookX, y - 3);
        }
      });
      P('#ffffff', -2 + lookX, -3, 2, 2);
      P('#ffffff', 1 + lookX, 1);
      P('#8ff5c8', lookX, 2);
    } else {
      const k = on ? '#123b35' : '#2a1f4d';
      const y = on ? 0 : 1;
      P(k, -3, y);
      P(k, -2, y + 1);
      P(k, -1, y + 2, 3, 1);
      P(k, 2, y + 1);
      P(k, 3, y);
    }
    const blush = on ? '#ff9fc8' : '#c98ac9';
    P(blush, -5, 2, 2, 1);
    P(blush, 4, 2, 2, 1);
  }

  function makeSlabDataUrl(w, h) {
    const c = mkc(w, h);
    const g = c.getContext('2d');
    for (let y = 0; y < h; y += 2) {
      for (let x = 0; x < w; x += 2) {
        if ((x < 2 || x >= w - 2) && (y < 2 || y >= h - 2)) continue;
        const n = hs(x + w, y);
        R(
          g,
          y >= h - 2 ? '#786a80' : y < 2 ? '#f7f5c4' : n > 0.86 ? '#cfc98d' : '#e6e3a6',
          x,
          y,
          2,
          2
        );
      }
    }
    return 'url(' + c.toDataURL() + ')';
  }

  function buildMainBg() {
    const bgCanvas = mkc(W, H);
    const b = bgCanvas.getContext('2d');
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const v =
          sm(x * 0.014 + 3, y * 0.02) * 0.6 + sm(x * 0.04, y * 0.05 + 9) * 0.4;
        const band = Math.exp(-Math.pow((y - 95 - (x - 160) * 0.18) / 75, 2));
        const k = Math.floor(v * band * 6.6 + 0.35 + BY[(x & 3) + (y & 3) * 4] / 16);
        R(b, SKY[Math.min(6, Math.max(0, k))], x, y);
      }
    }
    for (let y = 0; y < 230; y++) {
      for (let x = 0; x < W; x++) {
        const v = sm(x * 0.02 + 40, y * 0.03 + 7) * sm(x * 0.05, y * 0.012 + 3);
        const k =
          v * 3.1 * Math.max(0, 1 - Math.pow(Math.abs(y - 88) / 125, 2)) -
          0.8 +
          BY[(x & 3) + (y & 3) * 4] / 16 -
          0.5;
        if (k > 0.35) R(b, k > 1 ? '#2f6f86' : k > 0.7 ? '#2a4f78' : '#2b3466', x, y);
      }
    }
    island(b, 30, 112, 70, 18, 4, FAR_ST);
    island(b, 296, 96, 64, 16, 4, FAR_ST);
    island(b, 262, 66, 26, 8, 3, FAR_ST);
    island(b, 52, 84, 22, 7, 3, FAR_ST);
    island(b, 160, 152, 300, 44, 16);
    chorus(b, 24, 152, 20, 1);
    chorus(b, 294, 152, 24, 4);
    island(b, 82, 228, 132, 30, 6);
    island(b, 238, 228, 132, 30, 6);
    island(b, 54, 286, 64, 22, 17);
    island(b, 123, 286, 64, 22, 17);
    ridge(b, W, H);
    return bgCanvas;
  }

  function layoutPillars(accounts, page) {
    const list = Array.isArray(accounts) ? accounts : [];
    const totalPages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
    const safePage = Math.max(0, Math.min(totalPages - 1, page | 0));
    const slice = list.slice(safePage * PAGE_SIZE, safePage * PAGE_SIZE + PAGE_SIZE);
    const n = slice.length;
    const heights = [38, 52, 32, 46, 36, 50, 30, 42];
    const items = slice.map((acc, i) => {
      const g = n > 0 ? Math.min(66, 264 / n) : 66;
      const x = Math.round(160 + (i - (n - 1) / 2) * g);
      return {
        acc: acc,
        id: acc.id,
        label: acc.label || 'Account',
        x: x,
        g: g,
        h: heights[i % heights.length],
        state: acc.state || 'ready',
        progress: typeof acc.progress === 'number' ? Math.max(0, Math.min(1, acc.progress)) : null,
      };
    });
    return { items: items, page: safePage, totalPages: totalPages };
  }

  // Pure helper: dragon placement beside selected/running pillar (or page arrow when off-page).
  // Kept below every crystal (lowest crystal bottom <= 119) so it never covers any crystal for 1..8 accounts.
  function computeDragonPlacement(accounts, page, selectedId, isRunning, isCoffeeBreak) {
    const list = Array.isArray(accounts) ? accounts : [];
    const layout = layoutPillars(list, page);
    let targetPillar = null;
    for (const p of layout.items) {
      if (p.state === 'running' || p.state === 'run') {
        targetPillar = p;
        break;
      }
      if (!targetPillar && p.id === selectedId) targetPillar = p;
    }

    const dragZoom = layout.items.length >= 5 ? 1 : 1.5;
    const dragW = 26 * dragZoom;
    const dragH = 20 * dragZoom;
    const restY = dragZoom < 1.5 ? 124 : 122;

    if (targetPillar) {
      const halfStep = layout.items.length >= 5
        ? Math.max(12, Math.round(targetPillar.g * 0.38))
        : Math.round(targetPillar.g * 0.36);
      const goLeft = targetPillar.x > 215;
      const cx = goLeft
        ? Math.max(Math.ceil(dragW / 2) + 4, targetPillar.x - halfStep)
        : Math.min(W - Math.ceil(dragW / 2) - 4, targetPillar.x + halfStep);
      return {
        x: cx,
        y: restY,
        zoom: dragZoom,
        width: dragW,
        height: dragH,
        faceLeft: goLeft,
        mode: 'pillar',
        targetId: targetPillar.id,
      };
    }

    // Selected or running account is on another page: wait beside the < or > arrow leading there.
    let globalTargetIdx = list.findIndex(a => a && (a.state === 'running' || a.state === 'run'));
    if (globalTargetIdx < 0 && selectedId) {
      globalTargetIdx = list.findIndex(a => a && a.id === selectedId);
    }
    if (globalTargetIdx >= 0 && layout.totalPages > 1) {
      const targetPage = Math.floor(globalTargetIdx / PAGE_SIZE);
      if (targetPage < layout.page) {
        return {
          x: 26,
          y: 124,
          zoom: 1,
          width: 26,
          height: 20,
          faceLeft: true,
          mode: 'arrow-prev',
          targetId: list[globalTargetIdx].id,
        };
      }
      if (targetPage > layout.page) {
        return {
          x: W - 26,
          y: 124,
          zoom: 1,
          width: 26,
          height: 20,
          faceLeft: false,
          mode: 'arrow-next',
          targetId: list[globalTargetIdx].id,
        };
      }
    }

    // No target account at all (empty state fallback).
    return {
      x: 160,
      y: restY,
      zoom: 1.5,
      width: 39,
      height: 30,
      faceLeft: false,
      mode: 'center',
      targetId: null,
    };
  }

  function createScene(canvas, headerCanvas, onHover) {
    const c = canvas.getContext('2d');
    const hc = headerCanvas ? headerCanvas.getContext('2d') : null;
    const bgCanvas = buildMainBg();

    let state = {
      accounts: [],
      page: 0,
      selected: null,
      run: null,
      toggles: [false, true, false],
      reducedMotion: false,
      coffeeBreak: false,
    };

    const EO = [0, 1, 0];
    let lookX = 0;
    let lastTs = 0;
    let rafId = null;
    let destroyed = false;
    let prevStates = {};
    let renderCount = 0;

    function glow(k, x, y, rx, ry, a) {
      for (let q = 4; q > 0; q--) {
        c.globalAlpha = a / 3;
        const ryy = (ry * q) / 4;
        for (let j = -ryy; j <= ryy; j += 2) {
          const l = ((rx * q) / 4) * Math.sqrt(Math.max(0, 1 - Math.pow(j / (ryy + 0.01), 2)));
          R(c, k, x - l, y + j, l * 2, 2);
        }
      }
      c.globalAlpha = 1;
    }

    const mascot =
      global.OuterIslandsMascot && global.OuterIslandsEndermen
        ? global.OuterIslandsMascot.create({
            R: R,
            GL: GL,
            glow: glow,
            sprite: dragonFrame,
            hs: hs,
            endermen: global.OuterIslandsEndermen.create({ R: R }),
          })
        : null;
    let pointer = null;
    let lastHot = false;
    let stillTimer = null;

    function crystalY(p, i, t) {
      return 152 - p.h - 12 + Math.round(Math.sin(t / 420 + i) * 2);
    }

    function pillar(p, i, t) {
      const y = 152 - p.h;
      const x = p.x - 6;
      const st = GL[p.state] ? p.state : 'ready';
      const [A, D] = GL[st];

      for (let yy = 0; yy < p.h + 1; yy += 2) {
        for (let xx = 0; xx < 12; xx += 2) {
          const n = hs(xx + p.x, yy);
          R(
            c,
            xx === 0 ? '#3d2b66' : n > 0.86 ? '#6a3fa8' : n > 0.55 ? '#1f1438' : '#130b24',
            x + xx,
            y + yy,
            2,
            2
          );
        }
      }

      // Running pillar fills up from bottom to top with luminous energy.
      if ((st === 'running' || st === 'run') && p.progress !== null && p.progress > 0) {
        const fillH = Math.round(p.h * Math.max(0, Math.min(1, p.progress)));
        const fy = 152 - fillH;
        c.globalAlpha = 0.72;
        R(c, '#b45cff', x + 2, fy, 8, fillH);
        c.globalAlpha = 0.9;
        R(c, '#ff9fe8', x + 3, fy, 6, Math.min(4, fillH));
        R(c, '#fff6c9', x + 4, fy, 4, Math.min(2, fillH));
        c.globalAlpha = 1;
      }

      const by = crystalY(p, i, t);
      c.globalAlpha = 0.16;
      for (const r of [15, 11, 7]) {
        for (let q = -r; q <= r; q++) {
          const l = r - Math.abs(q);
          R(c, D, p.x - l, by + q, l * 2 + 1, 1);
        }
      }
      c.globalAlpha = 1;
      const sq = Math.abs(Math.sin(t / 900 + i));
      for (let q = -7; q <= 7; q++) {
        const l = Math.round((7 - Math.abs(q)) * (0.55 + 0.45 * sq));
        R(c, D, p.x - l, by + q, l * 2 + 1, 1);
        if (l > 1) R(c, q < 0 ? A : D, p.x - l + 1, by + q, l, 1);
      }
      R(c, '#fff', p.x - 1, by - 2, 2, 3);
      R(c, A, x + 3, y - 2, 6, 2);
    }

    function portal(cx, cy, t, hot) {
      for (let y = -12; y <= 12; y++) {
        const l = Math.round(46 * Math.sqrt(Math.max(0, 1 - (y * y) / 150)));
        if (l > 0) R(c, y < 0 ? '#4f8a78' : '#c9c58a', cx - l, cy + y, l * 2, 1);
      }
      for (let i = 0; i < 12; i++) {
        const a = (i / 12) * 6.283 + 0.26;
        const x = cx + Math.cos(a) * 42;
        const y = cy + Math.sin(a) * 10;
        R(c, '#2f6f61', x - 3, y - 2, 6, 4);
        R(c, hot || i % 12 < 9 ? '#9dffe0' : '#1d3b36', x - 1, y - 2, 3, 2);
      }
      for (let y = -8; y <= 8; y++) {
        const l = Math.round(37 * Math.sqrt(Math.max(0, 1 - (y * y) / 74)));
        if (l > 0) R(c, '#070312', cx - l, cy + y, l * 2, 1);
      }
      for (let i = 0; i < 70; i++) {
        const s = 1 + (i % 3);
        const r = (hs(i, cx) + t * (hot ? 0.00022 : 0.00006) * s) % 1;
        const a = hs(i, 7) * 6.283 + t * 0.0002 * (hot ? 4 : 1);
        const x = cx + Math.cos(a) * r * 35;
        const y = cy + Math.sin(a) * r * 7;
        R(c, PC[i % 5], x, y, s > 2 ? 2 : 1, 1);
      }
      for (let i = 0; i < (hot ? 22 : 7); i++) {
        const f = (hs(i, 3) + t * 0.0003) % 1;
        c.globalAlpha = 1 - f;
        R(c, PC[i % 3], cx - 34 + hs(i, cx) * 68, cy - f * (hot ? 46 : 22), 1, 2);
      }
      c.globalAlpha = 1;
    }

    function skyFx(t) {
      for (let i = 0; i < 84; i++) {
        const a = (i / 84) * 6.283 + t * 0.00003;
        const r0 = 44 + (i % 2) * 3;
        const r1 = 58 + 8 * sm(i * 0.6, t * 0.0004);
        c.globalAlpha = 0.28 + 0.2 * Math.sin(t / 1600 + i * 0.4);
        for (let d = r0; d < r1; d += 1.5) {
          R(
            c,
            i % 7 === 0 ? '#7ef0cd' : i % 3 ? '#a970ff' : '#ff9fe0',
            160 + Math.cos(a) * d * 1.5,
            54 + Math.sin(a) * d * 0.78
          );
        }
      }
      for (let x = 0; x < W; x += 4) {
        const p = Math.sin(x * 0.021 + t * 0.0002) + Math.sin(x * 0.047 - t * 0.00031);
        const h = 26 + p * 13;
        const y = 92 + Math.sin(x * 0.018 + t * 0.00025) * 15;
        for (let k = 0; k < 3; k++) {
          const al = (0.05 + 0.035 * p) * (3 - k) * 0.6;
          if (al > 0) {
            c.globalAlpha = al;
            R(c, k ? '#a970ff' : '#5fe3c4', x, y - (h * (k + 1)) / 3, 4, h / 3);
          }
        }
      }
      c.globalAlpha = 1;
      const sh = t % 7000;
      if (!state.reducedMotion && sh < 700) {
        for (let i = 0; i < 14; i++) {
          c.globalAlpha = 1 - i / 14;
          R(c, '#fff6c9', 250 - sh * 0.2 + i * 2, 18 + sh * 0.09 - i, 2, 1);
        }
      }
      c.globalAlpha = 1;
    }

    function chain(x, y, h) {
      for (let i = 0; i < h; i += 3) {
        R(c, '#8f7bbf', x, y + i, 2, 2);
        R(c, '#51436e', x + ((i / 3) & 1 ? 1 : 0), y + i + 2, 1, 1);
      }
    }

    function drawSwitchEye(i, cx, cy, on, t) {
      const target = on ? 1 : 0;
      EO[i] = state.reducedMotion ? target : EO[i] + (target - EO[i]) * 0.3;
      const wink = !state.reducedMotion && on && (t + i * 900) % 4200 < 150;
      const bob = state.reducedMotion
        ? 0
        : Math.round(Math.sin(t / (on ? 380 : 900) + i) * (on ? 1 : 0.6));
      const sx = Math.max(-1, Math.min(1, Math.round(lookX / 3)));
      const y = cy + bob;
      if (on) glow('#7ef0cd', cx, y, 23, 19, 0.13 * EO[i]);
      drawEyeSprite(c, on, { cx: cx - 1, cy: y - 1, scale: 2, lookX: sx, wink: wink, clear: false });
      if (on && !state.reducedMotion) {
        for (let q = 0; q < 4; q++) {
          const f = (hs(q, i + 2) + t * 0.00035) % 1;
          c.globalAlpha = 1 - f;
          const x = cx - 14 + hs(q, 9) * 28;
          const sy = y + 4 - f * 24;
          R(c, '#ffd6f2', x, sy - 1, 1, 3);
          R(c, '#ffd6f2', x - 1, sy, 3, 1);
        }
        c.globalAlpha = 1;
      }
    }

    function drawFrame(t) {
      renderCount++;
      c.drawImage(bgCanvas, 0, 0);
      skyFx(t);
      for (let i = 0; i < 90; i++) {
        const x = hs(i, 1) * W;
        const y = (hs(i, 2) * H + (state.reducedMotion ? 0 : t * 0.0012 * (1 + (i % 3)))) % H;
        if ((y > 146 && y < 186) || (y > 222 && y < 250)) continue;
        c.globalAlpha = state.reducedMotion
          ? 0.55
          : 0.35 + 0.6 * Math.abs(Math.sin(t / 900 + i));
        R(c, PC[i % 5], x, y, i % 9 ? 1 : 2, i % 9 ? 1 : 2);
      }
      c.globalAlpha = 1;

      const layout = layoutPillars(state.accounts, state.page);
      const isRunning = Boolean(state.run);
      if (mascot) {
        mascot.step(t, {
          layout: layout,
          placement: computeDragonPlacement(
            state.accounts,
            state.page,
            state.selected,
            isRunning,
            Boolean(state.coffeeBreak)
          ),
          run: isRunning,
          coffee: Boolean(state.coffeeBreak),
          reduced: state.reducedMotion,
          pointer: pointer,
          crystalY: (p) => crystalY(p, layout.items.indexOf(p), t),
        });
        mascot.draw(c, t, true);
      }
      layout.items.forEach((p, i) => {
        const st = GL[p.state] ? p.state : 'ready';
        glow(GL[st][1], p.x, 154, 15, 5, 0.16);
        pillar(p, i, t);
      });
      if (mascot) {
        mascot.draw(c, t, false);
        const hot = Boolean(pointer && mascot.hit(pointer.x, pointer.y));
        if (hot !== lastHot) {
          lastHot = hot;
          if (onHover) onHover(hot);
        }
      }

      glow('#3fcf9f', 82, 232, 56, 15, state.run === 'one' ? 0.3 : 0.1);
      glow('#3fcf9f', 238, 232, 56, 15, state.run === 'all' ? 0.3 : 0.1);
      portal(82, 228, t, state.run === 'one');
      portal(238, 228, t, state.run === 'all');
      chain(40, 243, 15);
      chain(196, 243, 15);

      for (let i = 0; i < 34; i++) {
        const f = (hs(i, 5) + (state.reducedMotion ? 0 : t * 0.00006 * (1 + (i % 3)))) % 1;
        c.globalAlpha = Math.sin(f * 3.14) * 0.8;
        R(
          c,
          PC[i % 3],
          hs(i, 8) * W + (state.reducedMotion ? 0 : Math.sin(t / 900 + i) * 5),
          H - f * 120,
          1 + (i % 4 === 0 ? 1 : 0),
          1 + (i % 4 === 0 ? 1 : 0)
        );
      }
      c.globalAlpha = 1;

      drawSwitchEye(0, 41, 270, Boolean(state.toggles[0]), t);
      drawSwitchEye(1, 197, 270, Boolean(state.toggles[1]), t);
      drawSwitchEye(2, 197, 299, Boolean(state.toggles[2]), t);

      if (hc) {
        hc.clearRect(0, 0, 26, 20);
        putDragon(
          hc,
          isRunning && !state.reducedMotion ? [0, 1, 2, 1][((t / 110) | 0) % 4] : 4,
          0,
          0,
          !state.reducedMotion && t % 3400 < 150,
          false,
          1
        );
      }
    }

    function loop(t) {
      if (destroyed || state.reducedMotion || document.hidden) {
        rafId = null;
        return;
      }
      if (!lastTs || t - lastTs >= FRAME_INTERVAL_MS) {
        lastTs = t;
        drawFrame(t);
      }
      rafId = requestAnimationFrame(loop);
    }

    function ensureLoop() {
      if (destroyed || state.reducedMotion || document.hidden) {
        if (rafId !== null) {
          cancelAnimationFrame(rafId);
          rafId = null;
        }
        return;
      }
      if (rafId === null) {
        lastTs = 0;
        rafId = requestAnimationFrame(loop);
      }
    }

    function onVisibility() {
      if (document.hidden) {
        if (rafId !== null) {
          cancelAnimationFrame(rafId);
          rafId = null;
        }
      } else {
        drawFrame(performance.now());
        ensureLoop();
      }
    }
    document.addEventListener('visibilitychange', onVisibility);

    function setState(next) {
      const accounts = Array.isArray(next.accounts) ? next.accounts : state.accounts;
      for (const acc of accounts) {
        const prev = prevStates[acc.id];
        if (prev !== acc.state) {
          if (mascot && prev === 'running' && (acc.state === 'done' || acc.state === 'failed')) {
            mascot.event(acc.state, acc.id);
          }
          prevStates[acc.id] = acc.state;
        }
      }
      state = Object.assign({}, state, next);
      if (state.reducedMotion) {
        if (rafId !== null) {
          cancelAnimationFrame(rafId);
          rafId = null;
        }
        drawFrame(0);
      } else {
        drawFrame(performance.now());
        ensureLoop();
      }
    }

    function setLookX(v) {
      lookX = Math.max(-4, Math.min(4, v | 0));
    }

    // Scene coordinates (320x400), or null when the pointer leaves.
    function setPointer(x, y) {
      const leaving = x === null || x === undefined;
      pointer = leaving ? null : { x: x, y: y };
      if (!leaving && !state.reducedMotion && mascot) mascot.stir();
      lastHot = Boolean(pointer && mascot && mascot.hit(x, y));
      return lastHot;
    }

    // Returns true when the click landed on the dragon or an Enderman.
    function pokeAt(x, y) {
      if (!mascot || !mascot.hit(x, y)) return false;
      mascot.poke(x, y);
      if (state.reducedMotion) {
        drawFrame(0);
        clearTimeout(stillTimer);
        stillTimer = setTimeout(() => {
          mascot.clearStillFace();
          if (!destroyed && state.reducedMotion) drawFrame(0);
        }, 1200);
      }
      return true;
    }

    function destroy() {
      destroyed = true;
      clearTimeout(stillTimer);
      if (rafId !== null) cancelAnimationFrame(rafId);
      document.removeEventListener('visibilitychange', onVisibility);
    }

    return {
      setState: setState,
      setLookX: setLookX,
      setPointer: setPointer,
      pokeAt: pokeAt,
      mascot: mascot,
      getState: () => state,
      getRenderCount: () => renderCount,
      layoutPillars: () => layoutPillars(state.accounts, state.page),
      renderOnce: (t) => drawFrame(t || 0),
      destroy: destroy,
    };
  }

  global.EndSprites = {
    W: W,
    H: H,
    PAGE_SIZE: PAGE_SIZE,
    GL: GL,
    PC: PC,
    hs: hs,
    R: R,
    sm: sm,
    island: island,
    chorus: chorus,
    drawWindowSky: drawWindowSky,
    drawGround: drawGround,
    putDragon: putDragon,
    drawGem: drawGem,
    drawEyeSprite: drawEyeSprite,
    makeSlabDataUrl: makeSlabDataUrl,
    makeDragonSprite: makeDragonSprite,
    layoutPillars: layoutPillars,
  };

  global.OuterIslandsScene = {
    createScene: createScene,
    layoutPillars: layoutPillars,
    computeDragonPlacement: computeDragonPlacement,
    PAGE_SIZE: PAGE_SIZE,
  };
})(window);
