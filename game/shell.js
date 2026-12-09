import * as scene from './scene.js';
import { playCue } from './sound.js';
import { createTutorial } from './tutorial.mjs';
import presentation from './presentation.js';

const $ = (selector) => document.querySelector(selector);
const ui = Object.fromEntries(['stage', 'objects', 'scenery', 'settings', 'stats', 'news', 'end', 'menu',
  'pause', 'resume', 'reset', 'restart', 'locale', 'sound', 'level', 'difficulty'].map((id) => [id, $('#' + id)]));
const canvas = $('canvas');
const ctx = canvas.getContext('2d', { alpha: false });
const kernel = window.GAKernel(window.GAME_RULES);
const G = kernel.api;
const { config } = kernel.def;
const query = new URLSearchParams(location.search);
const hasSeed = query.has('seed');
const requestedSeed = hasSeed ? ((Number(query.get('seed')) >>> 0) || 1) : null;
const freshSeed = () => 1 + Math.floor(Math.random() * 0x7fffffff);
let seed = requestedSeed ?? freshSeed();
const dictionary = {};
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
const fast = query.has('fast');
const locales = ['zh-CN', 'de', 'en'];
let lang = locales.includes(query.get('lang')) ? query.get('lang') : locales[0];
let paused = false;
let sound = false;
let dirty = true;
let lastTime = 0;
let sceneStartedAt = 0;
let pauseStartedAt = 0;
let pausedFor = 0;
let actionTime = -10000;
let effect = null;
let acted = false;
let layout;
let palette;
let lastFocus;
let wallClock = 0;
let guidance;
let guideStep = 0;
let guidePending = null;
let prevGuest;
let announcementGuest;
let prevRound = 0;

window.__GA__ = G;
window.__GA_READY__ = false;
const t = (key, values = {}) => (dictionary[lang]?.[key] ?? key).replace(/\{\s*(\w+)\s*\}/g, (_, name) => values[name] ?? '');
const text = (el, value) => { if (el.textContent !== value) el.textContent = value; };
const set = (el, attrs) => {
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, String(value));
  return el;
};
const position = (el, { x, y, w }) => {
  el.style.left = x + 'px';
  el.style.top = y + 'px';
  if (w) el.style.width = w + 'px';
  return el;
};
function item(parent, tag, value, attrs, where) {
  const el = set(document.createElement(tag), attrs);
  if (value) el.textContent = value;
  if (where) position(el, where);
  parent.append(el);
  return el;
}

