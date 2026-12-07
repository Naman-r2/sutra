// The reader: first the "staging" screen while agents build a chapter,
// then the stage where the chapter plays as a visual novel.
import { api, esc, toast } from './api.js';
import { burst, ito } from './cute.js';
import { Air } from './fx.js';
import { music } from './music.js';
import { sfx } from './sfx.js';
import { spotify } from './spotify.js';
import { voice } from './voice.js';

const BEAT = 300; // most characters shown in the box at once
let live = null;  // whatever is on screen now, so it can be cleaned up

export function closeReader() {
  if (live) { live.close(); live = null; }
}

export async function openReader(root, bookId, idx, config) {
  closeReader();
  const book = await api(`/books/${bookId}`);
  const ctx = { root, book, idx, config, timers: [], closed: false, close() { this.closed = true; this.timers.forEach(clearInterval); if (this.stage) this.stage.destroy(); } };
  live = ctx;
  document.documentElement.dataset.theme = book.theme;
  if (book.images.cover && book.images.cover.url && config.tint) config.tint(book.images.cover.url);
  let ch = await api(`/books/${bookId}/chapters/${idx}`);
  if (ch.status !== 'ready') {
    if (ch.status !== 'building') await api(`/books/${bookId}/chapters/${idx}/build`, { method: 'POST', body: ch.status === 'error' ? { again: true } : {} });
    ch = await staging(ctx, ch);
    if (!ch || ctx.closed) return;
  }
  ctx.stage = new Stage(ctx, ch);
}

// ---------------------------------------------------------------- staging
function staging(ctx, first) {
  const { root, book, idx, config } = ctx;
  const draw = (ch) => {
    const log = ch.log || [];
    root.innerHTML = `<main class="staging"><div class="panel">
      ${ito(ch.status === 'building' ? 'roll' : '')}<h1>Staging chapter ${idx + 1}</h1>
      <p class="sub">${esc(ch.title || '')}, from ${esc(book.title)}. The agents read the chapter once and save their work, so it opens at once next time. Looks and pictures are taken from the book's own words.</p>
      ${config.groq ? '' : '<p class="sub">No Groq key was found, so the agents are working from simple rules. Add GROQ_API_KEY to backend/.env for the full result.</p>'}
      <ol class="beads">${log.map((e) => `<li class="${e.state}">
        <div class="who">${esc(e.agent.replace('_', ' '))}${e.runs > 1 ? ` <span class="note">(ran ${e.runs} times)</span>` : ''}</div>
        <div class="${e.note ? 'note' : 'what'}">${esc(e.note || e.about)}</div></li>`).join('')}</ol>
      ${ch.status === 'error' ? `<p class="err">The build stopped: ${esc(ch.error || 'unknown error')}</p>` : ''}
      <div class="foot"><a class="btn quiet" href="#/book/${book.id}">Back to the book</a>
      ${ch.status === 'error' ? '<button class="btn" data-again>Try again</button>' : ''}</div>
    </div></main>`;
    const again = root.querySelector('[data-again]');
    if (again) again.onclick = () => openReader(root, book.id, idx, config);
  };
  draw(first);
  return new Promise((resolve) => {
    const t = setInterval(async () => {
      if (ctx.closed) { clearInterval(t); return resolve(null); }
      try {
        const ch = await api(`/books/${book.id}/chapters/${idx}`);
        if (ch.status === 'ready') { clearInterval(t); draw(ch); setTimeout(() => resolve(ch), 700); return; }
        draw(ch);
        if (ch.status === 'error') { clearInterval(t); resolve(null); }
        // If the server restarted in the middle of a build, start it again.
        if (ch.status === 'raw') await api(`/books/${book.id}/chapters/${idx}/build`, { method: 'POST', body: {} });
      } catch { /* server busy, try again on the next tick */ }
    }, 1200);
    ctx.timers.push(t);
  });
}

