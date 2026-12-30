// The keys of voice in a chat: v dictates, S sends the box, Esc cancels. They are commands, so
// they also stand in the keyboard help and the palette.

import { keyAction } from '../logic/recorder-logic.js';

const BUSY = ['asking', 'recording', 'sending'];

/** @param {any} sdk @param {{status: any, recorder: any, chats: any}} deps */
export function contributeCommands(sdk, { status, recorder, chats }) {
  const configured = () => Boolean(status.get()?.stt) && sdk.state.get().session?.role !== 'viewer';
  const chatOf = (ctx) => {
    const ref = ctx.handle?.ref?.();
    return ref ? chats.of(ref, ctx.pane) : null;
  };
  const env = (ctx) => {
    const entry = chatOf(ctx);
    return {
      configured: configured(),
      recState: recorder.state(),
      boxHasText: Boolean(entry?.target.text().value.trim()),
      canSubmit: chats.canSubmit(entry),
    };
  };
  const command = (item) =>
    sdk.points.contribute('core.commands', { scope: 'chat', group: 'Compose', ...item });

  command({
    id: 'voice.toggle',
    label: 'Dictate',
    keys: ['v'],
    palette: 'dictate',
    when: configured,
    run(ctx) {
      const entry = chatOf(ctx);
      if (!entry) return;
      if (!recorder.available()) return void sdk.ui.toast(recorder.why(), { tone: 'warn' });
      recorder.toggle(entry.target, 'key')?.catch(() => {});
    },
  });
  command({
    id: 'voice.send',
    label: 'Send the message',
    keys: ['S'],
    palette: 'send',
    when: (ctx) => keyAction('S', env(ctx)) === 'send',
    run: (ctx) => chatOf(ctx).ctx.chat.submit('key'),
  });
  command({
    id: 'voice.cancel',
    label: 'Cancel dictation',
    keys: ['Escape'],
    palette: 'cancel dictation',
    when: () => BUSY.includes(recorder.state()),
    run: () => recorder.cancel(recorder.holder()),
  });
}