function act(id) {
  if (paused || G.status() !== 'playing') return;
  acted = true;
  const focus = document.activeElement;
  lastFocus = focus?.matches(':focus-visible') && focus.dataset.gaAction === id;
  if (!G.step(id)) return;
  wallClock = 0;
  if (sound) playCue(kernel.S.ok ? (G.status() === 'won' ? 'won' : 'good') : 'miss', palette.wave);
  dirty = true;                     // the HUD, the toast and the tutorial all follow the state
  draw(lastTime);
}
function button(id, label, where, opts = {}) {
  const mark = { 'data-ga-action': id, class: 'ga-button target ' + (opts.style || ''), type: 'button' };
  if (opts.object !== false) mark['data-ga-world-object'] = id;
  if (opts.hot) mark['data-primary'] = '';
  if (opts.label) mark['aria-label'] = opts.label;
  const el = item(ui.objects, 'button', '', mark, where);
  if (opts.symbol) item(el, 'span', opts.symbol, { 'aria-hidden': 'true', class: 'symbol' });
  item(el, 'span', label, {});
  if (opts.sub) item(el, 'span', opts.sub, { class: 'action-sub' });
  if (opts.preview) {
    const box = item(el, 'span', '', { class: 'action-preview', 'data-ga-preview': '', 'data-ga-impact': 'medium' });
    item(box, 'span', opts.preview.text, { class: 'action-delta' });
  }
  el.onclick = () => act(id);
  return el;
}
function label(value, where, opts = {}) {
  return item(ui.scenery, 'div', value, { class: 'annotation ' + (opts.style || ''), ...opts.attrs }, where);
}
function stat(value, opts = {}) {
  const el = item(ui.stats, 'span', value, { class: 'measure ' + (opts.style || '') });
  if (opts.meter) {
    const { min, max, threshold, now, key, title, warn, deadline, fail = 'below' } = opts.meter;
    set(el, { 'data-ga-meter': key, 'data-ga-level': warn ? 'danger' : 'ok' });
    if (title) {
      el.replaceChildren();
      item(el, 'span', title, { 'data-ga-meter-label': '' });
      item(el, 'span', value, {});
    }
    // Only a meter that declares a real scale gets one: numeric previews are opt-out for this game.
    if (Number.isFinite(min) && Number.isFinite(max)) set(el, { 'data-ga-min': min, 'data-ga-max': max });
    if (Number.isFinite(threshold)) set(el, { 'data-ga-threshold': threshold, 'data-ga-fail': fail });
    if (deadline) {
      set(el, { 'data-ga-deadline': 'round', 'data-ga-due': deadline.due, 'data-ga-target': deadline.target });
    }
    if (warn) item(el, 'b', warn, { 'data-ga-warning': '' });
  }
  return el;
}
const roles = ['sky', 'surface', 'ink', 'accent', 'on-accent', 'danger', 'success', 'mid', 'night', 'ground'];
function size() {
  const w = innerWidth, h = innerHeight, dpr = Math.min(3, devicePixelRatio || 1);
  if (layout?.w === w && layout?.h === h && layout?.dpr === dpr) return;
  const style = getComputedStyle(document.documentElement);
  palette = Object.fromEntries(roles.map((key) => [key, style.getPropertyValue('--ga-' + key).trim()]));
  palette.pack = style.getPropertyValue('--ga-pack').trim();
  palette.wave = style.getPropertyValue('--cue-wave').trim() || 'triangle';
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  layout = { w, h, dpr, phone: w < 680 };
  dirty = true;
}

