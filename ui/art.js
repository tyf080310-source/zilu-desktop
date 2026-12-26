// ZiluArt — slow generative "breathing rings" canvas around the home countdown.
// Canvas 2D, <= 40 fps, pauses when the page is hidden, the canvas is detached
// or motion is disabled. Palette is read from CSS custom properties so it
// follows light / dark themes automatically.
window.ZiluArt = (() => {
  let handle = null;

  function create(canvas, opts) {
    const ctx = canvas.getContext('2d');
    const state = {
      running: !!opts.running,
      progress: clamp01(opts.progress),
      reduced: !!opts.reduced,
    };
    const centerEl = opts.centerEl || canvas;
    const palette = { line: '37,37,34', gold: '180,154,112' };
    let W = 1, H = 1, cx = 0, cy = 0, R = 0, dpr = 1;
    let t = 0, last = 0, raf = 0, alive = true, ro = null;
    let dust = [];
    const N = 96;

    function clamp01(v) { return Math.max(0, Math.min(1, Number(v) || 0)); }

    function readPalette() {
      const cs = getComputedStyle(document.documentElement);
      palette.line = (cs.getPropertyValue('--art-line').trim() || palette.line).replace(/^#/, '');
      palette.gold = (cs.getPropertyValue('--art-gold').trim() || palette.gold).replace(/^#/, '');
      if (!palette.line.includes(',')) palette.line = '37,37,34';
      if (!palette.gold.includes(',')) palette.gold = '180,154,112';
    }

    function measure() {
      const r = canvas.getBoundingClientRect();
      if (r.width < 8 || r.height < 8) return false;
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      W = r.width; H = r.height;
      const pw = Math.round(W * dpr), ph = Math.round(H * dpr);
      if (canvas.width !== pw || canvas.height !== ph) { canvas.width = pw; canvas.height = ph; }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const c = centerEl.getBoundingClientRect();
      cx = c.left - r.left + c.width / 2;
      cy = c.top - r.top + c.height / 2;
      R = Math.max(40, Math.min(c.width, c.height) / 2 * 0.955);
      if (!dust.length) {
        let seed = 20261225;
        const rnd = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
        for (let i = 0; i < 34; i++) {
          dust.push({
            a: rnd() * Math.PI * 2,
            r: 0.88 + rnd() * 0.34,
            s: (0.028 + rnd() * 0.05) * (rnd() < 0.5 ? -1 : 1),
            size: 0.5 + rnd() * 1.0,
            ph: rnd() * 6.283,
            al: 0.35 + rnd() * 0.55,
          });
        }
      }
      return true;
    }

    function draw() {
      if (W < 8) return;
      ctx.clearRect(0, 0, W, H);
      const p = state.progress;
      const gold = palette.gold, line = palette.line;
      const R0 = R * (1 - 0.045 * p);

      // Soft interior glow — the only large area of colour.
      const g = ctx.createRadialGradient(cx, cy, R0 * 0.18, cx, cy, R0 * 1.32);
      g.addColorStop(0, `rgba(${gold},${0.05 + 0.045 * p})`);
      g.addColorStop(0.55, `rgba(${gold},${0.018 + 0.02 * p})`);
      g.addColorStop(1, `rgba(${gold},0)`);
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(cx, cy, R0 * 1.32, 0, Math.PI * 2);
      ctx.fill();

      // Slow breathing closed curves (periods 11–24 s, never spinning).
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      const breathe = 1 + 0.011 * Math.sin(t / 3.1);
      for (let k = 0; k < 6; k++) {
        const base = R0 * (0.845 + k * 0.036) * breathe;
        const amp = (0.036 - 0.0035 * k) * (1 - 0.42 * p) * (0.82 + 0.18 * Math.sin(t / (13 + k * 2.6) + k * 1.3));
        const ph1 = t * (0.10 + k * 0.012) + k * 1.7;
        const ph2 = -t * (0.064 + k * 0.008) + k * 0.9;
        const ph3 = t * 0.043 + k * 2.3;
        ctx.beginPath();
        for (let i = 0; i <= N; i++) {
          const th = (i / N) * Math.PI * 2;
          const wob = Math.sin(th * 3 + ph1) * 0.5
            + Math.sin(th * 5 + ph2) * 0.27
            + Math.sin(th * 2 + ph3) * 0.34
            + Math.sin(th * 7 - ph1 * 0.6 + k) * 0.10;
          const rr = base * (1 + amp * wob);
          const x = cx + Math.cos(th) * rr, y = cy + Math.sin(th) * rr;
          if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
        }
        ctx.closePath();
        const isGold = k === 1 || k === 4;
        ctx.strokeStyle = `rgba(${isGold ? gold : line},${isGold ? 0.26 + 0.14 * p : 0.07 + 0.012 * k})`;
        ctx.lineWidth = isGold ? 1 : 0.8;
        ctx.stroke();
      }

      // Dial: 60 faint ticks, one revolution per ~17 min (feels almost still).
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(t * 0.006);
      ctx.beginPath();
      for (let i = 0; i < 60; i++) {
        const a = (i / 60) * Math.PI * 2;
        const r1 = R0 * 1.085, r2 = r1 + (i % 5 === 0 ? 6 : 3);
        ctx.moveTo(Math.cos(a) * r1, Math.sin(a) * r1);
        ctx.lineTo(Math.cos(a) * r2, Math.sin(a) * r2);
      }
      ctx.strokeStyle = `rgba(${line},0.17)`;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.restore();

      // Hairline orbit + focus progress arc.
      ctx.beginPath();
      ctx.arc(cx, cy, R0, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(${line},0.13)`;
      ctx.lineWidth = 1;
      ctx.stroke();
      if (state.running) {
        // faint remaining track, then the travelled progress arc
        ctx.beginPath();
        ctx.arc(cx, cy, R0, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2);
        ctx.strokeStyle = `rgba(${gold},0.22)`;
        ctx.lineWidth = 2.4;
        ctx.stroke();
        if (p > 0.002) {
          ctx.beginPath();
          ctx.arc(cx, cy, R0, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * Math.min(1, p));
          ctx.strokeStyle = `rgba(${gold},0.95)`;
          ctx.lineWidth = 2.4;
          ctx.lineCap = 'round';
          ctx.stroke();
        }
      }
      // Start marker at 12 o'clock.
      ctx.beginPath();
      ctx.arc(cx, cy - R0, 2.1, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(${gold},${state.running ? 0.95 : 0.5})`;
      ctx.fill();

      // Drifting dust, far from the digits.
      for (const d of dust) {
        const ang = d.a + t * d.s * (0.75 + 0.25 * Math.sin(d.ph));
        const rr = R0 * d.r * (1 + 0.028 * Math.sin(t * 0.32 + d.ph));
        const x = cx + Math.cos(ang) * rr, y = cy + Math.sin(ang) * rr;
        const tw = 0.45 + 0.4 * Math.sin(t * 0.27 + d.ph * 2.1);
        const al = Math.max(0.05, 0.16 * d.al * tw + 0.06);
        ctx.beginPath();
        ctx.arc(x, y, d.size, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(${gold},${al})`;
        ctx.fill();
      }
    }

    function frame(now) {
      if (!alive) return;
      raf = requestAnimationFrame(frame);
      if (document.hidden || !canvas.isConnected) return;
      if (!last) last = now;
      const dt = Math.min(0.12, (now - last) / 1000);
      if (now - last < 30) return; // ~33 fps cap
      last = now;
      if (!state.reduced) t += dt;
      draw();
    }

    function start() {
      cancelAnimationFrame(raf);
      if (state.reduced) { draw(); return; }
      last = 0;
      raf = requestAnimationFrame(frame);
    }

    function stop() { cancelAnimationFrame(raf); raf = 0; }

    function onVisibility() {
      if (document.hidden) stop();
      else if (alive && canvas.isConnected) start();
    }
    function onResize() {
      if (!alive || !canvas.isConnected) return;
      readPalette();
      if (measure()) draw();
    }

    readPalette();
    measure();
    start();
    document.addEventListener('visibilitychange', onVisibility);
    if ('ResizeObserver' in window) {
      ro = new ResizeObserver(onResize);
      ro.observe(canvas);
    } else {
      window.addEventListener('resize', onResize);
    }

    return {
      update(patch = {}) {
        if (!alive) return;
        if ('running' in patch) state.running = !!patch.running;
        if ('progress' in patch) state.progress = clamp01(patch.progress);
        if ('reduced' in patch) {
          const was = state.reduced;
          state.reduced = !!patch.reduced;
          if (was !== state.reduced) { if (state.reduced) { stop(); draw(); } else start(); return; }
        }
        draw();
      },
      refresh() {
        if (!alive) return;
        readPalette();
        if (measure()) { draw(); }
      },
      destroy() {
        alive = false;
        stop();
        document.removeEventListener('visibilitychange', onVisibility);
        if (ro) { ro.disconnect(); ro = null; } else window.removeEventListener('resize', onResize);
      },
    };
  }

  return {
    mount(canvas, opts = {}) {
      if (handle) { handle.destroy(); handle = null; }
      handle = create(canvas, opts);
      return handle;
    },
    update(patch) { if (handle) handle.update(patch); },
    refresh() { if (handle) handle.refresh(); },
    destroy() { if (handle) { handle.destroy(); handle = null; } },
    get active() { return !!handle; },
  };
})();
