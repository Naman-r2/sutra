// The cute looks: which one is on, the little things that float down the page,
// the sparkles on a click, and Ito the yarn-ball cat.
const SKINS = [
  { id: 'nova', name: 'Nova (stars)', dot: 'linear-gradient(135deg,#1c2a6a,#f2c265)', bits: ['✦', '✧', '⋆', '✦', '·'], sparks: ['✦', '✧', '⋆'] },
  { id: 'sakura', name: 'Sakura', dot: 'linear-gradient(135deg,#ffd0e2,#e8457f)', bits: ['🌸', '🌸', '💮', '♥'], sparks: ['♥', '✿', '✦'] },
  { id: 'starry', name: 'Starry night', dot: 'linear-gradient(135deg,#443e80,#ff9ec7)', bits: ['✦', '✧', '⋆', '★'], sparks: ['✦', '✧', '★'] },
  { id: 'matcha', name: 'Matcha', dot: 'linear-gradient(135deg,#dcecbe,#4f9140)', bits: ['🍃', '🍃', '🌼', '🍀'], sparks: ['🍃', '✿', '✦'] },
  { id: 'midnight', name: 'Midnight (the old look)', dot: 'linear-gradient(135deg,#0f1424,#c8a45a)', bits: [], sparks: [] },
];
const html = document.documentElement;
const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
const rnd = (a, b) => a + Math.random() * (b - a);

export const isCute = () => html.classList.contains('cute');
const now = () => SKINS.find((s) => s.id === html.dataset.skin) || SKINS[0];

export function setSkin(id) {
  const s = SKINS.find((x) => x.id === id) || SKINS[0];
  html.dataset.skin = s.id;
  html.classList.toggle('cute', s.id !== 'midnight');
  try { localStorage.setItem('sutra.skin', s.id); } catch { /* private window */ }
  if (isCute()) { html.style.removeProperty('--wash'); html.style.removeProperty('--thread'); }
  floaters();
  document.querySelectorAll('.looks button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.skin === s.id)));
  dispatchEvent(new CustomEvent('skin', { detail: s.id }));
}

// ------------------------------------------------------------- the mascot
export function ito(extra = '') {
  return `<span class="ito ${extra}" aria-hidden="true"><svg viewBox="0 0 100 100">
    <path class="tail" d="M78 78 C 96 80, 98 60, 88 54" style="fill:none;stroke:var(--thread);stroke-width:5;stroke-linecap:round"/>
    <path d="M22 34 L18 8 L42 22 Z M78 34 L82 8 L58 22 Z" style="fill:var(--paper);stroke:var(--thread);stroke-width:4;stroke-linejoin:round"/>
    <circle cx="50" cy="56" r="36" style="fill:var(--paper);stroke:var(--thread);stroke-width:4"/>
    <path d="M20 44 C 40 30, 64 34, 84 50 M17 62 C 36 78, 66 82, 85 66 M34 24 C 28 46, 32 72, 46 91" style="fill:none;stroke:var(--thread);stroke-width:2;stroke-linecap:round;opacity:.28"/>
    <ellipse class="eye" cx="37" cy="54" rx="4.2" ry="5.4" style="fill:var(--vellum)"/><ellipse class="eye" cx="63" cy="54" rx="4.2" ry="5.4" style="fill:var(--vellum)"/>
    <ellipse cx="27" cy="65" rx="6" ry="3.6" style="fill:var(--thread);opacity:.35"/><ellipse cx="73" cy="65" rx="6" ry="3.6" style="fill:var(--thread);opacity:.35"/>
    <path d="M44 64 Q47 69 50 64 Q53 69 56 64" style="fill:none;stroke:var(--vellum);stroke-width:2.4;stroke-linecap:round"/>
  </svg></span>`;
}

// --------------------------------------------- things that float down the page
function floaters() {
  let box = document.querySelector('.floaters');
  if (!box) { box = document.createElement('div'); box.className = 'floaters'; box.setAttribute('aria-hidden', 'true'); document.body.prepend(box); }
  const bits = now().bits;
  if (!bits.length || calm) { box.innerHTML = ''; return; }
  const n = innerWidth < 760 ? 9 : 18;
  box.innerHTML = Array.from({ length: n }, () => {
    const d = rnd(11, 24);
    return `<i style="left:${rnd(0, 100).toFixed(1)}%;font-size:${rnd(.7, 1.5).toFixed(2)}rem;opacity:${rnd(.35, .8).toFixed(2)};--drift:${rnd(-14, 14).toFixed(0)}vw;--spin:${rnd(-360, 360).toFixed(0)}deg;animation-duration:${d.toFixed(1)}s;animation-delay:-${rnd(0, d).toFixed(1)}s">${bits[Math.floor(rnd(0, bits.length))]}</i>`;
  }).join('');
}

// ------------------------------------------------------------------ sparkles
function sparks(x, y, n) {
  const set = now().sparks;
  if (!set.length || calm) return;
  for (let i = 0; i < n; i++) {
    const s = document.createElement('i');
    const a = rnd(0, Math.PI * 2), far = rnd(26, 26 + n * 7);
    s.className = 'spark'; s.textContent = set[i % set.length];
    s.style.cssText = `left:${x - 8}px;top:${y - 10}px;color:${i % 2 ? 'var(--thread)' : 'var(--butter)'};font-size:${rnd(.7, 1.3).toFixed(2)}rem;--dx:${(Math.cos(a) * far).toFixed(0)}px;--dy:${(Math.sin(a) * far - 14).toFixed(0)}px;--rot:${rnd(-200, 200).toFixed(0)}deg`;
    document.body.append(s);
    setTimeout(() => s.remove(), 800);
  }
}

// A bigger burst from the middle of something, for happy moments.
export function burst(el, n = 16) {
  if (!el || !isCute()) return;
  const r = el.getBoundingClientRect();
  if (!r.width) return;
  sparks(r.left + r.width / 2, r.top + r.height / 2, n);
}

// ------------------------------------------------------------- look picker
function picker() {
  const el = document.createElement('div');
  el.className = 'looks'; el.setAttribute('role', 'group'); el.setAttribute('aria-label', 'Look');
  el.innerHTML = '<span>Look</span>' + SKINS.map((s) => `<button data-skin="${s.id}" title="${s.name}" aria-label="${s.name}" aria-pressed="${s.id === now().id}" style="background:${s.dot}"></button>`).join('');
  el.onclick = (e) => { const b = e.target.closest('button'); if (b) { setSkin(b.dataset.skin); burst(b, 10); } };
  document.body.append(el);
}

export function startCute() {
  picker();
  floaters();
  addEventListener('pointerdown', (e) => { if (isCute()) sparks(e.clientX, e.clientY, 5); }, { passive: true });
  let t; addEventListener('resize', () => { clearTimeout(t); t = setTimeout(floaters, 400); });
}
