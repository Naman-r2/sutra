// Read aloud. Off until the reader turns it on.
//
// Two kinds of voices:
//   natural  the server makes each line with a free neural voice and the
//            browser plays it. Sounds like an audiobook. Needs the internet
//            the first time a line is heard; after that it is kept on disk.
//   device   the voices built into the browser. Always there, sounds flatter.
// If the natural voices cannot be reached, the device ones take over by
// themselves, so reading never stops.
//
// Who reads what: one calm narrator tells the story. A man's lines are read
// by a man, a woman's by a woman, and each character keeps the same voice for
// the whole book. A chapter told as "I" is read in that person's voice.
import { store } from './api.js';

const synth = window.speechSynthesis;
const MEN = /\b(david|mark|george|guy|ryan|james|richard|ravi|hemant|andrew|brian|christopher|eric|roger|steffan|thomas|william|connor|liam|daniel|alex|fred|aaron|arthur|oliver|rishi|prabhat|madhur|male)\b/i;
const WOMEN = /\b(zira|hazel|susan|heera|kalpana|aria|jenny|sonia|libby|catherine|linda|samantha|victoria|karen|moira|tessa|ava|emma|michelle|natasha|emily|clara|neerja|swara|ana|maisie|female)\b|google us english|google हिन्दी/i;

