// Routing plus the two calm screens: the library and the book page.
import { api, esc, minutes, toast } from './api.js';
import { isCute, ito, startCute } from './cute.js';
import { storyMap } from './map.js';
import { music } from './music.js';
import { closeReader, openReader, wakeSpotify } from './reader.js';
import { spotify } from './spotify.js';
import { voice } from './voice.js';

const root = document.getElementById('app');
let config = { groq: false, music: {}, moods: [] };
let poll = null;

function coverHtml(b) {
  return `<div class="cover" data-theme="${esc(b.theme)}">${b.cover ? `<img src="${b.cover}" alt="">` : `<span class="initial">${esc((b.title || '?')[0])}</span>`}<span class="t">${esc(b.title)}</span></div>`;
}

// ---------------------------------------------------------------- library
async function library() {
  delete document.documentElement.dataset.theme;
  const { books } = await api('/books');
  const now = books.find((b) => b.ready && (b.chapter_idx > 0 || b.para_idx > 0)) || books.find((b) => b.ready);
  root.innerHTML = `<main class="library">
    <header class="masthead"><div class="wordmark" aria-label="Sutra">${[...'Sutra'].map((l, i) => `<span style="--i:${i}" aria-hidden="true">${l}</span>`).join('')}</div>${ito()}
      <svg viewBox="0 0 600 80" preserveAspectRatio="none" aria-hidden="true"><path d="M0 62 C 60 62, 70 20, 120 24 S 170 78, 230 60 S 300 6, 360 30 S 440 76, 600 58"/></svg></header>
    <p class="lede"><b>Give it a book. Read it as a visual novel.</b> A team of AI agents finds the scenes, paints the pictures, casts the characters and lets you talk to them. The author's words stay exactly as written.</p>
    ${now ? `<a class="hero" href="#/read/${now.id}/${now.chapter_idx}" data-theme="${esc(now.theme)}" ${now.art || now.cover ? `style="background-image:url('${now.art || now.cover}')"` : ''}>
      <span class="hero-in"><small>Pick up where you stopped</small><strong>${esc(now.title)}</strong><em>Chapter ${Math.min(now.chapter_idx + 1, now.chapters)} of ${now.chapters}</em></span></a>` : ''}
    <section class="shelf">
      <button class="tome add" data-add><div class="cover"><div class="plus">Add a book<small>PDF or text file. Drop it here or choose one.</small></div></div>
        <div class="meta">${books.length ? '' : 'Your shelf is empty.'}</div></button>
      ${books.map((b) => `<a class="tome" href="#/book/${b.id}">${coverHtml(b)}<button class="tome-x" data-del="${b.id}" data-title="${esc(b.title)}" title="Remove this book from your library" aria-label="Remove ${esc(b.title)}">Remove</button>
        <div class="meta">${b.ready ? `Chapter ${Math.min(b.chapter_idx + 1, b.chapters)} of ${b.chapters}` : `${b.chapters} chapters, first one is being staged`}</div></a>`).join('')}
    </section>
    <p class="lede" style="font-size:.95rem">${books.some((b) => b.title === 'The Lantern of Vaelmoor') ? '' : 'Nothing to hand? <button class="link" data-sample>Add the sample story</button>, a short fantasy tale in two chapters.'}</p>
    <input type="file" accept=".pdf,.txt" hidden>
  </main>`;
  const add = root.querySelector('[data-add]'), input = root.querySelector('input[type=file]');
  const busy = (on, text) => { add.classList.toggle('busy', on); add.disabled = on; if (text) add.querySelector('.plus').innerHTML = text; };
  const send = async (file) => {
    busy(true, `Reading ${esc(file.name)}<small>Splitting it into chapters and choosing its look.</small>`);
    const form = new FormData(); form.append('file', file);
    try { const { id } = await api('/books', { method: 'POST', form }); location.hash = `#/book/${id}`; }
    catch (e) { toast(e.message); library(); }
  };
  add.onclick = () => input.click();
  input.onchange = () => input.files[0] && send(input.files[0]);
  add.ondragover = (e) => { e.preventDefault(); add.classList.add('over'); };
  add.ondragleave = () => add.classList.remove('over');
  add.ondrop = (e) => { e.preventDefault(); add.classList.remove('over'); if (e.dataTransfer.files[0]) send(e.dataTransfer.files[0]); };
  const s = root.querySelector('[data-sample]');
  if (s) s.onclick = async () => { busy(true, 'Adding the sample<small>One moment.</small>'); try { const { id } = await api('/sample', { method: 'POST' }); location.hash = `#/book/${id}`; } catch (e) { toast(e.message); library(); } };
  root.querySelectorAll('[data-del]').forEach((x) => { x.onclick = async (e) => {
    e.preventDefault(); e.stopPropagation();
    if (!confirm(`Remove "${x.dataset.title}" from your library? Its staged chapters and pictures go with it.`)) return;
    try { await api(`/books/${x.dataset.del}`, { method: 'DELETE' }); toast(`Removed ${x.dataset.title}.`); } catch (err) { toast(err.message); }
    library();
  }; });
  const hero = root.querySelector('.hero');
  if (hero) hero.onclick = wakeSpotify;
  if (books.some((b) => !b.cover)) poll = setTimeout(() => location.hash.replace('#', '') in { '': 1, '/': 1 } && library(), 9000);
}

