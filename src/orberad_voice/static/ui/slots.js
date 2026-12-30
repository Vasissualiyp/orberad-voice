// The microphone and the recording line in the chat, and what follows a dictation there: the flash
// on a phone, Send during a dictation and sending after a gesture.

import { createLine } from './line.js';
import { mountMic } from './mic.js';
import { showSendBar } from './sendbar.js';

const FLASH_MS = 600;
const PROMPT = 'new-prompt';
/** An agent that waits at a prompt is answered by a person, never by a gesture. */
const PROMPTS = ['needs_permission', 'waiting_input'];

/** The message box of the composer that `el` stands in; it is looked up late, when it is there. */
const boxOf = (el) => el.closest('.composer, form')?.querySelector('textarea') ?? null;

function flash(box) {
  if (!box) return;
  box.classList.add('voice-flash');
  setTimeout(() => box.classList.remove('voice-flash'), FLASH_MS);
}

/**
 * Core's insert puts the words apart from those around them, so they are passed trimmed.
 * @param {any} ctx the context of a slot
 * @param {HTMLElement} el the slot's element
 * @param {{media: any}} deps
 * @param {string} [id]
 */
export function chatTarget(ctx, el, deps, id = `chat:${ctx.ref}`) {
  return {
    id,
    phone: ctx.phone,
    insert(text, opts = {}) {
      const touch = deps.media.touchOnly();
      ctx.chat.insert(text.trim(), { focus: opts.focus !== false && !touch });
      if (touch) flash(boxOf(el));
    },
    text: () => ctx.chat.text(),
  };
}

/** The mounted chats: who they are, so that keys and gestures can find them. */
function createChats() {
  const all = new Set();
  const lineEls = new Map(); // ref -> the recording line's element, where the chat has one

  const within = (entry) => entry.el.closest('.chat') ?? entry.el.closest('.composer');
  const focused = () => {
    const list = [...all];
    if (list.length < 2) return list[0] ?? null;
    const active = document.activeElement;
    return (
      list.find((entry) => within(entry)?.contains(active)) ??
      list.filter((entry) => entry.touched).sort((a, b) => b.touched - a.touched)[0] ??
      null
    );
  };

  return {
    all,
    lineEls,
    any: () => all.size > 0,
    focused,
    /** The chat of an agent; of several, the one inside `pane`. */
    of(ref, pane) {
      const found = [...all].filter((entry) => entry.ref === ref);
      return found.find((entry) => pane?.contains(entry.el)) ?? found[0] ?? null;
    },
    byTarget: (id) => [...all].find((entry) => entry.target.id === id) ?? null,
  };
}

const canSubmit = (entry) => Boolean(entry?.ref);

/** Remember which chat the person used last: a clap goes there. */
function watchTouches(entry) {
  let root = null;
  const touched = () => {
    entry.touched = performance.now();
  };
  queueMicrotask(() => {
    root = entry.el.closest('.chat');
    root?.addEventListener('pointerdown', touched);
    root?.addEventListener('focusin', touched);
  });
  return () => {
    root?.removeEventListener('pointerdown', touched);
    root?.removeEventListener('focusin', touched);
  };
}

/**
 * Send, pressed while a dictation into this box runs, waits for it: core asks before it reads the
 * box. The hook is there only then, because it also lets Send be pressed on an empty box.
 */
function sendAfterDictation(ctx, targetId, recorder) {
  let off = null;
  const wait = async () => {
    // a failed transcription rejects: core keeps the box as it is and tells the person
    if (recorder.holder() === targetId) await recorder.finish(targetId);
  };
  const stop = recorder.subscribe(({ holder, state }) => {
    const busy = holder === targetId && ['recording', 'sending'].includes(state);
    if (busy) off ??= ctx.chat.beforeSend(wait);
    else {
      off?.();
      off = null;
    }
  });
  return () => {
    stop();
    off?.();
  };
}

/** After a gesture ended a dictation: a short bar, then the message goes. */
function createGestureSend(chats, { settings }) {
  const bars = new Map(); // target id -> close()
  const close = (id) => {
    bars.get(id)?.();
    bars.delete(id);
  };
  function offer(targetId, dictation) {
    const entry = chats.byTarget(targetId);
    if (dictation?.by !== 'gesture' || !dictation.text || !canSubmit(entry)) return;
    if (settings.get().send_after_gesture === false) return;
    const waits = () => PROMPTS.includes(entry.ctx.card()?.word);
    if (waits()) return;
    close(targetId);
    const host = chats.lineEls.get(entry.ref) ?? entry.el;
    const bar = showSendBar(host, {
      typing: entry.el.closest('.composer') ?? undefined,
      onSend: () => !waits() && entry.ctx.chat.submit('key'),
    });
    bars.set(targetId, bar.close);
  }
  return { offer, close };
}

/** The microphone of one chat. */
function mountChatMic(el, ctx, deps, chats, sends) {
  const target = {
    ...chatTarget(ctx, el, deps),
    onFinal: (text, dictation) => sends.offer(target.id, dictation),
  };
  const entry = { ref: ctx.ref, ctx, el, target, touched: 0 };
  chats.all.add(entry);
  const stops = [watchTouches(entry), sendAfterDictation(ctx, target.id, deps.recorder)];
  const mic = mountMic(el, target, { ...deps, chat: true });
  return {
    update: mic.update,
    destroy() {
      for (const stop of stops) stop?.();
      sends.close(target.id);
      chats.all.delete(entry);
      mic.destroy();
    },
  };
}

function mountChatLine(el, ctx, deps, chats) {
  const targetId = `chat:${ctx.ref}`;
  const isNext = () => chats.focused()?.target.id === targetId;
  const line = createLine(el, { ...deps, targetId, chat: true, isNext, canSend: () => true });
  chats.lineEls.set(ctx.ref, el);
  return {
    update() {},
    destroy() {
      if (chats.lineEls.get(ctx.ref) === el) chats.lineEls.delete(ctx.ref);
      line.destroy();
    },
  };
}

/** The first prompt of a new agent: there is no agent yet, so no gesture ever sends from here. */
function mountPromptMic(el, ctx, deps) {
  el.classList.add('voice-prompt'); // the recording line stands beside the button here
  const target = chatTarget(ctx, el, deps, PROMPT);
  const stop = sendAfterDictation(ctx, PROMPT, deps.recorder);
  const mic = mountMic(el, target, deps);
  return {
    update: mic.update,
    destroy() {
      stop();
      mic.destroy();
    },
  };
}

/**
 * Contributes the three slots and returns the chats, for the keys and the clap start.
 * @param {any} sdk
 */
export function contributeSlots(sdk, deps) {
  const chats = createChats();
  const sends = createGestureSend(chats, deps);
  const contribute = (id, place, order, mount) =>
    sdk.points.contribute('core.chat_slots', { id, place, order, mount });

  contribute('voice.mic', 'composer-action', 20, (el, ctx) =>
    mountChatMic(el, ctx, deps, chats, sends),
  );
  contribute('voice.line', 'composer-top', 10, (el, ctx) => mountChatLine(el, ctx, deps, chats));
  contribute('voice.prompt-mic', 'prompt-action', 20, (el, ctx) => mountPromptMic(el, ctx, deps));

  return {
    ...chats,
    canSubmit,
    /** A double clap: dictate into the chat the person used last, or the only one. */
    startInFocused() {
      const entry = chats.focused();
      if (entry && deps.recorder.state() === 'idle') {
        deps.recorder.toggle(entry.target, 'gesture')?.catch(() => {});
      }
    },
  };
}