function hash(s) { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; }
const clean = (t) => String(t || '').replace(/[◆*_#<>]/g, ' ').replace(/\s+/g, ' ').trim();
const hindi = (t) => /[ऀ-ॿ]/.test(t);

export const voice = {
  on: store.get('voice', false),
  rate: store.get('voiceRate', 1),
  kind: store.get('voiceKind', 'natural'),       // 'natural' or 'device'
  teller: store.get('voiceTeller', ''),          // the chosen natural narrator
  narrator: store.get('voiceName', ''),          // the chosen device narrator
  catalog: null, all: [], current: 0, playing: null, downUntil: 0, ready: new Map(), onChange: () => {},

  get supported() { return this.hasNatural() || (!!synth && 'SpeechSynthesisUtterance' in window); },
  hasNatural() { return !!(this.catalog && this.catalog.natural); },
  natural() { return this.hasNatural() && this.kind === 'natural' && Date.now() > this.downUntil; },

  setup(config) {
    this.catalog = (config && config.voices) || null;
    if (!synth) return;
    const read = () => { this.all = synth.getVoices(); this.onChange(); };
    read();
    synth.addEventListener('voiceschanged', read);
  },

  toggle() { this.on = !this.on; store.set('voice', this.on); if (!this.on) this.stop(); this.onChange(); },
  setRate(r) { this.rate = r; store.set('voiceRate', r); if (this.playing) this.playing.playbackRate = r; },
  setKind(k) { this.kind = k; this.downUntil = 0; store.set('voiceKind', k); this.onChange(); },
  setNarrator(id) {
    if (this.natural()) { this.teller = id; store.set('voiceTeller', id); } else { this.narrator = id; store.set('voiceName', id); }
  },

  // ---- natural voices ----
  tellers() { const c = this.catalog; return c ? [...c.narrators.m.map((v) => ({ ...v, g: 'm' })), ...c.narrators.f.map((v) => ({ ...v, g: 'f' }))] : []; },
  // The narrator's voice. A chapter told by a woman is read by a woman, whoever the usual narrator is.
  tellerFor(gender) {
    const list = this.tellers(), mine = list.find((v) => v.id === this.teller) || list[0];
    if (!gender || mine.g === gender) return mine.id;
    return this.catalog.narrators[gender][0].id;
  },
  naturalVoice(role, text) {
    const c = this.catalog, g = role.gender || (hash(role.id || '') % 2 ? 'f' : 'm');
    if (hindi(text)) return { voice: c.hindi[g], pitch: role.kind === 'cast' ? [0, -4, 4][(role.n || 0) % 3] : 0 };
    if (role.kind !== 'cast') return { voice: this.tellerFor(role.gender), pitch: 0 };
    // Narrator voices are never handed to a character, so the telling always stands apart.
    const taken = [this.tellerFor('m'), this.tellerFor('f')];
    const pool = c.cast[g].filter((v) => !taken.includes(v));
    const n = role.n >= 0 ? role.n : hash(role.id);
    return { voice: pool[n % pool.length], pitch: [0, -5, 5][Math.floor(n / pool.length) % 3] };
  },
  url(part) {
    const v = this.naturalVoice(part.role, part.text);
    return `/api/tts?voice=${encodeURIComponent(v.voice)}&pitch=${v.pitch}&text=${encodeURIComponent(clean(part.text))}`;
  },
  sound(part) {
    const url = this.url(part);
    let a = this.ready.get(url);
    if (!a) {
      a = new Audio(); a.preload = 'auto'; a.src = url;
      this.ready.set(url, a);
      if (this.ready.size > 40) this.ready.delete(this.ready.keys().next().value);
    }
    return a;
  },
  // Fetches the next lines while the current one is being read, so there is no gap between them.
  prefetch(parts) { if (this.natural()) (parts || []).forEach((p) => { if (/\p{L}/u.test(p.text)) this.sound(p); }); },

  // ---- the browser's own voices ----
  // Voices for the language of the text, best-sounding first.
  for(text) {
    const lang = hindi(text) ? 'hi' : 'en';
    const list = this.all.filter((v) => v.lang.toLowerCase().startsWith(lang));
    const nice = (v) => (/natural|neural|online/i.test(v.name) ? 0 : /google/i.test(v.name) ? 1 : 2);
    return (list.length ? list : this.all).slice().sort((a, b) => nice(a) - nice(b));
  },
  genderOf(v) { return WOMEN.test(v.name) ? 'f' : MEN.test(v.name) ? 'm' : ''; },
  deviceVoice(role, text) {
    const list = this.for(text);
    if (!list.length) return null;
    const g = role.gender || '';
    const of = (x) => list.filter((v) => this.genderOf(v) === x);
    const chosen = list.find((v) => v.name === this.narrator);
    if (role.kind !== 'cast') {
      // The narrator: the chosen voice, unless this chapter is told by someone of the other sex.
      const v = chosen && (!g || this.genderOf(chosen) === g || !of(g).length) ? chosen : (g && of(g)[0]) || chosen || of('m')[0] || list[0];
      return { v, pitch: 1 };
    }
    const mates = g ? of(g) : list;
    const n = role.n >= 0 ? role.n : hash(role.id);
    if (!mates.length) return { v: list[0], pitch: g === 'm' ? 0.6 : 1.35 };   // no voice of that sex on this device: bend the one there is
    const others = mates.filter((v) => v !== chosen);
    const pick = others.length ? others : mates;
    return { v: pick[n % pick.length], pitch: [1, 0.9, 1.1, 0.82, 1.18][Math.floor(n / pick.length + (others.length ? 0 : 1)) % 5] };
  },

  // ---- speaking ----
  // parts: [{ text, role }], read one after another. role is
  //   { kind: 'teller', gender }            the narrator
  //   { kind: 'cast', id, gender, n }       a character; n is their place among the men or the women of the cast
  // done() runs only if everything was spoken to its end, not if it was cut off.
  speak(parts, done, force) {
    if (!this.supported || !(this.on || force)) return false;
    this.stop();
    parts = (parts || []).map((p) => ({ ...p, text: clean(p.text) })).filter((p) => /[\p{L}\p{N}]/u.test(p.text));
    if (!this.natural() && !this.for(parts[0] ? parts[0].text : '').length) return false;   // this device has no voices installed
    const id = ++this.current;
    this.prefetch(parts);      // every piece of this line starts loading at once
    const run = (k) => {
      if (id !== this.current) return;
      if (k >= parts.length) { if (done) done(); return; }
      this.one(parts[k], id, () => run(k + 1));
    };
    run(0);
    return true;
  },

  one(part, id, next) {
    if (!this.natural()) return this.viaDevice(part, id, next);
    const a = this.sound(part);
    let over = false;
    const finish = (ok) => {
      if (over) return; over = true;
      clearTimeout(wait); a.onended = a.onerror = a.onplaying = null;
      if (id !== this.current) return;
      if (ok) return next();
      // The natural voices cannot be reached. Use the device's voices for a while, then try again.
      this.ready.delete(this.url(part));
      this.downUntil = Date.now() + 90000;
      this.onChange();
      this.viaDevice(part, id, next);
    };
    const wait = setTimeout(() => { if (a.readyState < 2) { a.pause(); finish(false); } }, 9000);
    a.onended = () => finish(true);
    a.onerror = () => finish(false);
    try { a.currentTime = 0; } catch { /* not loaded yet */ }
    a.playbackRate = this.rate;
    this.playing = a;
    a.play().catch((e) => { if (id === this.current && e && e.name !== 'AbortError') finish(false); });
  },

  viaDevice(part, id, next) {
    const pick = synth && this.deviceVoice(part.role, part.text);
    if (!pick) return next();
    const u = new SpeechSynthesisUtterance(part.text);
    u.voice = pick.v; u.pitch = pick.pitch; u.rate = this.rate;
    if (u.voice) u.lang = u.voice.lang;
    u.onend = () => { if (id === this.current) next(); };
    u.onerror = () => { if (id === this.current) next(); };
    synth.speak(u);
  },

  stop() {
    this.current++;
    if (this.playing) { try { this.playing.pause(); } catch { /* nothing playing */ } this.playing = null; }
    if (synth) synth.cancel();
  },
};