// ------------------------------------------------------------------- book
const STATUS = { raw: 'Not staged yet', building: 'Agents at work', ready: 'Ready', error: 'Stopped, tap to retry' };

async function bookPage(id, quiet) {
  let b;
  try { b = await api(`/books/${id}`); } catch (e) { toast(e.message); location.hash = '#/'; return; }
  document.documentElement.dataset.theme = b.theme;
  const seen = (e) => e.first[0] < b.chapter_idx || (e.first[0] === b.chapter_idx && e.first[1] <= b.para_idx);
  const cast = b.lore.characters.filter(seen), places = b.lore.places.filter(seen), terms = b.lore.terms.filter(seen);
  const cover = b.images.cover && b.images.cover.url;
  const started = b.chapter_idx > 0 || b.para_idx > 0;
  const face = (c) => { const i = b.images[`char_${c.id}`]; return `<button class="face" data-face="${c.id}" title="Change how ${esc(c.name)} looks"><div class="pic ${i && i.status !== 'ready' ? 'busy' : ''}">${i && i.url ? `<img src="${i.url}" alt="">` : esc(c.name[0])}</div>${esc(c.name)}</button>`; };
  const gallery = Object.entries(b.images).filter(([k, i]) => k.startsWith('shot_') && i.url)
    .sort(([a], [c]) => { const x = a.split('_').map(Number), y = c.split('_').map(Number); return x[1] - y[1] || x[2] - y[2]; }).map(([, i]) => i.url).slice(-14);
  const failed = Object.values(b.images).filter((i) => i.status === 'failed').length;
  const painted = Object.values(b.images).filter((i) => i.status === 'ready').length;
  if (cover) tint(cover);
  const pending = Object.values(b.images).filter((i) => i.status === 'queued' || i.status === 'working').length;
  const html = `<main class="bookpage"><div class="inner">
    <a class="back" href="#/">All books</a>
    <section class="bookhead">
      ${coverHtml({ ...b, cover })}
      <div><h1>${esc(b.title)}</h1>
        <p class="by">${esc([b.author, b.genre].filter(Boolean).join(', '))}</p>
        ${b.blurb ? `<p class="blurb">${esc(b.blurb)}</p>` : ''}
        ${b.brief && b.brief.era ? `<p class="muted" style="margin-top:.8rem;max-width:36rem;font-size:.92rem">Set in ${esc(b.brief.era)}. ${esc(b.brief.world || '')}${b.brief.source ? ' Researched on the web before staging.' : ''}</p>` : ''}
        <div class="actions"><a class="btn solid" href="#/read/${b.id}/${b.chapter_idx}" data-read>${started ? 'Continue reading' : 'Start reading'}</a>
          <a class="btn" href="#/map/${b.id}">The story so far</a>
          <button class="btn quiet" data-remove>Remove this book</button></div>
        <p class="muted" style="margin-top:1rem;font-size:.85rem">${painted} pictures ready${pending ? `, ${pending} more on the way` : ''}.</p>
        ${(b.resting || []).length && pending ? `<p class="muted" style="margin-top:.4rem;font-size:.85rem">${esc(b.resting.join(' and '))} ${b.resting.length > 1 ? 'have' : 'has'} used up today's free pictures. ${b.resting.length > 1 ? 'The rest will be painted when the allowance resets.' : 'The other painter is taking over.'}</p>` : ''}
        ${failed ? `<p class="muted" style="margin-top:.4rem;font-size:.85rem">${failed} pictures could not be made yet. <button class="link" data-retry>Try them again</button></p>` : ''}
      </div>
    </section>
    ${gallery.length ? `<section class="gallery"><h2>Pictures so far</h2><div class="strip">${gallery.map((u) => `<img src="${u}" alt="" loading="lazy">`).join('')}</div></section>` : ''}
    <section class="cols">
      <div><h2>Chapters</h2><ol class="chapters">${b.chapters.map((c) => `<li class="${c.idx === b.chapter_idx && started ? 'here' : ''}"><button data-ch="${c.idx}">
        <span class="n">${c.idx + 1}</span><span class="ct">${esc(c.title)}</span>
        <span class="st ${c.status}">${STATUS[c.status]}${c.status === 'ready' || c.status === 'raw' ? `, ${minutes(c.words)} min` : ''}</span></button></li>`).join('')}</ol></div>
      <div>
        <div class="lore-block"><h2>Cast so far</h2>${cast.length ? `<div class="cast">${cast.map(face).join('')}</div>
          <p class="muted" style="font-size:.82rem;margin-top:.9rem">Click a face to change how that person looks. <button class="link" data-recast>Check the cast against the book</button> or <button class="link" data-repaint>paint all portraits again</button>.</p>
          <div class="face-editor" hidden></div>` : '<p class="empty">Characters appear here as you meet them.</p>'}</div>
        <div class="lore-block"><h2>Places</h2>${places.map((p) => `<div class="entry"><b>${esc(p.name)}</b><br><span>${esc(p.description || '')}</span></div>`).join('') || '<p class="empty">Places appear here as you visit them.</p>'}</div>
        ${terms.length ? `<div class="lore-block"><h2>Words</h2>${terms.map((t) => `<div class="entry"><b>${esc(t.term)}</b><br><span>${esc(t.meaning)}</span></div>`).join('')}</div>` : ''}
      </div>
    </section></div></main>`;
  if (quiet && (root.dataset.html === html || (root.querySelector('.face-editor') && !root.querySelector('.face-editor').hidden))) return schedule(id, b);
  root.innerHTML = html; root.dataset.html = html;
  root.querySelectorAll('[data-ch]').forEach((btn) => { btn.onclick = () => { wakeSpotify(); location.hash = `#/read/${b.id}/${btn.dataset.ch}`; }; });
  root.querySelector('[data-read]').onclick = wakeSpotify;
  root.querySelector('[data-remove]').onclick = async () => { if (confirm(`Remove "${b.title}" from your library?`)) { await api(`/books/${b.id}`, { method: 'DELETE' }); location.hash = '#/'; } };
  const editor = root.querySelector('.face-editor');
  root.querySelectorAll('[data-face]').forEach((btn) => { btn.onclick = () => {
    const c = b.lore.characters.find((x) => x.id === btn.dataset.face);
    clearTimeout(poll);
    editor.hidden = false;
    editor.innerHTML = `<h3>${esc(c.name)}</h3><p class="muted">${esc(c.role || '')}</p>
      ${(c.evidence || []).length ? `<div class="proof"><b>What the book says about them</b>${c.evidence.map((t) => `<p>${esc(t)}</p>`).join('')}</div>` : '<p class="muted" style="margin-top:.6rem;font-size:.85rem">The book gives no clear description, so this look is a plain guess. Change it if you know better.</p>'}
      <label>How they look. Start with "a man" or "a woman", then age, hair, face and clothes.
      <textarea rows="3" maxlength="300">${esc(c.appearance || '')}</textarea></label>
      <div class="row"><button class="btn solid" data-save>Save and paint again</button>${b.brief && b.brief.wiki ? '<button class="btn" data-wiki>Use the fan wiki’s picture</button>' : ''}<button class="btn quiet" data-drop>Remove from the cast</button><button class="btn quiet" data-cancel>Cancel</button></div>`;
    editor.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    editor.querySelector('[data-cancel]').onclick = () => { editor.hidden = true; schedule(id, b); };
    editor.querySelector('[data-save]').onclick = async () => { try { await api(`/books/${b.id}/characters/${c.id}`, { method: 'POST', body: { appearance: editor.querySelector('textarea').value.trim() } }); toast(`Painting ${c.name} again.`); } catch (e) { toast(e.message); } bookPage(id); };
    const fromWiki = editor.querySelector('[data-wiki]');
    if (fromWiki) fromWiki.onclick = async () => { try { await api(`/books/${b.id}/characters/${c.id}`, { method: 'POST', body: { picture: 'wiki' } }); toast(`Fetching the fan wiki’s picture of ${c.name}.`); } catch (e) { toast(e.message); } bookPage(id); };
    editor.querySelector('[data-drop]').onclick = async () => { await api(`/books/${b.id}/characters/${c.id}`, { method: 'POST', body: { remove: true } }); bookPage(id); };
  }; });
  const rc = root.querySelector('[data-recast]');
  if (rc) rc.onclick = async () => {
    rc.disabled = true; rc.textContent = 'Reading the book for descriptions';
    try { const out = await api(`/books/${b.id}/recast`, { method: 'POST' }); toast(out.changed ? `${out.changed} of ${out.cast} looks rewritten from the book. Painting them again.` : 'Every look already matches the book.'); } catch (e) { toast(e.message); }
    bookPage(id);
  };
  const rp = root.querySelector('[data-repaint]');
  if (rp) rp.onclick = async () => { const out = await api(`/books/${b.id}/portraits/repaint`, { method: 'POST' }); toast(`Painting ${out.count} portraits again.`); bookPage(id); };
  const r = root.querySelector('[data-retry]');
  if (r) r.onclick = async () => { await api(`/books/${b.id}/images/retry`, { method: 'POST' }); bookPage(id); };
  schedule(id, b);
}