function draw(now) {
  size();
  if (dirty) {
    dirty = false;
    document.documentElement.lang = lang;
    document.title = t('title');
    const S = kernel.S;
    const locale = dictionary[lang];
    const status = G.status();
    text($('#mast h1'), t('title'));
    text($('#mast .subtitle'), t('subtitle') + (config.packLabel ? ' · ' + config.packLabel : ''));
    text($('.goal'), t('goal', { total: S.total, n: config.mistakesAllowed }));
    text(ui.pause, t('pause'));
    text(ui.locale, t('language'));
    text(ui.sound, t(sound ? 'mute' : 'sound'));
    ui.sound.setAttribute('aria-pressed', String(sound));
    text($('#menu h2'), t('paused'));
    const levelLabel = config.pack === 'b1' ? 'B1' : ({ easy: 'A1', normal: 'A1–A2', hard: 'A1–B1' }[config.difficulty || 'normal']);
    text(ui.level, t('level') + ' ' + levelLabel);
    text(ui.difficulty, t('difficulty') + ' ' + t(config.difficulty || 'normal'));
    text(ui.resume, t('resume'));
    text(ui.reset, t('restart'));
    text(ui.restart, t('restart'));
    ui.objects.replaceChildren();
    ui.scenery.replaceChildren();
    ui.stats.replaceChildren();
    const meterName = t(scene.quotaKey);
    const danger = status === 'playing' && S.chances <= 1;
    stat(t('deadline', { cleared: S.cleared, total: S.total }), {
      style: 'score', meter: { key: 'cleared', title: meterName, warn: danger && t('dueSoon'),
        deadline: { due: S.total, target: S.total } },
    });
    const tutorial = !config.pack && S.turn < 2 && guideStep < 2;
    scene.view({ S, config, layout, status, t, locale, lang, tutorial, button, label, stat, cues: presentation.cues, palette,
      legal: new Set(G.legalActions().map(({ id }) => id)) });
    ui.objects.inert = paused || status !== 'playing';
    ui.end.hidden = status === 'playing';
    ui.menu.hidden = !paused;
    ui.stage.dataset.status = status;
    const cue = presentation.cues?.hud[S.notice || 'opening'];
    const name = locale.names[announcementGuest ?? S.guest] ?? '';
    const currentOrder = S.queue[S.guest];
    const shown = currentOrder ? config.words[currentOrder.word] : null;
    const reveal = S.notice === 'wrongStation' ? S.reveal : null;
    const answer = reveal
      ? (reveal.kind === 'article'
        ? locale.articles[reveal.art] + ' ' + (reveal.accusative || reveal.noun) + ' · ' + (locale.captions?.[reveal.art] ?? '')
        : reveal.chunk)
      : !currentOrder ? '' : currentOrder.kind === 'article'
        ? locale.articles[shown.art] + ' ' + (shown.accusative || shown.noun) + ' · ' + (locale.captions?.[shown.art] ?? '')
        : currentOrder.chunks[S.part];
    const notice = S.notice === 'wrongStation' ? t('revealAnswer', { answer })
      : cue ? t(cue, { name, budget: S.budget, cost: S.lastGrade?.cost })
        : S.notice ? t(S.notice) : scene.opening({ S, t, locale });
    text(ui.news, notice);
    ui.news.hidden = !notice || status !== 'playing';
    ui.news.dataset.tone = S.notice && !S.ok ? 'danger' : S.notice ? 'success' : '';
    const won = status === 'won';
    text($('#end h2'), t(won ? 'win' : 'loss'));
    const cause = $('#end [data-ga-cause]');
    cause.dataset.gaCause = won ? '' : 'chances';
    text(cause, won ? t(scene.winKey) : t('lossChances', {
      used: config.mistakesAllowed, cleared: S.cleared, total: S.total,
    }));
    text($('#end .recap'), t(won ? 'goalMet' : 'goalMissed', S));
    if (status !== 'playing') {
      const tally = $('#tally');
      tally.replaceChildren();
      item(tally, 'span', t('finishedCount', S), { class: 'measure' });
      item(tally, 'span', t('failedCount', S), { class: 'measure' });
    }
    if (config.pack) {
      // The tutorial opening draws its own masculine/feminine pair; a pack gets no stale prompts.
      guidance?.skip();
      guideStep = presentation.tutorial.steps.length;
      guidePending = null;
    } else if (guidePending === 'reset') guidance?.start();
    else if (guidePending) {
      if (guidance?.actionApplied(guidePending)) guideStep++;
    }
    guidePending = null;
    if (S.turn > 2 && guideStep < presentation.tutorial.steps.length) guidance?.skip();
    document.body.classList.toggle('past-tutorial', !!config.pack || S.turn > 2);
    if (lastFocus) {
      const target = ui.objects.querySelector('[data-primary]') || ui.objects.querySelector('button');
      (target || ui.restart).focus({ preventScroll: true });
      lastFocus = false;
    }
  }
  const { w, h, dpr } = layout;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  scene.paint(ctx, {
    S: kernel.S, config, p: palette, layout, locale: dictionary[lang],
    time: reducedMotion.matches ? 0 : Math.max(0, (paused ? pauseStartedAt : now) - sceneStartedAt - pausedFor) / 1000,
    motion: !reducedMotion.matches, status: G.status(), effect,
    age: reducedMotion.matches ? 1200 : now - actionTime,
  });
  if (w <= 0 || h <= 0) return;
  const clock = $('#clock');
  if (clock && !fast && acted && !paused) {
    text(clock, t('chances', { n: kernel.S.chances }));
  }
}