// ------------------------------------------------------------------ stage
function sentences(text) {
  return text.match(/[^.!?…]+[.!?…]+["”’')\]]*\s*|[^.!?…]+$/g) || [text];
}

// Splits a paragraph into what is spoken and what is told.
function segments(text) {
  return text.split(/(["“][^"”]+["”]?)/).map((t) => t.trim()).filter(Boolean).map((t) => ({ t, q: /^["“]/.test(t) }));
}

// A beat is what the text box shows at one time. In a paragraph where someone
// speaks, the spoken words become speech beats with the speaker's name, and
// longer stretches of telling become narration beats of their own. A short
// tag like "he said quietly" stays with the speech it belongs to.
function makeBeats(paragraphs, scenes, lines, title = '') {
  const sceneOf = (p) => { for (let i = 0; i < scenes.length; i++) if (p >= scenes[i].start && p <= scenes[i].end) return i; return 0; };
  const beats = [];
  const told = (p, scene, text) => {
    let cur = '';
    for (const s of sentences(text)) {
      if (cur && (cur + s).length > BEAT) { beats.push({ p, scene, text: cur.trim(), kind: 'line', speech: false }); cur = ''; }
      cur += s;
    }
    if (cur.trim()) beats.push({ p, scene, text: cur.trim(), kind: 'line', speech: false });
  };
  let cap = '';      // a large first letter that the PDF kept as a paragraph of its own
  // A PDF often prints the chapter heading again at the top of the page
  // ("LYRIA Mashed Taters"), and it ends up glued to the first sentence.
  // The heading is already on the chapter card, so it is taken off here.
  const heads = title.split(/[:,|]/).map((x) => x.trim()).filter((x) => x.length > 1).sort((a, b) => b.length - a.length)
    .map((x) => new RegExp('^\\s*' + x.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+') + '(?=\\s|$)', 'i'));
  const unhead = (text) => { for (let again = true; again;) { again = false; for (const h of heads) if (h.test(text)) { text = text.replace(h, ''); again = true; } } return text.trimStart(); };
  paragraphs.forEach((raw, p) => {
    const scene = sceneOf(p);
    if (/^\s*(?:www\.)?[\w-]+\.(?:com|net|org)\s*$/i.test(raw)) return;      // a website's stamp left in the file, not the author's words
    if (raw.trim().length <= 2 && raw.trim() !== 'I' && /^[A-Z“"]+$/.test(raw.trim()) && paragraphs[p + 1]) { cap = raw.trim(); return; }
    if (p <= 2 && heads.length) { const rest = unhead(raw); if (rest !== raw.trimStart() && rest.length > 20) raw = rest; }
    const text = cap + raw; cap = '';
    if (text.trim() === '* * *') { beats.push({ p, scene, text: '◆ ◆ ◆', kind: 'break' }); return; }
    const line = lines[p];
    const segs = line && (line.n || line.q) ? segments(text) : [];
    if (!segs.some((x) => x.q)) {
      if (line && line.n) {      // speech written without quote marks
        const n = beats.length; told(p, scene, text);
        for (let i = n; i < beats.length; i++) beats[i].speech = true;
      } else told(p, scene, text);
      return;
    }
    // When two people speak in one paragraph the script names each quoted
    // part (line.q), and each speaker gets a beat of their own.
    let group = [], who, qi = 0;
    const flush = () => {
      if (!group.length) return;
      if (group.some((x) => x.q)) beats.push({ p, scene, kind: 'line', speech: true, who, parts: group, text: group.map((x) => x.t).join(' ') });
      else told(p, scene, group.map((x) => x.t).join(' '));
      group = [];
    };
    for (const seg of segs) {
      if (!seg.q && seg.t.length >= 70) { flush(); told(p, scene, seg.t); continue; }
      if (seg.q) {
        const w = line.q ? (line.q[qi] ?? line.n) : line.n; qi++;
        if (group.some((x) => x.q) && w !== who) flush();
        who = w;
      }
      if (group.length && group.map((x) => x.t).join(' ').length + seg.t.length > BEAT) flush();
      group.push(seg);
    }
    flush();
  });
  return beats;
}

class Stage {
  constructor(ctx, ch) {
    Object.assign(this, { ctx, ch, book: ctx.book, idx: ctx.idx, root: ctx.root });
    this.build = ch.build; this.lore = ch.lore; this.images = ch.images || {};
    this.beats = makeBeats(ch.paragraphs, this.build.scenes, this.build.lines, ch.title);
    this.pos = 0; this.scene = -1; this.bgSide = 0; this.bgKey = undefined; this.pair = [null, null]; this.met = new Set();
    if (this.book.chapter_idx === this.idx && this.book.para_idx > 0) {
      const at = this.beats.findIndex((b) => b.p >= this.book.para_idx);
      if (at > 0) this.pos = Math.min(this.beats.length - 1, at + (this.book.beat_idx || 0));
    }
    music.setStyle((this.book.brief && this.book.brief.music) || '', (this.book.brief && this.book.brief.score) || {});
    this.render();
    this.show();
    if (this.pos === 0) this.intro();
    this.pollImages();
  }

  render() {
    const next = this.book.chapters[this.idx + 1];
    this.root.innerHTML = `<div class="stage" data-time="day" data-glow="neutral">
      <div class="bg plain on"></div><div class="bg"></div>
      <div class="grade"></div><div class="glow"></div><canvas></canvas><div class="vignette"></div>
      <div class="strand"></div><div class="credit"></div>
      <header class="top">
        <a href="#/book/${this.book.id}" class="back" title="Back to the book (Esc)">Close</a>
        <span class="where">${esc(this.book.title)}, ${esc(this.ch.title)}</span>
        <button data-talk title="Talk to a character (T)">Talk</button>
        <button data-open="lore" aria-pressed="false" title="Cast, places and words so far (L)">Lore</button>
        <button data-open="history" aria-pressed="false" title="Scroll back through what you have read (H)">History</button>
        <button data-auto aria-pressed="false" title="Turn the pages by itself (A)">Auto</button>
        <button data-open="sound" aria-pressed="false" title="Music settings">Music</button>
        ${voice.supported ? '<button data-voice title="Read the story aloud (R)"></button>' : ''}
        <button data-mute title="Mute (M)"></button>
      </header>
      <div class="scene-card"><h2></h2><p></p></div>
      <div class="present" aria-label="In this scene"></div>
      <div class="entrance"></div>
      <div class="dock solo"><div class="portrait"></div><div class="portrait listener"></div>
        <div class="box" role="button" tabindex="0" aria-label="Next line"><div class="name" hidden></div><div class="said" aria-live="polite"></div><div class="more"></div>${ito()}</div>
      </div>
      <section class="talk" hidden></section>
      <div class="chapter-card"></div>
      <aside class="drawer" data-drawer="lore"></aside>
      <aside class="drawer" data-drawer="history"></aside>
      <aside class="drawer" data-drawer="sound"></aside>
      <div class="endcard"><div><h2>End of ${esc(this.ch.title)}</h2>
        <p>${(this.build.shots || []).length} pictures, ${this.build.scenes.length} scenes, ${Object.keys(this.build.lines).length} spoken lines. ${next ? `Next is ${esc(next.title)}.` : 'That was the last chapter.'}</p>
        <div class="actions">${next ? `<a class="btn solid" href="#/read/${this.book.id}/${this.idx + 1}">Read the next chapter</a>` : ''}
        <a class="btn" href="#/book/${this.book.id}">Back to the book</a></div></div></div>
    </div>`;
    const $ = (s) => this.root.querySelector(s);
    this.el = { stage: $('.stage'), bgs: this.root.querySelectorAll('.bg'), strand: $('.strand'), card: $('.scene-card'), dock: $('.dock'),
      portrait: $('.portrait'), listener: $('.listener'), entrance: $('.entrance'), credit: $('.credit'), present: $('.present'), box: $('.box'), name: $('.name'), said: $('.said'), end: $('.endcard'), mute: $('[data-mute]') };
    this.air = new Air($('canvas'));

    this.el.box.addEventListener('click', (e) => {
      const term = e.target.closest('.term');
      if (term) { e.stopPropagation(); return this.tip(term); }
      this.next();
    });
    this.onKey = (e) => {
      if (this.el.intro.classList.contains('on')) { e.preventDefault(); return this.closeIntro(); }
      if (!this.el.talk.hidden) { if (e.key === 'Escape') this.closeTalk(); return; }
      if (['INPUT', 'SELECT'].includes(e.target.tagName)) return;
      if (e.key.toLowerCase() === 't') { e.preventDefault(); return this.openTalk(); }
      if ([' ', 'Enter', 'ArrowRight'].includes(e.key)) { e.preventDefault(); this.next(); }
      else if (e.key === 'ArrowLeft') this.prev();
      else if (e.key === 'Escape') { if (!this.closeDrawers()) location.hash = `#/book/${this.book.id}`; }
      else if (e.key.toLowerCase() === 'm') music.toggleMute();
      else if (e.key.toLowerCase() === 'r') this.toggleVoice();
      else if (e.key.toLowerCase() === 'l') this.toggle('lore');
      else if (e.key.toLowerCase() === 'h') this.toggle('history');
      else if (e.key.toLowerCase() === 'a') this.toggleAuto();
    };
    addEventListener('keydown', this.onKey);
    this.onMove = () => { this.el.stage.classList.remove('idle'); clearTimeout(this.idleT); this.idleT = setTimeout(() => { if (!this.root.querySelector('.drawer.on')) this.el.stage.classList.add('idle'); }, 3500); };
    this.el.stage.addEventListener('mousemove', this.onMove);
    this.onMove();
    this.root.querySelectorAll('[data-open]').forEach((b) => { b.onclick = () => this.toggle(b.dataset.open); });
    this.el.mute.onclick = () => music.toggleMute();
    this.el.auto = $('[data-auto]');
    this.el.auto.onclick = () => this.toggleAuto();
    this.el.intro = $('.chapter-card');
    this.el.voice = $('[data-voice]');
    if (this.el.voice) this.el.voice.onclick = () => this.toggleVoice();
    voice.onChange = () => this.drawSound();
    this.el.talk = $('.talk');
    $('[data-talk]').onclick = () => this.openTalk();
    music.onChange = () => this.drawSound();
    this.drawSound();
  }

  // ---- one beat ----
  show() {
    const b = this.beats[this.pos];
    if (!b) return;
    this.hideTip();
    if (b.scene !== this.scene) { this.pair = [null, null]; this.enterScene(b.scene); }
    this.setPicture(b.p);
    const who = this.whoOf(b);
    const { box, name, said, dock, portrait, listener } = this.el;
    box.className = `box ${b.kind === 'break' ? 'break' : who ? 'speech' : 'narration'}`;
    if (who) {
      name.hidden = false;
      name.innerHTML = esc(who.n) + (who.e && who.e !== 'neutral' ? `<small>${esc(who.e)}</small>` : '');
    } else name.hidden = true;
    // The last two people to speak in a scene stay on stage, like a visual
    // novel: the one speaking is lit, the other is dimmed.
    const person = who && who.s ? this.lore.characters.find((c) => c.id === who.s) : null;
    // Each keeps their side of the stage for the whole scene.
    if (person && !this.pair.includes(person.id)) {
      if (!this.pair[0]) this.pair[0] = person.id;
      else if (!this.pair[1]) this.pair[1] = person.id;
      else this.pair[this.pair[0] === this.lastSpoke ? 1 : 0] = person.id;
    }
    if (person) this.lastSpoke = person.id;
    const face = (el, id, lit) => {
      const c = id ? this.lore.characters.find((x) => x.id === id) : null;
      if (!c) { el.classList.remove('on'); el.dataset.who = ''; return; }
      const img = this.images[`char_${c.id}`], has = String(!!(img && img.url));
      if (el.dataset.who !== c.id || el.dataset.has !== has) {
        el.innerHTML = img && img.url ? `<img src="${img.url}" alt="${esc(c.name)}">` : esc(c.name[0]);
        el.dataset.who = c.id; el.dataset.has = has;
        el.classList.remove('on'); requestAnimationFrame(() => el.classList.add('on'));
      } else el.classList.add('on');
      el.classList.toggle('dim', !lit);
    };
    dock.classList.toggle('solo', !this.pair[0]);
    dock.classList.toggle('duo', !!this.pair[1]);
    face(portrait, this.pair[0], !!person && person.id === this.pair[0]);
    face(listener, this.pair[1], !!person && person.id === this.pair[1]);
    listener.dataset.e = person && person.id === this.pair[1] ? (who.e || 'neutral') : 'neutral';
    box.classList.toggle('right', !!person && person.id === this.pair[1]);
    this.announce(b);

    const { html, words } = this.markup(b);
    said.className = 'said';
    said.innerHTML = html;
    clearTimeout(this.revealT);
    this.revealing = true;
    box.classList.remove('waiting');
    this.revealT = setTimeout(() => { this.revealing = false; said.classList.add('all'); box.classList.add('waiting'); this.autoNext(b); }, words * 26 + 320);
    portrait.dataset.e = person && person.id === this.pair[0] ? (who.e || 'neutral') : 'neutral';
    this.el.strand.style.width = `${((this.pos + 1) / this.beats.length) * 100}%`;
    const sound = (this.build.sounds || {})[b.p];
    if (sound && this.soundAt !== b.p && !this.quiet && (this.pos === 0 || this.beats[this.pos - 1].p !== b.p)) {
      this.soundAt = b.p;
      sfx.play(sound, music.muted ? 0 : music.vol);
    }
    this.speakBeat(b);
    this.save();
    if (this.pos === Math.floor(this.beats.length * 0.3)) this.prebuildNext();
  }

  // ---- a small card the first time a character appears ----
  announce(b) {
    if (this.quiet) return;
    const c = this.lore.characters.find((x) => x.first[0] === this.idx && x.first[1] === b.p && !this.met.has(x.id));
    if (!c) return;
    this.met.add(c.id);
    const i = this.images[`char_${c.id}`];
    this.el.entrance.innerHTML = `<i>${i && i.url ? `<img src="${i.url}" alt="">` : esc(c.name[0])}</i><div><small>Enters the story</small><b>${esc(c.name)}</b><span>${esc(c.role || '')}</span></div>`;
    this.el.entrance.classList.add('on');
    setTimeout(() => burst(this.el.entrance, 14), 350);
    clearTimeout(this.entranceT);
    this.entranceT = setTimeout(() => this.el.entrance.classList.remove('on'), 4600);
  }

  // ---- auto: the pages turn by themselves at reading speed ----
  toggleAuto() {
    this.auto = !this.auto;
    this.el.auto.setAttribute('aria-pressed', String(this.auto));
    this.el.auto.textContent = this.auto ? 'Auto: on' : 'Auto';
    clearTimeout(this.autoT);
    if (this.auto && !this.revealing) this.autoNext(this.beats[this.pos]);
  }

  autoNext(b) {
    clearTimeout(this.autoT);
    if (!this.auto || voice.on || this.quiet || !b) return;
    this.autoT = setTimeout(() => { if (this.auto && !voice.on && !this.quiet && !this.root.querySelector('.drawer.on')) this.next(true); }, 900 + b.text.length * 42);
  }

  // ---- the card at the start of a chapter, with a short "previously" ----
  async intro() {
    const total = this.book.chapters.length, brief = this.book.brief || {};
    let recap = [];
    if (this.idx > 0) {
      try {
        const prev = await api(`/books/${this.book.id}/chapters/${this.idx - 1}`);
        if (prev.build) recap = prev.build.scenes.map((s) => s.summary).filter(Boolean).slice(-3);
      } catch { /* no recap */ }
    }
    if (this.ctx.closed) return;
    this.el.intro.innerHTML = `<div><small>Chapter ${this.idx + 1} of ${total}</small><h2>${esc(this.ch.title)}</h2>
      ${this.idx === 0 && brief.era ? `<p class="where">${esc(brief.era)}</p>` : ''}
      ${recap.length ? `<div class="recap"><b>Previously</b>${recap.map((r) => `<p>${esc(r)}</p>`).join('')}</div>` : ''}
      <button class="btn solid">Begin</button></div>`;
    this.el.intro.classList.add('on');
    this.hush(true);
    this.el.intro.onclick = () => this.closeIntro();
  }

  closeIntro() {
    if (!this.el.intro.classList.contains('on')) return;
    this.el.intro.classList.remove('on');
    this.hush(false);
    wakeSpotify();
    if (music.synth.ctx && music.synth.ctx.state === 'suspended') music.synth.ctx.resume();
    this.show();
  }

  // Who speaks a beat: { n: name, s: cast id or null, e: emotion }, or null for the telling.
  whoOf(b) {
    if (!b || !b.speech) return null;
    const line = this.build.lines[b.p];
    if (!line) return null;
    const n = b.who !== undefined ? b.who : line.n;
    if (!n) return null;
    if (n === line.n) return line;
    const c = this.lore.characters.find((x) => x.name === n);
    return { n, s: c ? c.id : null, e: 'neutral' };
  }

  // ---- read aloud ----
  // The voice for a line. The narrator tells the story; in a chapter told as
  // "I" the narrator is that person, so their own lines use the same voice.
  roleOf(id) {
    const teller = this.build.narrator ? this.lore.characters.find((c) => c.id === this.build.narrator) : null;
    if (!id || (teller && id === teller.id)) return { kind: 'teller', gender: teller ? teller.gender || '' : '' };
    const c = this.lore.characters.find((x) => x.id === id);
    if (!c) return { kind: 'cast', id, gender: '', n: -1 };
    const mates = this.lore.characters.filter((x) => (x.gender || '') === (c.gender || '') && !(teller && x.id === teller.id));
    return { kind: 'cast', id, gender: c.gender || '', n: mates.indexOf(c) };
  }

  // What is read for a beat, piece by piece: the spoken words in the
  // speaker's voice, and "he said quietly" in the narrator's.
  voiceParts(b) {
    if (!b || b.kind === 'break') return [];
    const who = this.whoOf(b);
    const speaker = this.roleOf(who ? who.s || (who.n ? `?${who.n}` : null) : null);
    const raw = b.parts && who ? b.parts.map((x) => ({ text: x.t, role: x.q ? speaker : this.roleOf(null) })) : [{ text: b.text, role: speaker }];
    const key = (r) => `${r.kind}|${r.id || ''}|${r.gender}`;
    const out = [];
    for (const part of raw) {
      const last = out[out.length - 1];
      if (last && key(last.role) === key(part.role)) last.text += ' ' + part.text; else out.push({ ...part });
    }
    return out;
  }

  speakBeat(b) {
    if (!voice.on || this.quiet) return;
    clearTimeout(this.voiceT);
    const onward = () => { if (voice.on && !this.quiet && this.pos < this.beats.length - 1) { this.pos++; this.show(); } else if (voice.on && !this.quiet) this.next(true); };
    if (b.kind === 'break') { voice.stop(); this.voiceT = setTimeout(onward, 900); return; }
    if (voice.speak(this.voiceParts(b), () => { this.voiceT = setTimeout(onward, 320); })) music.duck(true);
    voice.prefetch(this.voiceParts(this.beats[this.pos + 1]));
    voice.prefetch(this.voiceParts(this.beats[this.pos + 2]));
  }

  toggleVoice() {
    if (!voice.supported) return;
    voice.toggle();
    music.duck(voice.on);
    if (voice.on) this.speakBeat(this.beats[this.pos]);
    else clearTimeout(this.voiceT);
  }

  hush(on) { this.quiet = on; if (on) { clearTimeout(this.voiceT); voice.stop(); } }

  markup(b) {
    if (b.kind === 'break') return { html: esc(b.text), words: 0 };
    const seen = (e) => e.first[0] < this.idx || (e.first[0] === this.idx && e.first[1] <= b.p);
    const map = {};
    this.lore.terms.filter(seen).forEach((t) => { map[t.term.toLowerCase()] = { title: t.term, body: t.meaning }; });
    this.lore.places.filter(seen).forEach((p) => { map[p.name.toLowerCase()] = { title: p.name, body: p.description }; });
    const keys = Object.keys(map).sort((a, c) => c.length - a.length).map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    const re = keys.length ? new RegExp(`(?<![\\p{L}])(${keys.join('|')})(?![\\p{L}])`, 'giu') : null;
    let i = 0;
    const render = (text) => {
      let parts = [{ t: text }];
      if (re) {
        parts = []; let last = 0;
        for (const m of text.matchAll(re)) {
          if (m.index > last) parts.push({ t: text.slice(last, m.index) });
          parts.push({ t: m[0], e: map[m[0].toLowerCase()] });
          last = m.index + m[0].length;
        }
        if (last < text.length) parts.push({ t: text.slice(last) });
      }
      return parts.map((p) => {
        const inner = p.t.split(/(\s+)/).map((w) => (/\S/.test(w) ? `<span class="w" style="animation-delay:${(i++) * 26}ms">${esc(w)}</span>` : w)).join('');
        return p.e ? `<span class="term" tabindex="0" data-title="${esc(p.e.title)}" data-body="${esc(p.e.body)}">${inner}</span>` : inner;
      }).join('');
    };
    const html = b.parts ? b.parts.map((x) => (x.q ? render(x.t) : `<span class="aside">${render(x.t)}</span>`)).join(' ') : render(b.text);
    return { html, words: i };
  }

  next(spoken) {
    if (this.el.end.classList.contains('on')) return;
    wakeSpotify();
    if (music.synth.ctx && music.synth.ctx.state === 'suspended') music.synth.ctx.resume();
    if (this.revealing && !spoken && !voice.on) { this.revealing = false; clearTimeout(this.revealT); this.el.said.classList.add('all'); this.el.box.classList.add('waiting'); return; }
    if (this.pos >= this.beats.length - 1) { clearTimeout(this.voiceT); voice.stop(); music.duck(false); this.el.end.classList.add('on'); setTimeout(() => burst(this.el.end.firstElementChild, 26), 300); this.saveEnd(); return; }
    this.pos++; this.show();
  }

  prev() {
    this.el.end.classList.remove('on');
    if (this.pos > 0) { this.pos--; this.show(); this.el.said.classList.add('all'); }
  }

  // ---- scenes ----
  enterScene(i) {
    const s = this.build.scenes[i];
    this.scene = i;
    const st = this.el.stage;
    st.dataset.time = s.time; st.dataset.glow = s.glow;
    this.air.set(s.air);
    music.play(s.music || s.mood);
    this.drawPresent();
    const place = s.place_id ? this.lore.places.find((p) => p.id === s.place_id) : null;
    const card = this.el.card;
    card.querySelector('h2').textContent = s.title;
    card.querySelector('p').textContent = [place ? place.name : '', s.time].filter(Boolean).join(', ');
    card.classList.add('on');
    clearTimeout(this.cardT);
    this.cardT = setTimeout(() => card.classList.remove('on'), 4200);
  }

  // Small portraits of everyone in the scene. Click one to talk to them.
  drawPresent() {
    const s = this.build.scenes[this.scene];
    if (!s) return;
    const people = (s.characters || []).map((id) => this.lore.characters.find((c) => c.id === id)).filter(Boolean).slice(0, 6);
    this.el.present.innerHTML = people.map((c) => {
      const i = this.images[`char_${c.id}`];
      return `<button data-who="${c.id}" title="Talk to ${esc(c.name)}">${i && i.url ? `<img src="${i.url}" alt="">` : `<span>${esc(c.name[0])}</span>`}<b>${esc(c.name.split(' ')[0])}</b></button>`;
    }).join('');
    this.el.present.querySelectorAll('button').forEach((b) => { b.onclick = (e) => { e.stopPropagation(); this.openTalk(b.dataset.who); }; });
  }

  // The picture on screen is the latest one whose moment has been reached.
  // If it has not been painted yet, the one before it stays. If there is no
  // picture at all, the page mode lets the text fill the screen instead.
  setPicture(p) {
    // For each moment the painted picture is used if it is ready, and a
    // real photo of the setting if it is not.
    const shots = this.build.shots || [];
    let url = null, credit = '';
    for (let i = shots.length - 1; i >= 0; i--) {
      if (shots[i].start > p) continue;
      const art = this.images[shots[i].key], photo = this.images[shots[i].photo];
      if (art && art.url) { url = art.url; break; }
      if (photo && photo.url) { url = photo.url; credit = photo.credit || ''; break; }
    }
    const key = url || 'plain';
    this.el.stage.classList.toggle('paged', !url);
    this.el.credit.textContent = credit;
    if (key === this.bgKey) return;
    this.bgKey = key;
    const next = this.el.bgs[1 - this.bgSide], cur = this.el.bgs[this.bgSide];
    const swap = () => { next.classList.add('on'); cur.classList.remove('on'); this.bgSide = 1 - this.bgSide; };
    if (!url) { next.style.backgroundImage = ''; next.classList.remove('fit'); next.classList.add('plain'); swap(); return; }
    const pre = new Image();
    pre.onload = () => {
      if (this.bgKey !== key) return;
      // A picture much squarer than the screen would lose its top and bottom if it were
      // stretched to fill. It is shown whole instead, over a soft blurred copy of itself.
      const shape = pre.naturalWidth / pre.naturalHeight, fit = (innerWidth / innerHeight) / shape > 1.25;
      next.classList.remove('plain'); next.classList.toggle('fit', fit);
      next.style.setProperty('--pic', `url("${key}")`); next.style.setProperty('--shape', shape.toFixed(3));
      next.style.backgroundImage = `url("${key}")`; swap();
    };
    pre.src = key;
  }

  pollImages() {
    const t = setInterval(async () => {
      const waiting = Object.values(this.images).some((i) => i.status === 'queued' || i.status === 'working');
      if (!waiting) return;
      try {
        const d = await api(`/books/${this.book.id}/images`);
        this.images = d.images;
        this.setPicture(this.beats[this.pos].p);
        this.drawPresent();
        const who = this.el.portrait.dataset.who;
        if (who && this.images[`char_${who}`] && this.images[`char_${who}`].url && this.el.portrait.dataset.has !== 'true') { const q = this.quiet; this.quiet = true; this.show(); this.quiet = q; this.el.said.classList.add('all'); }
      } catch { /* try again later */ }
    }, 7000);
    this.ctx.timers.push(t);
  }

  // ---- progress ----
  save() {
    clearTimeout(this.saveT);
    this.saveT = setTimeout(() => {
      const b = this.beats[this.pos];
      let beat = 0; for (let i = this.pos - 1; i >= 0 && this.beats[i].p === b.p; i--) beat++;
      api(`/books/${this.book.id}/progress`, { method: 'PUT', body: { chapter: this.idx, para: b.p, beat } }).catch(() => {});
    }, 800);
  }

  saveEnd() {
    clearTimeout(this.saveT);
    const more = this.idx + 1 < this.book.chapters.length;
    api(`/books/${this.book.id}/progress`, { method: 'PUT', body: more ? { chapter: this.idx + 1, para: 0, beat: 0 } : { chapter: this.idx, para: this.beats[this.pos].p, beat: 0 } }).catch(() => {});
  }

  prebuildNext() {
    const next = this.book.chapters[this.idx + 1];
    if (next && next.status === 'raw') api(`/books/${this.book.id}/chapters/${this.idx + 1}/build`, { method: 'POST', body: {} }).then(() => { next.status = 'building'; }).catch(() => {});
  }

  // ---- drawers ----
  toggle(which) {
    const d = this.root.querySelector(`[data-drawer="${which}"]`);
    const open = !d.classList.contains('on');
    this.closeDrawers();
    if (open) { which === 'lore' ? this.drawLore(d) : which === 'history' ? this.drawHistory(d) : this.drawSound(); d.classList.add('on'); this.root.querySelector(`[data-open="${which}"]`).setAttribute('aria-pressed', 'true'); }
  }

  closeDrawers() {
    let any = false;
    this.root.querySelectorAll('.drawer.on').forEach((d) => { d.classList.remove('on'); any = true; });
    this.root.querySelectorAll('[data-open]').forEach((b) => b.setAttribute('aria-pressed', 'false'));
    return any;
  }

  drawLore(d) {
    const p = this.beats[this.pos].p;
    const seen = (e) => e.first[0] < this.idx || (e.first[0] === this.idx && e.first[1] <= p);
    const cast = this.lore.characters.filter(seen), places = this.lore.places.filter(seen), terms = this.lore.terms.filter(seen);
    const pic = (c) => { const i = this.images[`char_${c.id}`]; return i && i.url ? `<img src="${i.url}" alt="">` : esc(c.name[0]); };
    d.innerHTML = `<button class="close" data-close>Close</button><h2>The story so far</h2>
      <p class="muted">Only what you have already read is shown here.</p>
      <h3>Cast</h3>${cast.map((c) => `<div class="person"><div class="pic">${pic(c)}</div><div><b>${esc(c.name)}</b><span>${esc(c.role || '')}</span><span>${esc(c.personality || '')}</span></div></div>`).join('') || '<p class="empty">Nobody has appeared yet.</p>'}
      <h3>Places</h3>${places.map((x) => `<div class="entry"><b>${esc(x.name)}</b><br><span>${esc(x.description || '')}</span></div>`).join('') || '<p class="empty">No places yet.</p>'}
      <h3>Words</h3>${terms.map((x) => `<div class="entry"><b>${esc(x.term)}</b><br><span>${esc(x.meaning)}</span></div>`).join('') || '<p class="empty">No unusual words yet.</p>'}`;
    d.querySelector('[data-close]').onclick = () => this.closeDrawers();
  }

  drawHistory(d) {
    const from = Math.max(0, this.pos - 60);
    const rows = this.beats.slice(from, this.pos + 1).map((b, i) => {
      const who = this.whoOf(b);
      return b.kind === 'break' ? '' : `<button class="past" data-at="${from + i}">${who ? `<b>${esc(who.n)}</b>` : ''}<span>${esc(b.text)}</span></button>`;
    }).join('');
    d.innerHTML = `<button class="close" data-close>Close</button><h2>What you have read</h2>
      <p class="muted">Click a line to go back to it.${this.ctx.config.groq ? ' <button class="link" data-rescript>A name looks wrong? Check the speakers again</button>' : ''}</p>${rows}`;
    d.querySelector('[data-close]').onclick = () => this.closeDrawers();
    const again = d.querySelector('[data-rescript]');
    if (again) again.onclick = () => this.rescript(again);
    d.querySelectorAll('[data-at]').forEach((b) => { b.onclick = () => { this.pos = +b.dataset.at; this.closeDrawers(); this.show(); this.el.said.classList.add('all'); }; });
    d.scrollTop = d.scrollHeight;
  }

  // The Script agent reads the chapter's talk once more. Pictures and scenes stay as they are.
  async rescript(btn) {
    if (this.rescripting) return;
    this.rescripting = true;
    btn.disabled = true; btn.textContent = 'Reading who says what, about half a minute';
    try {
      const out = await api(`/books/${this.book.id}/chapters/${this.idx}/rescript`, { method: 'POST' });
      const ch = await api(`/books/${this.book.id}/chapters/${this.idx}`);
      if (this.ctx.closed) return;
      const at = this.beats[this.pos].p;
      this.ch = ch; this.build = ch.build; this.lore = ch.lore;
      this.beats = makeBeats(ch.paragraphs, this.build.scenes, this.build.lines, ch.title);
      this.pos = Math.max(0, this.beats.findIndex((b) => b.p >= at));
      this.pair = [null, null];
      this.closeDrawers();
      this.show();
      this.el.said.classList.add('all');
      toast(out.changed ? `${out.changed} lines now have a different speaker.` : 'Every line already had the right speaker.');
    } catch (e) { toast(e.message); btn.disabled = false; btn.textContent = 'Check the speakers again'; }
    this.rescripting = false;
  }

  drawSound() {
    if (!this.el) return;
    this.el.mute.textContent = music.muted ? 'Sound off' : 'Sound on';
    if (this.el.voice) { this.el.voice.textContent = voice.on ? 'Read aloud: on' : 'Read aloud'; this.el.voice.setAttribute('aria-pressed', String(voice.on)); }
    const d = this.root.querySelector('[data-drawer="sound"]');
    if (!d) return;
    const cfg = this.ctx.config, sp = spotify;
    const teller = this.build.narrator ? this.lore.characters.find((c) => c.id === this.build.narrator) : null;
    const row = (id, title, sub) => `<div class="source ${music.source === id ? 'live' : ''}"><span class="dot"></span>${title}<small>${sub}</small></div>`;
    const files = Object.values(cfg.music || {}).reduce((n, l) => n + l.length, 0);
    let spLine = 'Add SPOTIFY_CLIENT_ID to backend/.env to use it.';
    if (cfg.spotify_client_id) {
      spLine = !sp.usable() ? 'Open Sutra at http://127.0.0.1:8000 to use Spotify.'
        : { off: 'Not connected.', 'signed-in': 'Signed in. Starting the player.', connecting: 'Connecting to the player.', ready: 'Connected.', error: sp.note || 'Something went wrong.' }[sp.status];
    }
    const moods = cfg.moods || [];
    d.innerHTML = `<button class="close" data-close>Close</button><h2>Music</h2>
      <p class="muted">Now playing: ${esc(music.mood || 'nothing')}${music.source === 'spotify' && spotify.playing ? `, ${esc(spotify.playing)}` : music.style ? `, in the style the research chose: ${esc(music.style)}` : ''}. Instrumental only.</p>
      ${row('spotify', 'Spotify', esc(spLine))}
      ${row('files', 'Your files', files ? `${files} tracks found in backend/music` : 'Put tracks in backend/music/&lt;mood&gt;/ to use your own.')}
      ${row('synth', 'Built-in ambient', 'Always available. Made in the browser, no files.')}
      <label>Volume<input type="range" min="0" max="1" step="0.01" value="${music.vol}" data-vol></label>
      <h3>Sound effects</h3>
      <p class="muted">A few short sounds per chapter, like rain or a knock, placed where the story describes them.</p>
      <p style="margin-top:.6rem"><button class="btn" data-sfx>${sfx.on ? 'Turn sound effects off' : 'Turn sound effects on'}</button></p>
      <h3>Read aloud</h3>
      ${voice.supported ? `<p class="muted">${voice.on ? 'On. The story reads itself and moves on after each line.' : 'Off. Press R or use the button at the top to turn it on.'} A narrator tells the story, men are read by a man, women by a woman, and each character keeps their own voice.</p>
      ${teller ? `<p class="muted" style="margin-top:.5rem">This chapter is told by ${esc(teller.name.split(' ')[0])}, so the narrator reads it in ${teller.gender === 'f' ? 'a woman’s' : teller.gender === 'm' ? 'a man’s' : 'their'} voice.</p>` : ''}
      <label>Speed<input type="range" min="0.7" max="1.4" step="0.05" value="${voice.rate}" data-rate></label>
      ${voice.hasNatural() ? `<label>Voices<select data-kind><option value="natural" ${voice.kind === 'natural' ? 'selected' : ''}>Natural voices (free, need the internet)</option><option value="device" ${voice.kind === 'device' ? 'selected' : ''}>This device’s own voices</option></select></label>
      ${voice.kind === 'natural' && !voice.natural() ? '<p class="muted" style="margin-top:.5rem">The natural voices cannot be reached just now, so this device’s voices are reading. Sutra will try them again shortly.</p>' : ''}` : ''}
      <label>Narrator<select data-teller>${voice.natural()
        ? voice.tellers().map((v) => `<option ${v.id === (voice.teller || voice.tellers()[0].id) ? 'selected' : ''} value="${esc(v.id)}">${esc(v.name)} (${v.g === 'f' ? 'woman' : 'man'})</option>`).join('')
        : voice.for(this.beats[this.pos].text).map((v) => `<option ${v.name === voice.narrator ? 'selected' : ''} value="${esc(v.name)}">${esc(v.name)}</option>`).join('') || '<option>No voices found on this device</option>'}</select></label>
      <p style="margin-top:.8rem"><button class="btn" data-hear>Hear the narrator</button></p>`
      : '<p class="muted">This browser cannot read aloud.</p>'}
      ${cfg.spotify_client_id && sp.usable() ? `<p style="margin-top:1.2rem">${sp.tokens() ? '<button class="btn" data-sp="out">Disconnect Spotify</button>' : '<button class="btn solid" data-sp="in">Connect Spotify</button>'}</p>
      <details><summary>Choose your own Spotify music for a mood</summary>
        <p class="muted" style="margin:.6rem 0">Paste a Spotify playlist, album or track link. Leave empty to let Sutra search.</p>
        ${moods.map((m) => `<label>${m}<input type="text" data-link="${m}" value="${esc(sp.links()[m] || '')}" placeholder="https://open.spotify.com/playlist/..."></label>`).join('')}
      </details>` : ''}`;
    d.querySelector('[data-close]').onclick = () => this.closeDrawers();
    d.querySelector('[data-vol]').oninput = (e) => { music.onChange = () => {}; music.setVolume(+e.target.value); this.el.mute.textContent = 'Sound on'; music.onChange = () => this.drawSound(); };
    d.querySelector('[data-sfx]').onclick = () => { sfx.toggle(); if (sfx.on) sfx.play('bell', music.muted ? 0 : music.vol); this.drawSound(); };
    const rate = d.querySelector('[data-rate]'), pickTeller = d.querySelector('[data-teller]');
    const kind = d.querySelector('[data-kind]'), hear = d.querySelector('[data-hear]');
    const restart = () => { if (voice.on && !this.quiet) { voice.stop(); this.speakBeat(this.beats[this.pos]); } };
    if (rate) rate.onchange = (e) => { voice.setRate(+e.target.value); if (!voice.natural()) restart(); };
    if (pickTeller) pickTeller.onchange = (e) => { voice.setNarrator(e.target.value); restart(); };
    if (kind) kind.onchange = (e) => { voice.setKind(e.target.value); restart(); };
    if (hear) hear.onclick = () => { clearTimeout(this.voiceT); music.duck(true); voice.speak([{ text: 'This is how the story will sound. Sit back, and I will read it to you.', role: this.roleOf(null) }], () => { music.duck(voice.on); restart(); }, true); };
    const b = d.querySelector('[data-sp]');
    if (b) b.onclick = () => (b.dataset.sp === 'in' ? sp.login() : (sp.logout(), music.play(music.mood, true)));
    d.querySelectorAll('[data-link]').forEach((inp) => { inp.onchange = () => { sp.setLink(inp.dataset.link, inp.value.trim()); toast(`Saved music for ${inp.dataset.link}.`); if (music.mood === inp.dataset.link) music.play(music.mood, true); }; });
  }

  // ---- talk to a character ----
  openTalk(whoId) {
    this.closeDrawers();
    if (!this.quiet) this.hush(true);
    const p = this.beats[this.pos].p;
    const seen = (e) => e.first[0] < this.idx || (e.first[0] === this.idx && e.first[1] <= p);
    const cast = [{ id: 'narrator', name: 'The Narrator', role: 'Knows the story so far, and nothing after it' }, ...this.lore.characters.filter(seen)];
    this.threads = this.threads || {};
    const speaking = this.build.lines[p] && this.build.lines[p].s;
    const who = cast.find((c) => c.id === (whoId || this.talkingTo || speaking)) || cast[1] || cast[0];
    this.talkingTo = who.id;
    const thread = this.threads[who.id] = this.threads[who.id] || [];
    const scene = this.build.scenes[this.scene] || {};
    const other = this.lore.characters.find((c) => c.id !== who.id && (scene.characters || []).includes(c.id));
    const starters = who.id === 'narrator'
      ? ['What has happened so far?', 'Who should I be watching?', `Where are we now?`]
      : ['What is on your mind right now?', other ? `What do you make of ${other.name}?` : 'What do you want most?', 'What are you afraid of?'];
    const tips = (thread.length && thread[thread.length - 1].tips) || starters;
    const pic = (c) => { const i = this.images[`char_${c.id}`]; return i && i.url ? `<img src="${i.url}" alt="">` : `<span>${esc(c.name.replace(/^The /, '')[0])}</span>`; };
    const el = this.el.talk;
    el.hidden = false;
    el.innerHTML = `<div class="talk-in">
      <nav class="talk-cast" aria-label="Who to talk to">${cast.map((c) => `<button class="${c.id === who.id ? 'on' : ''}" data-who="${c.id}"><i class="pic">${pic(c)}</i><b>${esc(c.name)}</b></button>`).join('')}</nav>
      <div class="talk-main">
        <header><i class="pic big">${pic(who)}</i><div><h2>${esc(who.name)}</h2><p>${esc(who.role || '')}</p>
          <p class="muted">${who.id === 'narrator' ? 'Ask about anything you have read.' : `${esc(who.name.split(' ')[0])} knows only what has happened up to this page.`}</p></div>
          <button class="close" data-close>Back to the story</button></header>
        <div class="thread" aria-live="polite">${thread.map((m) => `<div class="msg ${m.role}"><p>${esc(m.text)}</p>${m.meta ? `<small>${esc(m.meta)}</small>` : ''}</div>`).join('')
          || `<p class="hint">Say anything. ${who.id === 'narrator' ? 'The narrator' : esc(who.name.split(' ')[0])} will answer from inside the story.</p>`}
          ${this.talkBusy ? '<div class="msg assistant thinking"><p>…</p></div>' : ''}</div>
        <div class="chips">${this.talkBusy ? '' : tips.map((t) => `<button data-tip>${esc(t)}</button>`).join('')}</div>
        <form><input type="text" maxlength="500" placeholder="Ask ${esc(who.name)} something" ${this.talkBusy ? 'disabled' : ''}><button class="btn solid" ${this.talkBusy ? 'disabled' : ''}>Send</button></form>
      </div></div>`;
    const input = el.querySelector('input'), box = el.querySelector('.thread');
    box.scrollTop = box.scrollHeight;
    if (!this.talkBusy) input.focus();
    el.querySelector('[data-close]').onclick = () => this.closeTalk();
    el.querySelectorAll('[data-who]').forEach((b) => { b.onclick = () => this.openTalk(b.dataset.who); });
    el.querySelectorAll('[data-tip]').forEach((b) => { b.onclick = () => this.say(who, b.textContent); });
    el.querySelector('form').onsubmit = (e) => { e.preventDefault(); if (input.value.trim()) this.say(who, input.value.trim()); };
  }

  async say(who, text) {
    if (this.talkBusy) return;
    const thread = this.threads[who.id];
    const history = thread.map((m) => ({ role: m.role, text: m.text }));
    thread.push({ role: 'user', text });
    this.talkBusy = true;
    this.openTalk(who.id);
    try {
      const out = await api(`/books/${this.book.id}/chat`, { method: 'POST', body: { who: who.id, message: text, history, chapter: this.idx, para: this.beats[this.pos].p } });
      const meta = [out.remembered ? `Drew on ${out.remembered} passages you have read` : '', out.changed ? 'a spoiler was removed' : out.checked ? 'checked for spoilers' : ''].filter(Boolean).join(', ');
      thread.push({ role: 'assistant', text: out.reply, tips: out.suggestions, meta });
      if (voice.on && !this.el.talk.hidden) voice.speak([{ text: out.reply, role: this.roleOf(who.id === 'narrator' ? null : who.id) }]);
    } catch (e) {
      thread.push({ role: 'assistant', text: e.message, meta: 'This message is from Sutra, not the character' });
    }
    this.talkBusy = false;
    if (!this.el.talk.hidden) this.openTalk(this.talkingTo);
  }

  closeTalk() {
    this.el.talk.hidden = true; this.el.talk.innerHTML = '';
    voice.stop();
    this.hush(false);
    if (voice.on) this.speakBeat(this.beats[this.pos]);
  }

  tip(term) {
    this.hideTip();
    const t = document.createElement('div');
    t.className = 'tip';
    t.innerHTML = `<b>${esc(term.dataset.title)}</b>${esc(term.dataset.body)}`;
    this.el.stage.appendChild(t);
    const r = term.getBoundingClientRect();
    t.style.left = `${Math.max(12, Math.min(innerWidth - t.offsetWidth - 12, r.left))}px`;
    t.style.top = `${r.top - t.offsetHeight - 10}px`;
    this.tipEl = t;
  }

  hideTip() { if (this.tipEl) { this.tipEl.remove(); this.tipEl = null; } }

  destroy() {
    removeEventListener('keydown', this.onKey);
    clearTimeout(this.revealT); clearTimeout(this.cardT); clearTimeout(this.idleT); clearTimeout(this.autoT); clearTimeout(this.entranceT);
    this.air.stop();
    clearTimeout(this.voiceT); voice.stop(); voice.onChange = () => {}; music.duck(false);
    music.onChange = () => {};
    music.stop();
  }
}

// Spotify needs a click before it may start playing, and the reader is always opened by one.
export function wakeSpotify() {
  if (spotify.clientId && spotify.tokens() && spotify.usable() && !spotify.player) spotify.start(music.level()).catch((e) => spotify.set('error', String(e.message || e)));
}