function schedule(id, b) {
  const moving = b.chapters.some((c) => c.status === 'building') || Object.values(b.images).some((i) => i.status === 'queued' || i.status === 'working');
  if (moving) poll = setTimeout(() => location.hash === `#/book/${id}` && bookPage(id, true), 4000);
}

// Takes the main colour of a book's cover and uses it for that book's pages,
// so every book has its own look instead of one fixed palette.
const tinted = {};
function tint(url) {
  if (isCute()) return; // the cute looks keep their own colours
  const apply = (c) => { const st = document.documentElement.style; st.setProperty('--wash', c.wash); st.setProperty('--thread', c.thread); };
  if (tinted[url]) return apply(tinted[url]);
  const img = new Image();
  img.onload = () => {
    try {
      const cv = document.createElement('canvas'); cv.width = cv.height = 24;
      const x = cv.getContext('2d'); x.drawImage(img, 0, 0, 24, 24);
      const d = x.getImageData(0, 0, 24, 24).data;
      let sx = 0, sy = 0, sw = 0;
      for (let i = 0; i < d.length; i += 4) {
        const r = d[i] / 255, g = d[i + 1] / 255, b = d[i + 2] / 255, mx = Math.max(r, g, b), mn = Math.min(r, g, b), sat = mx - mn;
        if (sat < 0.08) continue;
        const h = mx === r ? ((g - b) / sat) % 6 : mx === g ? (b - r) / sat + 2 : (r - g) / sat + 4;
        sx += Math.cos(h * Math.PI / 3) * sat; sy += Math.sin(h * Math.PI / 3) * sat; sw += sat;
      }
      if (sw < 6) return;
      const hue = (Math.atan2(sy, sx) * 180 / Math.PI + 360) % 360;
      tinted[url] = { wash: `hsl(${hue} 46% 22%)`, thread: `hsl(${(hue + 28) % 360} 78% 72%)` };
      if (location.hash.startsWith('#/book') || location.hash.startsWith('#/read')) apply(tinted[url]);
    } catch { /* keep the theme colours */ }
  };
  img.src = url;
}