kernel.on((event, action) => {
  dirty = true;
  if (event === 'reset' || event === 'restore') {
    announcementGuest = prevGuest = kernel.S.guest;
    prevRound = kernel.S.round;
    if (event === 'reset') {
      guideStep = 0;
      guidePending = 'reset';
    }
    sceneStartedAt = performance.now();
    pausedFor = 0;
    effect = null;
    actionTime = -10000;
    wallClock = 0;
  } else {
    const S = kernel.S;
    announcementGuest = prevGuest;
    prevGuest = S.guest;
    if (S.ok && presentation.tutorial.steps[guideStep]?.action === action.id) guidePending = action.id;
    // A miss breaks the scripted opening; drop the prompts instead of pointing at the wrong ticket.
    if (!S.ok && S.notice === 'wrongStation' && guideStep < presentation.tutorial.steps.length) {
      guidance?.skip();
      guideStep = presentation.tutorial.steps.length;
    }
    effect = { id: action.id, good: S.ok, newRound: S.round !== prevRound };
    prevRound = S.round;
    actionTime = performance.now();
  }
});

ui.locale.onclick = () => {
  lang = locales[(locales.indexOf(lang) + 1) % locales.length];
  query.set('lang', lang);
  history.replaceState(null, '', '?' + query);
  guidance?.setStrings(tutorialStrings());
  dirty = true;
  draw(lastTime);
};
ui.sound.onclick = () => {
  sound = !sound;
  if (sound) playCue('good', palette.wave);
  dirty = true;
};
function pause(next) {
  if (G.status() !== 'playing') return;
  const now = performance.now();
  if (next) pauseStartedAt = now;
  else pausedFor += now - pauseStartedAt;
  paused = next;
  dirty = true;
  draw(lastTime);
  (paused ? ui.resume : ui.pause).focus();
}
function restart() {
  paused = false;
  acted = false;
  document.documentElement.dataset.gaTurn = 'turn';
  if (requestedSeed === null) seed = freshSeed();
  G.reset(seed);
  draw(lastTime);
  ui.objects.querySelector('[data-primary]')?.focus();
}
ui.pause.onclick = () => pause(true);
ui.resume.onclick = () => pause(false);
ui.level.onclick = () => {
  const q = new URLSearchParams(location.search);
  if (config.pack === 'b1') q.delete('pack'); else q.set('pack', 'b1');
  location.search = q.toString();
};
ui.difficulty.onclick = () => {
  const q = new URLSearchParams(location.search);
  const order = ['easy', 'normal', 'hard'];
  const current = config.difficulty || 'normal';
  q.set('difficulty', order[(order.indexOf(current) + 1) % order.length]);
  location.search = q.toString();
};
ui.restart.onclick = ui.reset.onclick = restart;
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') pause(!paused);
});

function frame(now) {
  const dt = Math.min(now - lastTime, 100);
  lastTime = now;
  if (!paused && !document.hidden) {
    if (!fast && acted && scene.clock && G.status() === 'playing') {
      wallClock += dt;
      const cost = 7000;
      if (wallClock >= cost) {
        // Idle play consumes the same budget as the Wait control. Timers run only in live play.
        const round = kernel.S.round;
        G.step('wait');
        wallClock = kernel.S.round === round ? wallClock - cost : 0;
        if (sound) playCue('miss', palette.wave);
      }
    }
  }
  draw(now);
  requestAnimationFrame(frame);
}

function tutorialStrings() {
  return { ...dictionary[lang], goal: t('goal', { total: kernel.S.total, n: config.mistakesAllowed }) };
}

try {
  for (const locale of locales) {
    const response = await fetch('./i18n/' + locale + '.json');
    if (!response.ok) throw new Error('Locale could not load: ' + locale);
    dictionary[locale] = await response.json();
  }
  G.reset(seed);
  guidance = createTutorial({ script: presentation.tutorial, strings: tutorialStrings(), onReplay: restart });
  draw(0);
  window.__GA_READY__ = true;
  requestAnimationFrame(frame);
} catch (error) {
  ui.news.textContent = error.message;
  throw error;
}
