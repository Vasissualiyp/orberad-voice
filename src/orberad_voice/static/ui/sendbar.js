// The short bar after a gesture ended a dictation: the message goes unless the person says no.

import { SEND_CANCEL_MS } from '../logic/gestures-logic.js';

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

/**
 * `onSend` runs after `ms`; `onCancel` runs when the person presses Cancel or Esc, types, or edits
 * the box inside `typing`. `close()` ends the bar without either.
 * @param {HTMLElement} host
 * @param {{onSend: () => void, onCancel?: () => void, typing?: HTMLElement, ms?: number}} opts
 * @returns {{close: () => void}}
 */
export function showSendBar(host, { onSend, onCancel, typing, ms = SEND_CANCEL_MS }) {
  const cancel = el(
    'button',
    { type: 'button', class: 'btn quiet voice-sendbar-cancel' },
    'Cancel',
  );
  const bar = el(
    'div',
    { class: 'voice-sendbar', role: 'status' },
    el('span', { class: 'voice-sendbar-text' }, 'Heard: sending…'),
    cancel,
  );
  bar.style.setProperty('--voice-ms', `${ms}ms`);
  let open = true;

  const close = () => {
    if (!open) return false;
    open = false;
    clearTimeout(timer);
    document.removeEventListener('keydown', onKey, true);
    typing?.removeEventListener('input', abort, true);
    bar.remove();
    return true;
  };
  function abort() {
    if (close()) onCancel?.();
  }
  function onKey(event) {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      return abort();
    }
    // Enter and the buttons of the bar keep their own meaning; typing in the box stops the send
    if (typing?.contains(event.target) && event.target.tagName === 'TEXTAREA') abort();
  }
  const timer = setTimeout(() => {
    if (close()) onSend();
  }, ms);
  cancel.addEventListener('pointerdown', (event) => event.preventDefault());
  cancel.addEventListener('click', abort);
  document.addEventListener('keydown', onKey, true);
  typing?.addEventListener('input', abort, true);
  host.append(bar);
  return { close: () => void close() };
}