// ----------------------------------------------------------------- router
async function route() {
  clearTimeout(poll);
  closeReader();
  document.documentElement.style.removeProperty('--wash');
  document.documentElement.style.removeProperty('--thread');
  delete root.dataset.html;
  const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  try {
    if (parts[0] === 'book' && parts[1]) await bookPage(parts[1]);
    else if (parts[0] === 'map' && parts[1]) await storyMap(root, parts[1]);
    else if (parts[0] === 'read' && parts[1]) await openReader(root, parts[1], parseInt(parts[2] || '0', 10), config);
    else await library();
  } catch (e) {
    root.innerHTML = `<main class="staging"><div class="panel"><h1>Sutra cannot reach its server</h1><p class="sub">${esc(e.message)}</p><p class="sub">Start it with start.bat, then reload this page.</p></div></main>`;
  }
  scrollTo(0, 0);
}

(async function boot() {
  try { config = await api('/config'); } catch { /* route() will show the error */ }
  config.tint = tint;
  startCute();
  addEventListener('skin', () => { if (!location.hash.startsWith('#/read')) route(); });
  voice.setup(config);
  music.setup(config);
  const cameBack = await spotify.finishLogin();
  if (location.pathname === '/spotify-callback') history.replaceState(null, '', '/' + (location.hash || '#/'));
  if (cameBack) toast('Spotify is connected. Open a chapter and the music will follow the story.');
  else if (spotify.note) toast(spotify.note);
  addEventListener('hashchange', route);
  route();
})();
