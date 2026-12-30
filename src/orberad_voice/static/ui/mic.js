// The microphone button of one target. Outside a chat, which has a line of its own above the box,
// it draws the recording line in a popover above itself.

import { micTitle } from '../logic/recorder-logic.js';
import { createLine, hasLine } from './line.js';

const SVG = 'http://www.w3.org/2000/svg';
const OFFLINE = 'The transcription server cannot be reached (click to try again)';

function shape(tag, attrs) {
  const node = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  return node;
}

/** Core's sprite has no microphone, so it is drawn here in the sprite's style. */
function micIcon() {
  const svg = shape('svg', {
    class: 'icon',
    viewBox: '0 0 24 24',
    fill: 'none',
    stroke: 'currentColor',
    'stroke-width': '2',
    'stroke-linecap': 'round',
    'stroke-linejoin': 'round',
    'aria-hidden': 'true',
    focusable: 'false',
  });
  svg.append(
    shape('rect', { x: '9', y: '3', width: '6', height: '11', rx: '3' }),
    shape('path', { d: 'M5 11a7 7 0 0 0 14 0M12 18v3' }),
  );
  return svg;
}

function createButton() {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'btn icon-btn voice-mic';
  button.setAttribute('aria-label', 'Dictate');
  button.setAttribute('aria-keyshortcuts', 'v');
  return button;
}

/** Why the browser will not record, told on demand. */
function explain(sdk, why) {
  const text = document.createElement('p');
  text.textContent = why;
  sdk.ui.sheet('Microphone', text);
}

/**
 * @param {HTMLElement} host
 * @param {any} target see the 'Target' of the voice.recorder service
 * @param {{sdk: any, recorder: any, status: any, settings?: any, media?: any, gestures?: any,
 *   line?: HTMLElement}} deps `line` is where the recording line goes instead of a popover
 * @returns {{update: (card?: any) => void, destroy: () => void}}
 */
export function mountMic(host, target, deps) {
  const { sdk, recorder, status } = deps;
  const button = createButton();
  const spinner = document.createElement('span');
  spinner.className = 'voice-spinner';
  let last = { state: recorder.state(), holder: recorder.holder() };
  let shown = null; // the picture in the button now
  let popover = null;
  let line = deps.line ? createLine(deps.line, { ...deps, targetId: target.id }) : null;

  function ownLine(mine) {
    if (deps.chat || line || hasLine(target.id) || !mine) return;
    popover = document.createElement('div');
    popover.className = 'voice-popover';
    host.append(popover);
    line = createLine(popover, { ...deps, targetId: target.id, shared: false });
  }

  function picture(state) {
    if (state === shown) return;
    shown = state;
    const icons = { recording: () => sdk.ui.icon('stop'), sending: () => spinner };
    button.replaceChildren((icons[state] ?? micIcon)());
  }

  function paint() {
    const viewer = sdk.state.get().session?.role === 'viewer';
    if (viewer || !status.get()?.stt) return button.remove();
    const mine = last.holder === target.id;
    const state = mine ? last.state : 'idle';
    const offline = Boolean(status.offline('stt')?.offline);
    const available = recorder.available();
    button.dataset.state = state;
    button.setAttribute('aria-pressed', String(state === 'recording'));
    button.toggleAttribute('data-offline', offline);
    button.title = offline ? OFFLINE : micTitle(status.get().stt_destination);
    if (available) button.removeAttribute('aria-disabled');
    else button.setAttribute('aria-disabled', 'true');
    picture(state);
    if (!button.isConnected) host.prepend(button);
    ownLine(mine && state !== 'idle');
  }

  button.addEventListener('pointerdown', (event) => event.preventDefault());
  button.addEventListener('click', () => {
    if (!recorder.available()) return explain(sdk, recorder.why());
    // the recorder tells the person what failed; nothing is left to do here
    recorder.toggle(target, 'button')?.catch(() => {});
  });

  const stops = [
    recorder.subscribe((state) => {
      last = state;
      paint();
    }),
    status.subscribe(paint),
  ];
  paint();

  return {
    update: paint,
    destroy() {
      for (const stop of stops) stop?.();
      if (recorder.holder() === target.id) recorder.cancel(target.id);
      line?.destroy();
      popover?.remove();
      button.remove();
    },
  };
}
