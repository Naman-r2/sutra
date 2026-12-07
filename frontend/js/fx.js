// What drifts in the air of a scene: dust, rain, snow, fog, embers, fireflies, stars.
const KINDS = {
  dust:      { n: 70,  size: [0.6, 1.8], vx: [-6, 6],    vy: [-5, 3],     color: '255,240,210', alpha: [0.15, 0.5] },
  rain:      { n: 260, size: [0.8, 1.3], vx: [-60, -40], vy: [620, 900],  color: '190,210,240', alpha: [0.18, 0.4], streak: 16 },
  snow:      { n: 140, size: [1, 3],     vx: [-18, 18],  vy: [22, 60],    color: '255,255,255', alpha: [0.35, 0.85], sway: 1 },
  fog:       { n: 16,  size: [220, 420], vx: [6, 18],    vy: [-1, 1],     color: '205,215,230', alpha: [0.04, 0.10], soft: 1 },
  embers:    { n: 60,  size: [1, 2.6],   vx: [-14, 14],  vy: [-70, -25],  color: '255,150,60',  alpha: [0.4, 0.95], sway: 1, glow: 1 },
  fireflies: { n: 36,  size: [1.4, 2.6], vx: [-12, 12],  vy: [-10, 10],   color: '200,255,130', alpha: [0.2, 0.95], sway: 1, glow: 1, blink: 1 },
  stars:     { n: 150, size: [0.5, 1.5], vx: [0, 0],     vy: [0, 0],      color: '255,255,255', alpha: [0.2, 0.95], blink: 1, top: 0.62 },
};
const rnd = (a, b) => a + Math.random() * (b - a);

export class Air {
  constructor(canvas) {
    this.c = canvas;
    this.x = canvas.getContext('2d');
    this.parts = [];
    this.kind = 'clear';
    this.fade = 0;
    this.still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.resize = this.resize.bind(this);
    this.tick = this.tick.bind(this);
    addEventListener('resize', this.resize);
    this.resize();
    this.last = performance.now();
    this.raf = requestAnimationFrame(this.tick);
  }

  resize() {
    const r = Math.min(devicePixelRatio || 1, 2);
    this.w = this.c.clientWidth; this.h = this.c.clientHeight;
    this.c.width = this.w * r; this.c.height = this.h * r;
    this.x.setTransform(r, 0, 0, r, 0, 0);
  }

  set(kind) {
    if (kind === this.kind) return;
    this.kind = kind;
    const k = KINDS[kind];
    this.parts = [];
    this.fade = 0;
    if (!k) return;
    for (let i = 0; i < k.n; i++) this.parts.push(this.spawn(k, true));
  }

  spawn(k, anywhere) {
    return {
      x: rnd(0, this.w), y: anywhere ? rnd(0, this.h * (k.top || 1)) : (k.vy[0] < 0 ? this.h + 10 : -10),
      vx: rnd(...k.vx), vy: rnd(...k.vy), s: rnd(...k.size), a: rnd(...k.alpha), t: rnd(0, 6.28),
    };
  }

  tick(now) {
    const dt = Math.min(0.05, (now - this.last) / 1000);
    this.last = now;
    const k = KINDS[this.kind], x = this.x;
    x.clearRect(0, 0, this.w, this.h);
    if (k) {
      this.fade = Math.min(1, this.fade + dt * 0.5);
      for (const p of this.parts) {
        if (!this.still) {
          p.t += dt;
          p.x += (p.vx + (k.sway ? Math.sin(p.t * 1.3) * 14 : 0)) * dt;
          p.y += p.vy * dt;
          if (p.y > this.h + 20 || p.y < -20 || p.x < -450 || p.x > this.w + 450) Object.assign(p, this.spawn(k, false), k.soft ? { x: -400 } : {});
        }
        const a = p.a * this.fade * (k.blink ? 0.5 + 0.5 * Math.sin(p.t * 2 + p.s * 9) : 1);
        if (k.soft) {
          const g = x.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.s);
          g.addColorStop(0, `rgba(${k.color},${a})`); g.addColorStop(1, `rgba(${k.color},0)`);
          x.fillStyle = g; x.fillRect(p.x - p.s, p.y - p.s, p.s * 2, p.s * 2);
        } else if (k.streak) {
          x.strokeStyle = `rgba(${k.color},${a})`; x.lineWidth = p.s;
          x.beginPath(); x.moveTo(p.x, p.y); x.lineTo(p.x + p.vx / 50, p.y + k.streak); x.stroke();
        } else {
          if (k.glow) { x.shadowColor = `rgba(${k.color},${a})`; x.shadowBlur = 10; }
          x.fillStyle = `rgba(${k.color},${a})`;
          x.beginPath(); x.arc(p.x, p.y, p.s, 0, 6.28); x.fill();
          x.shadowBlur = 0;
        }
      }
    }
    this.raf = requestAnimationFrame(this.tick);
  }

  stop() { cancelAnimationFrame(this.raf); removeEventListener('resize', this.resize); }
}
