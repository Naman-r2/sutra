// Spotify for scene music. Needs Spotify Premium and a Client ID in backend/.env
// (SPOTIFY_CLIENT_ID). Uses the PKCE login, so no client secret is stored anywhere.
// The app must be open at http://127.0.0.1:8000 because Spotify does not allow "localhost".
import { store } from './api.js';

const SCOPES = 'streaming user-read-email user-read-private user-modify-playback-state user-read-playback-state';
const REDIRECT = `${location.origin}/spotify-callback`;
// Words added to the search for each mood. The style of the book comes from the Researcher.
const QUERIES = {
  calm: 'peaceful ambient', wonder: 'magical wonder orchestral', mystery: 'mysterious ambient', tense: 'suspense tension score',
  battle: 'epic battle orchestral', sad: 'sad emotional piano', joy: 'uplifting cheerful', dread: 'dark horror ambient',
  romance: 'romantic strings', epic: 'epic heroic orchestral',
};
const INSTRUMENTAL = /instrumental|soundtrack|score|ambient|no vocals|orchestral|piano|study|background|bgm|ost\b/i;
const SUNG = /feat\.|ft\.|\(with |vocal|remix|live at|radio edit|cover\b|karaoke/i;

export const spotify = {
  clientId: '', deviceId: null, player: null, status: 'off', note: '', style: '', score: {}, playing: '', onChange: () => {},

  setup(clientId) { this.clientId = clientId || ''; if (this.clientId && this.tokens()) this.status = 'signed-in'; },
  tokens() { return store.get('sp.tokens', null); },
  usable() { return location.hostname === '127.0.0.1' || location.protocol === 'https:'; },
  set(status, note = '') { this.status = status; this.note = note; this.onChange(); },

  async login() {
    const bytes = crypto.getRandomValues(new Uint8Array(48));
    const verifier = btoa(String.fromCharCode(...bytes)).replace(/[^a-zA-Z0-9]/g, '').slice(0, 64);
    const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier));
    const challenge = btoa(String.fromCharCode(...new Uint8Array(hash))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    store.set('sp.verifier', verifier);
    store.set('sp.return', location.hash || '#/');
    const q = new URLSearchParams({ client_id: this.clientId, response_type: 'code', redirect_uri: REDIRECT, code_challenge_method: 'S256', code_challenge: challenge, scope: SCOPES });
    location.href = 'https://accounts.spotify.com/authorize?' + q;
  },

  // Called on page load. Finishes the login if Spotify just sent us back.
  async finishLogin() {
    if (location.pathname !== '/spotify-callback') return false;
    const p = new URLSearchParams(location.search);
    const back = store.get('sp.return', '#/');
    let ok = false;
    if (p.get('code')) {
      try {
        await this.exchange({ grant_type: 'authorization_code', code: p.get('code'), redirect_uri: REDIRECT, code_verifier: store.get('sp.verifier', '') });
        ok = true;
      } catch (e) { this.note = String(e.message || e); }
    } else this.note = p.get('error') || 'Spotify login was cancelled.';
    history.replaceState(null, '', '/' + back);
    return ok;
  },

  async exchange(fields) {
    const res = await fetch('https://accounts.spotify.com/api/token', {
      method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams({ client_id: this.clientId, ...fields }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error_description || d.error || 'Spotify refused the login.');
    const old = this.tokens() || {};
    store.set('sp.tokens', { access: d.access_token, refresh: d.refresh_token || old.refresh, until: Date.now() + (d.expires_in - 60) * 1000 });
    this.status = 'signed-in';
  },

  async token() {
    const t = this.tokens();
    if (!t) throw new Error('Not signed in to Spotify.');
    if (Date.now() < t.until) return t.access;
    await this.exchange({ grant_type: 'refresh_token', refresh_token: t.refresh });
    return this.tokens().access;
  },

  logout() { store.set('sp.tokens', null); try { this.player && this.player.disconnect(); } catch { /* gone */ } this.player = null; this.deviceId = null; this.set('off'); },

  async call(method, path, body) {
    const res = await fetch('https://api.spotify.com/v1' + path, {
      method, headers: { Authorization: 'Bearer ' + await this.token(), 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined,
    });
    if (res.status === 204 || res.status === 202) return null;
    const text = await res.text();
    let d = null; try { d = JSON.parse(text); } catch { /* empty */ }
    if (!res.ok) throw new Error((d && d.error && d.error.message) || `Spotify answered ${res.status}`);
    return d;
  },

  // Starts the in-browser player. Must be called after a click.
  async start(volume) {
    if (this.player || !this.tokens()) return;
    this.set('connecting');
    await new Promise((resolve, reject) => {
      if (window.Spotify) return resolve();
      window.onSpotifyWebPlaybackSDKReady = resolve;
      const s = document.createElement('script');
      s.src = 'https://sdk.scdn.co/spotify-player.js'; s.onerror = () => reject(new Error('Could not load the Spotify player.'));
      document.head.appendChild(s);
    });
    const player = new window.Spotify.Player({ name: 'Sutra', volume, getOAuthToken: (cb) => this.token().then(cb).catch(() => this.set('error', 'Spotify login expired. Connect again.')) });
    player.addListener('ready', ({ device_id }) => { this.deviceId = device_id; this.set('ready'); });
    player.addListener('not_ready', () => { this.deviceId = null; this.set('connecting'); });
    player.addListener('initialization_error', ({ message }) => this.set('error', message));
    player.addListener('authentication_error', ({ message }) => this.set('error', message));
    player.addListener('account_error', () => this.set('error', 'Spotify Premium is needed for playback.'));
    player.addListener('playback_error', ({ message }) => { this.note = message; this.onChange(); });
    this.player = player;
    const ok = await player.connect();
    if (!ok) this.set('error', 'The Spotify player could not connect.');
    // Some setups never report "ready". Fall back to other music instead of hanging.
    setTimeout(() => { if (this.status === 'connecting') this.set('error', 'Spotify did not answer. Using other music.'); }, 12000);
  },

  links() { return store.get('sp.links', {}); },
  setLink(mood, url) { const l = this.links(); if (url) l[mood] = url; else delete l[mood]; store.set('sp.links', l); store.set('sp.cache3', {}); },

  // Only instrumental music. A playlist that calls itself instrumental is the
  // safest pick, so those are searched first. Single tracks are the fallback,
  // with anything that looks sung filtered out.
  async urisFor(mood) {
    const link = (this.links()[mood] || '').match(/(playlist|album|track)[/:]([A-Za-z0-9]+)/);
    if (link) return link[1] === 'track' ? { uris: [`spotify:track:${link[2]}`] } : { context_uri: `spotify:${link[1]}:${link[2]}` };
    const key = `${this.style}|${(this.score || {})[mood] || ''}|${mood}`;
    const cache = store.get('sp.cache3', {});
    // First choice: the exact instrumental piece the Researcher picked for this
    // book and mood. It plays from its album, so the music keeps going in the same vein.
    const wanted = (this.score || {})[mood];
    if (!cache[key] && wanted) {
      const [artist, ...rest] = wanted.split(' - ');
      const title = rest.join(' - ');
      try {
        const d = await this.call('GET', `/search?type=track&limit=5&q=${encodeURIComponent(`track:"${title}" artist:"${artist}"`)}`);
        const t = ((d && d.tracks && d.tracks.items) || []).find((x) => x && x.uri && !SUNG.test(x.name));
        if (t) { cache[key] = t.album && t.album.uri ? { context_uri: t.album.uri, offset: { uri: t.uri }, label: `${t.artists[0].name}, ${t.name}` } : { uris: [t.uri], label: `${t.artists[0].name}, ${t.name}` }; store.set('sp.cache3', cache); }
      } catch { /* fall through to the general search */ }
    }
    if (!cache[key]) {
      const q = encodeURIComponent(`${this.style} ${QUERIES[mood] || mood} instrumental`.trim());
      let pick = null;
      try {
        const d = await this.call('GET', `/search?type=playlist&limit=10&q=${q}`);
        const lists = ((d && d.playlists && d.playlists.items) || []).filter((p) => p && p.uri && INSTRUMENTAL.test(`${p.name} ${p.description || ''}`));
        if (lists.length) pick = { context_uri: lists[0].uri };
      } catch { /* playlists may be closed to this app, try tracks */ }
      if (!pick) {
        const d = await this.call('GET', `/search?type=track&limit=10&q=${q}`);
        const tracks = ((d && d.tracks && d.tracks.items) || []).filter((t) => t && t.uri && !SUNG.test(t.name) && !t.explicit);
        if (tracks.length) pick = { uris: tracks.map((t) => t.uri) };
      }
      if (!pick) throw new Error('No instrumental music found for ' + mood);
      cache[key] = pick;
      store.set('sp.cache3', cache);
    }
    const pick = cache[key];
    this.playing = pick.label || '';
    if (pick.offset) return { context_uri: pick.context_uri, offset: pick.offset };
    return pick.uris ? { uris: pick.label ? pick.uris : [...pick.uris].sort(() => Math.random() - 0.5) } : { context_uri: pick.context_uri };
  },

  async play(mood) {
    if (this.status !== 'ready' || !this.deviceId) return false;
    try {
      await this.call('PUT', `/me/player/play?device_id=${this.deviceId}`, await this.urisFor(mood));
      this.call('PUT', `/me/player/repeat?state=context&device_id=${this.deviceId}`).catch(() => {});
      this.call('PUT', `/me/player/shuffle?state=${this.playing ? 'false' : 'true'}&device_id=${this.deviceId}`).catch(() => {});
      return true;
    } catch (e) { this.note = String(e.message || e); this.onChange(); return false; }
  },

  volume(v) { if (this.player) this.player.setVolume(Math.max(0, Math.min(1, v))).catch(() => {}); },
  pause() { if (this.player) this.player.pause().catch(() => {}); },
};
