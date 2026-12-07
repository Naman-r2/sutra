// Scene music. Three sources, best one wins:
//   1. Spotify, when connected
//   2. your own files in backend/music/<mood>/
//   3. a built-in ambient synth, so there is always something playing
import { store } from './api.js';
import { spotify } from './spotify.js';

const VOICES = {
  calm:    { root: 130.81, chord: [0, 7, 12, 16, 23],     wave: 'triangle', cut: 900,  lfo: 0.07 },
  wonder:  { root: 146.83, chord: [0, 7, 14, 18, 21],     wave: 'sine',     cut: 1900, lfo: 0.11 },
  mystery: { root: 110.00, chord: [0, 7, 10, 14, 15],     wave: 'triangle', cut: 700,  lfo: 0.05 },
  tense:   { root: 98.00,  chord: [0, 1, 7, 13],          wave: 'sawtooth', cut: 480,  lfo: 0.09, pulse: 2 },
  battle:  { root: 73.42,  chord: [0, 7, 12, 19],         wave: 'sawtooth', cut: 950,  lfo: 0.2,  pulse: 4 },
  sad:     { root: 110.00, chord: [0, 3, 7, 10, 15],      wave: 'triangle', cut: 800,  lfo: 0.05 },
  joy:     { root: 196.00, chord: [0, 4, 7, 11, 14],      wave: 'triangle', cut: 1600, lfo: 0.12 },
  dread:   { root: 55.00,  chord: [0, 6, 13],             wave: 'sawtooth', cut: 300,  lfo: 0.04, noise: 0.05 },
  romance: { root: 174.61, chord: [0, 4, 7, 11, 16],      wave: 'sine',     cut: 1200, lfo: 0.08 },
  epic:    { root: 87.31,  chord: [0, 7, 12, 16, 19, 24], wave: 'sawtooth', cut: 1100, lfo: 0.1 },
};

class Synth {
  ensure() {
    if (this.ctx) return;
    const C = window.AudioContext || window.webkitAudioContext;
    this.ctx = new C();
    this.master = this.ctx.createGain();
    this.master.gain.value = 0;
    this.master.connect(this.ctx.destination);
    // A long soft tail so plain oscillators sound like a hall, not a buzzer.
    const len = this.ctx.sampleRate * 4, buf = this.ctx.createBuffer(2, len, this.ctx.sampleRate);
    for (let ch = 0; ch < 2; ch++) { const d = buf.getChannelData(ch); for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2.6); }
    this.hall = this.ctx.createConvolver(); this.hall.buffer = buf;
    const wet = this.ctx.createGain(); wet.gain.value = 0.9;
    this.hall.connect(wet); wet.connect(this.master);
  }

  volume(v) { if (this.ctx) this.master.gain.setTargetAtTime(v, this.ctx.currentTime, 0.4); }

  play(mood) {
    this.ensure();
    if (this.ctx.state === 'suspended') this.ctx.resume();
    this.stop();
    const v = VOICES[mood] || VOICES.calm, ctx = this.ctx, now = ctx.currentTime;
    const out = ctx.createGain(); out.gain.value = 0; out.gain.setTargetAtTime(1, now, 1.6);
    const filter = ctx.createBiquadFilter(); filter.type = 'lowpass'; filter.frequency.value = v.cut; filter.Q.value = 0.6;
    const nodes = [];
    const lfo = ctx.createOscillator(), depth = ctx.createGain();
    lfo.frequency.value = v.lfo; depth.gain.value = v.cut * 0.35; lfo.connect(depth); depth.connect(filter.frequency); lfo.start(); nodes.push(lfo);
    v.chord.forEach((semi, i) => {
      for (const cents of [-7, 6]) {
        const o = ctx.createOscillator(), g = ctx.createGain();
        o.type = v.wave; o.frequency.value = v.root * Math.pow(2, semi / 12); o.detune.value = cents + i;
        g.gain.value = (v.wave === 'sawtooth' ? 0.035 : 0.07) / Math.sqrt(v.chord.length);
        // each note swells on its own slow clock, so the chord never sits still
        const sw = ctx.createOscillator(), sg = ctx.createGain(); sw.frequency.value = 0.03 + i * 0.017; sg.gain.value = g.gain.value * 0.7; sw.connect(sg); sg.connect(g.gain); sw.start();
        o.connect(g); g.connect(filter); o.start(); nodes.push(o, sw);
      }
    });
    if (v.noise) {
      const nb = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate), d = nb.getChannelData(0);
      for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
      const n = ctx.createBufferSource(), ng = ctx.createGain(), nf = ctx.createBiquadFilter();
      n.buffer = nb; n.loop = true; nf.type = 'bandpass'; nf.frequency.value = 220; ng.gain.value = v.noise;
      n.connect(nf); nf.connect(ng); ng.connect(filter); n.start(); nodes.push(n);
    }
    if (v.pulse) {
      const p = ctx.createOscillator(), pg = ctx.createGain(); p.frequency.value = v.pulse; pg.gain.value = 0.35;
      p.connect(pg); pg.connect(out.gain); p.start(); nodes.push(p);
    }
    filter.connect(out); out.connect(this.master); out.connect(this.hall);
    this.voice = { out, nodes };
  }

  stop() {
    if (!this.voice) return;
    const { out, nodes } = this.voice, now = this.ctx.currentTime;
    out.gain.cancelScheduledValues(now); out.gain.setTargetAtTime(0, now, 1.2);
    setTimeout(() => { nodes.forEach((n) => { try { n.stop(); } catch { /* already stopped */ } }); out.disconnect(); }, 6000);
    this.voice = null;
  }
}

