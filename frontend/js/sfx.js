// Sound effects, made in the browser with no files. Each one is short and
// plays once, at the paragraph where the Illustrator agent placed it.
import { store } from './api.js';

let ctx = null;
function audio() {
  if (!ctx) { const C = window.AudioContext || window.webkitAudioContext; ctx = new C(); }
  if (ctx.state === 'suspended') ctx.resume();
  return ctx;
}

function noise(seconds) {
  const c = audio(), buf = c.createBuffer(1, c.sampleRate * seconds, c.sampleRate), d = buf.getChannelData(0);
  for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  const n = c.createBufferSource(); n.buffer = buf;
  return n;
}

// A gain that rises, holds and falls. Everything is routed through one of these.
function shape(out, at, attack, hold, release, peak) {
  const c = audio(), g = c.createGain();
  g.gain.setValueAtTime(0.0001, at);
  g.gain.exponentialRampToValueAtTime(peak, at + attack);
  g.gain.setValueAtTime(peak, at + attack + hold);
  g.gain.exponentialRampToValueAtTime(0.0001, at + attack + hold + release);
  g.connect(out);
  return g;
}

function filtered(type, freq, q = 1) {
  const f = audio().createBiquadFilter(); f.type = type; f.frequency.value = freq; f.Q.value = q;
  return f;
}

function thump(out, at, freq, len, peak) {
  const c = audio(), o = c.createOscillator();
  o.frequency.setValueAtTime(freq, at); o.frequency.exponentialRampToValueAtTime(Math.max(20, freq * 0.4), at + len);
  o.connect(shape(out, at, 0.005, 0.01, len, peak)); o.start(at); o.stop(at + len + 0.1);
}

function hiss(out, at, len, type, freq, q, peak, attack = 0.02) {
  const n = noise(len + 0.2), f = filtered(type, freq, q);
  n.connect(f); f.connect(shape(out, at, attack, Math.max(0.01, len * 0.4), len * 0.6, peak)); n.start(at); n.stop(at + len + 0.2);
  return f;
}

const MAKE = {
  rain: (o, t) => { hiss(o, t, 5, 'highpass', 1800, 0.5, 0.16, 1.2); hiss(o, t, 5, 'bandpass', 600, 0.6, 0.07, 1.2); },
  thunder: (o, t) => { hiss(o, t, 3.5, 'lowpass', 160, 0.7, 0.9, 0.05); hiss(o, t + 0.25, 2.6, 'lowpass', 90, 0.7, 0.7, 0.3); thump(o, t, 60, 1.6, 0.5); },
  wind: (o, t) => { const f = hiss(o, t, 5, 'bandpass', 400, 3, 0.35, 1.5); f.frequency.linearRampToValueAtTime(900, t + 2.5); f.frequency.linearRampToValueAtTime(350, t + 5); },
  fire: (o, t) => { hiss(o, t, 4.5, 'lowpass', 500, 0.6, 0.12, 0.8); for (let i = 0; i < 26; i++) hiss(o, t + Math.random() * 4.2, 0.03 + Math.random() * 0.04, 'highpass', 2500, 0.8, 0.12 + Math.random() * 0.15, 0.003); },
  waves: (o, t) => { for (let i = 0; i < 2; i++) { const f = hiss(o, t + i * 3, 3.2, 'lowpass', 500, 0.5, 0.3, 1.4); f.frequency.linearRampToValueAtTime(1600, t + i * 3 + 1.5); f.frequency.linearRampToValueAtTime(400, t + i * 3 + 3.2); } },
  heartbeat: (o, t) => { for (let i = 0; i < 4; i++) { thump(o, t + i * 0.85, 70, 0.16, 0.9); thump(o, t + i * 0.85 + 0.22, 55, 0.2, 0.6); } },
  bell: (o, t) => { [1, 2.01, 2.76, 4.07, 5.4].forEach((m, i) => { const c = audio(), osc = c.createOscillator(); osc.frequency.value = 330 * m; osc.connect(shape(o, t, 0.005, 0.02, 3.4 - i * 0.5, 0.22 / (i + 1))); osc.start(t); osc.stop(t + 4); }); },
  knock: (o, t) => { [0, 0.22, 0.44].forEach((d) => { thump(o, t + d, 180, 0.08, 0.7); hiss(o, t + d, 0.05, 'bandpass', 900, 2, 0.25, 0.003); }); },
  footsteps: (o, t) => { for (let i = 0; i < 5; i++) { thump(o, t + i * 0.5, i % 2 ? 95 : 110, 0.09, 0.45); hiss(o, t + i * 0.5, 0.07, 'lowpass', 700, 1, 0.12, 0.004); } },
  clock: (o, t) => { for (let i = 0; i < 6; i++) hiss(o, t + i * 0.5, 0.025, 'bandpass', i % 2 ? 2400 : 3200, 6, 0.5, 0.002); },
  bang: (o, t) => { hiss(o, t, 0.5, 'lowpass', 2200, 0.5, 1, 0.003); thump(o, t, 140, 0.5, 1); },
  whoosh: (o, t) => { const f = hiss(o, t, 0.9, 'bandpass', 300, 1.5, 0.5, 0.3); f.frequency.exponentialRampToValueAtTime(3200, t + 0.7); },
};

export const sfx = {
  on: store.get('sfx', true),
  names: Object.keys(MAKE),
  toggle() { this.on = !this.on; store.set('sfx', this.on); },
  play(name, volume = 0.5) {
    if (!this.on || !MAKE[name] || volume <= 0) return false;
    try {
      const c = audio(), out = c.createGain();
      out.gain.value = Math.min(1, volume * 1.3);
      out.connect(c.destination);
      MAKE[name](out, c.currentTime + 0.05);
      setTimeout(() => out.disconnect(), 8000);
      return true;
    } catch { return false; }
  },
};
