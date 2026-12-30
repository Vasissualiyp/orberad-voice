// The recording line of one place: level, time, how to end, Cancel, hints and the live preview.

import { clock, whereWord } from '../logic/recorder-logic.js';

const BARS = 5;
const WORDS = { snap: 'snap', clap: 'clap', knock: 'knock' };
const BUSY = ['asking', 'recording', 'sending'];

/** How many lines stand for a target; a microphone without one draws a popover of its own. */
const lines = new Map();
export const hasLine = (targetId) => (lines.get(targetId) ?? 0) > 0;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

/** "snap or clap twice to send", from the names of the ending gestures that are on. */
export function endingText(gestures, verb) {
  const names = [
    ...new Set((gestures ?? []).map((g) => WORDS[String(g).match(/snap|clap|knock/)?.[0]])),
  ].filter(Boolean);
  if (!names.length) return '';
  const last = names.pop();
  return `${names.length ? `${names.join(', ')} or ` : ''}${last} twice to ${verb}`;
}

function build() {
  const bars = Array.from({ length: BARS }, () => el('i'));
  const meter = el('span', { class: 'voice-meter', 'aria-hidden': 'true' }, ...bars);
  const timer = el('span', { class: 'voice-timer', role: 'timer', 'aria-label': 'Recording time' });
  const label = el('span', { class: 'voice-label' });
  const where = el('span', { class: 'voice-where' });
  const cancel = el(
    'button',
    { type: 'button', class: 'btn quiet voice-cancel', 'aria-label': 'Cancel dictation' },
    'Cancel',
  );
  const row = el('div', { class: 'voice-row' }, meter, timer, label, where, cancel);
  const hint = el('p', { class: 'voice-hint', 'aria-live': 'polite' });
  const preview = el('p', { class: 'voice-preview', 'aria-live': 'polite' });
  const live = el('div', { class: 'voice-live' }, row, hint, preview);
  const chip = el(
    'button',
    { type: 'button', class: 'btn voice-chip' },
    'Listening for a double clap',
  );
  chip.title = 'Stop listening';
  const heard = el('p', { class: 'voice-hint voice-heard', 'aria-live': 'polite' });
  const root = el('div', { class: 'voice-line' }, live, heard, chip);
  return { root, live, meter, bars, timer, label, where, cancel, hint, preview, heard, chip };
}

/**
 * @param {HTMLElement} host
 * @param {{recorder: any, targetId: string, gestures?: any, settings?: any, chat?: boolean,
 *   canSend?: () => boolean, shared?: boolean}} deps `chat` marks a line of a chat, which also
 *   says that the page listens for a clap; `shared` one that stands in the chat, as against the
 *   popover of one microphone
 * @returns {{el: HTMLElement, destroy: () => void}}
 */
export function createLine(host, deps) {
  const { recorder, targetId, settings, gestures, shared = true } = deps;
  const ui = build();
  let last = { state: recorder.state(), holder: recorder.holder() };
  let heard = null; // what clap start heard

  // a button here must not take the focus, or a phone would fold its keyboard
  ui.root.addEventListener('pointerdown', (event) => event.preventDefault());
  ui.cancel.addEventListener('click', () => recorder.cancel(targetId));
  ui.chip.addEventListener('click', () => settings.set({ ...settings.get(), clap_start: 'off' }));

  function paint() {
    const { state, holder } = last;
    const mine = holder === targetId && BUSY.includes(state);
    ui.live.hidden = !mine;
    ui.chip.hidden = mine || !deps.chat || !gestures?.armed();
    ui.heard.textContent = !mine && deps.chat && deps.isNext?.() ? (heard ?? '') : '';
    ui.heard.hidden = !ui.heard.textContent;
    // an element with nothing to say is taken out, so that the chat gives it no room
    if (mine || !ui.chip.hidden || !ui.heard.hidden) {
      if (!ui.root.isConnected) host.prepend(ui.root);
    } else ui.root.remove();
    ui.root.dataset.state = mine ? state : 'idle';
    if (!mine) {
      ui.hint.textContent = ui.preview.textContent = '';
      return;
    }
    const recording = state === 'recording';
    const level = recording ? (last.level ?? 0) : 0;
    ui.bars.forEach((bar, i) => bar.classList.toggle('on', level > i / BARS));
    ui.meter.hidden = !recording;
    ui.timer.hidden = !recording;
    ui.timer.textContent = `${clock(last.elapsedMs ?? 0)} / ${clock(last.maxMs ?? 120_000)}`;
    const send = settings?.get().send_after_gesture !== false && deps.canSend?.();
    const waiting = state === 'asking' ? 'Waiting for the microphone…' : 'Transcribing…';
    ui.label.textContent = recording ? endingText(last.gestures, send ? 'send' : 'stop') : waiting;
    const destination = deps.status?.get()?.stt_destination ?? '';
    ui.where.textContent = whereWord(destination);
    ui.where.title = ui.where.textContent ? `The audio goes to ${destination}` : '';
    ui.where.hidden = !ui.where.textContent;
    ui.hint.textContent = last.hint ?? '';
    ui.preview.textContent = last.preview ?? '';
    ui.hint.hidden = !ui.hint.textContent;
    ui.preview.hidden = !ui.preview.textContent;
  }

  const stops = [
    recorder.subscribe((state) => {
      last = state;
      paint();
    }),
    settings?.subscribe(paint),
    gestures?.subscribe(paint),
    deps.chat &&
      gestures?.heard((text) => {
        heard = text;
        paint();
      }),
  ];
  if (shared) lines.set(targetId, (lines.get(targetId) ?? 0) + 1);
  paint();

  return {
    el: ui.root,
    destroy() {
      for (const stop of stops) stop?.();
      if (shared) lines.set(targetId, lines.get(targetId) - 1);
      ui.root.remove();
    },
  };
}