class Files {
  constructor() { this.a = new Audio(); this.b = new Audio(); this.cur = this.a; this.vol = 0.5; [this.a, this.b].forEach((x) => { x.loop = true; x.volume = 0; }); }
  fade(el, to, ms = 2500) {
    clearInterval(el._f);
    const from = el.volume, t0 = performance.now();
    el._f = setInterval(() => {
      const k = Math.min(1, (performance.now() - t0) / ms);
      el.volume = Math.max(0, Math.min(1, from + (to - from) * k));
      if (k === 1) { clearInterval(el._f); if (to === 0) el.pause(); }
    }, 60);
  }
  play(url) {
    const next = this.cur === this.a ? this.b : this.a;
    this.fade(this.cur, 0);
    next.src = url; next.volume = 0;
    next.play().then(() => this.fade(next, this.vol)).catch(() => {});
    this.cur = next;
  }
  volume(v) { this.vol = v; if (!this.cur.paused) this.fade(this.cur, v, 300); }
  stop() { this.fade(this.a, 0, 1200); this.fade(this.b, 0, 1200); }
}

export const music = {
  synth: new Synth(), files: new Files(), library: {}, mood: null, source: 'none',
  vol: store.get('vol', 0.5), muted: store.get('muted', false), ducked: false, onChange: () => {},

  style: '',
  // The Researcher's words for this book's music, such as "dark ambient synth score".
  setStyle(style, score) { if (style !== this.style) { this.style = style; spotify.style = style; this.mood = null; } spotify.score = score || {}; },

  setup(config) {
    this.library = config.music || {};
    spotify.setup(config.spotify_client_id);
    spotify.onChange = () => { if (spotify.status === 'ready' && this.mood) this.play(this.mood, true); this.onChange(); };
  },

  // Music drops back while a line is being read aloud.
  level() { return this.muted ? 0 : this.vol * (this.ducked ? 0.35 : 1); },
  duck(on) { if (this.ducked !== on) { this.ducked = on; this.apply(); } },

  async play(mood, force) {
    if (!mood || (mood === this.mood && !force && this.source !== 'none')) return;
    this.mood = mood;
    let source = 'synth';
    if (spotify.status === 'ready' && await spotify.play(mood)) source = 'spotify';
    else if (this.library[mood]) source = 'files';
    if (mood !== this.mood) return; // a newer scene took over while we waited
    if (source !== 'spotify' && this.source === 'spotify') spotify.pause();
    if (source !== 'files') this.files.stop();
    if (source !== 'synth') this.synth.stop();
    if (source === 'files') { const list = this.library[mood]; this.files.vol = this.level(); this.files.play(list[Math.floor(Math.random() * list.length)]); }
    if (source === 'synth') { this.synth.play(mood); this.synth.volume(this.level() * 0.9); }
    if (source === 'spotify') spotify.volume(this.level());
    this.source = source;
    this.onChange();
  },

  setVolume(v) { this.vol = v; this.muted = false; store.set('vol', v); store.set('muted', false); this.apply(); },
  toggleMute() { this.muted = !this.muted; store.set('muted', this.muted); this.apply(); },
  apply() { const l = this.level(); this.synth.volume(l * 0.9); this.files.volume(l); spotify.volume(l); this.onChange(); },

  stop() { this.synth.stop(); this.files.stop(); if (this.source === 'spotify') spotify.pause(); this.mood = null; this.source = 'none'; },
};
