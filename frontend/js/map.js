// The story map: everything the agents have worked out about the part of
// the book you have read, on one page. Nothing past your place is shown.
import { api, esc } from './api.js';

const MOOD_COLOUR = { calm: '#7fb6a6', wonder: '#9d8cf0', mystery: '#5f7fb8', tense: '#d99a4a', battle: '#d9534a', sad: '#7c8aa6', joy: '#f2c14e', dread: '#8a4a6e', romance: '#f29fb4', epic: '#e8b04a' };

export async function storyMap(root, id) {
  const book = await api(`/books/${id}`);
  document.documentElement.dataset.theme = book.theme;
  const upTo = book.chapter_idx;
  const chapters = [];
  for (const c of book.chapters.filter((x) => x.status === 'ready' && x.idx <= upTo)) {
    try { const d = await api(`/books/${id}/chapters/${c.idx}`); if (d.build) chapters.push(d); } catch { /* skip */ }
  }
  const images = book.images, people = book.lore.characters;
  const scenes = chapters.flatMap((c) => c.build.scenes.map((s) => ({ ...s, ch: c.idx, chTitle: c.title, build: c.build })));
  const pic = (s) => { const sh = (s.build.shots || []).find((x) => x.start >= s.start && x.start <= s.end); const i = sh && (images[sh.key] || {}); const p = sh && (images[sh.photo] || {}); return (i && i.url) || (p && p.url) || ''; };
  const count = (f) => chapters.reduce((n, c) => n + f(c.build), 0);
  const totals = [[chapters.length, 'chapters staged'], [scenes.length, 'scenes'], [count((b) => (b.shots || []).length), 'pictures'], [count((b) => Object.keys(b.lines).length), 'spoken lines'],
    [people.length, 'characters'], [count((b) => b.tokens || 0).toLocaleString(), 'tokens used']];

  // who shares scenes with whom
  const together = {}, seenIn = {};
  scenes.forEach((s) => { const ids = s.characters || []; ids.forEach((a) => { seenIn[a] = (seenIn[a] || 0) + 1; ids.forEach((b) => { if (a < b) together[`${a}|${b}`] = (together[`${a}|${b}`] || 0) + 1; }); }); });
  const cast = people.filter((c) => seenIn[c.id]).sort((a, b) => seenIn[b.id] - seenIn[a.id]).slice(0, 12);
  const R = 205, C = 260, at = {};
  cast.forEach((c, i) => { const a = (i / cast.length) * Math.PI * 2 - Math.PI / 2; at[c.id] = [C + Math.cos(a) * R, C + Math.sin(a) * R]; });
  const most = Math.max(1, ...Object.values(together));
  const links = Object.entries(together).filter(([k]) => k.split('|').every((x) => at[x])).map(([k, n]) => { const [a, b] = k.split('|'); return `<line x1="${at[a][0]}" y1="${at[a][1]}" x2="${at[b][0]}" y2="${at[b][1]}" stroke-width="${1 + (n / most) * 7}" opacity="${0.25 + (n / most) * 0.6}"><title>${n} scenes together</title></line>`; }).join('');
  const nodes = cast.map((c) => { const [x, y] = at[c.id], i = images[`char_${c.id}`], r = 24 + Math.min(16, seenIn[c.id] * 2);
    return `<g><clipPath id="clip-${c.id}"><circle cx="${x}" cy="${y}" r="${r}"/></clipPath>
      ${i && i.url ? `<image href="${i.url}" x="${x - r}" y="${y - r}" width="${r * 2}" height="${r * 2}" preserveAspectRatio="xMidYMin slice" clip-path="url(#clip-${c.id})"/>` : `<circle cx="${x}" cy="${y}" r="${r}" class="blank"/><text x="${x}" y="${y + 7}" class="initial">${esc(c.name[0])}</text>`}
      <circle cx="${x}" cy="${y}" r="${r}" class="ring"/><text x="${x}" y="${y + r + 18}" class="who">${esc(c.name.split(' ')[0])}</text><title>${esc(c.name)}: in ${seenIn[c.id]} scenes</title></g>`; }).join('');

  const total = scenes.reduce((n, s) => n + (s.end - s.start + 1), 0) || 1;
  root.innerHTML = `<main class="bookpage"><div class="inner mapPage">
    <a class="back" href="#/book/${id}">Back to ${esc(book.title)}</a>
    <h1>The story so far</h1>
    <p class="muted" style="max-width:40rem;margin-top:.6rem">Built by the agents from the chapters you have read. Nothing past your place is shown.</p>
    ${chapters.length ? `
    <section class="numbers">${totals.map(([n, l]) => `<div><b>${n}</b><span>${l}</span></div>`).join('')}</section>
    <section><h2>How it has felt</h2>
      <div class="moodline">${scenes.map((s) => `<a href="#/read/${id}/${s.ch}" style="flex:${(s.end - s.start + 1) / total};background:${MOOD_COLOUR[s.mood] || '#888'};opacity:${0.55 + s.intensity * 0.15}" title="${esc(s.chTitle)}: ${esc(s.title)} (${esc(s.mood)})"></a>`).join('')}</div>
      <div class="legend">${[...new Set(scenes.map((s) => s.mood))].map((m) => `<span><i style="background:${MOOD_COLOUR[m]}"></i>${m}</span>`).join('')}</div></section>
    ${cast.length > 1 ? `<section><h2>Who shares the stage</h2><p class="muted" style="font-size:.9rem">A thicker thread means more scenes together.</p>
      <svg class="web" viewBox="0 0 520 540" role="img" aria-label="Characters and how often they appear together"><g class="links">${links}</g>${nodes}</svg></section>` : ''}
    <section><h2>Scene by scene</h2><div class="scenes">${scenes.map((s) => `<a class="scene" href="#/read/${id}/${s.ch}">
      <div class="shot" style="${pic(s) ? `background-image:url('${pic(s)}')` : ''}"><i style="background:${MOOD_COLOUR[s.mood] || '#888'}"></i></div>
      <b>${esc(s.title)}</b><span>${esc(s.summary || '')}</span></a>`).join('')}</div></section>`
    : '<p class="empty" style="margin-top:2rem">Read a chapter first, and the map will fill in.</p>'}
  </div></main>`;
}
