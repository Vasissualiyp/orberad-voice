// The voice settings of this device: core.device_settings (owner "voice") when the shell offers
// it, else localStorage. The service is looked up late: the shell provides it after plugins load.

import { levelOf } from '../logic/gestures-logic.js';

const OWNER = 'voice';
const KEY = 'orberad.x.voice.device';

/** While clap start is on and no ending clap was ever chosen, the same gesture ends. */
function endClap(kept) {
  if (kept.end_clap === undefined && levelOf(kept.clap_start) !== 'off') return 'normal';
  return levelOf(kept.end_clap);
}

function complete(kept) {
  return {
    end_snap: levelOf(kept.end_snap),
    end_clap: endClap(kept),
    end_knock: levelOf(kept.end_knock),
    clap_start: levelOf(kept.clap_start),
    send_after_gesture: kept.send_after_gesture !== false,
  };
}

export function createDeviceSettings(sdk, storage = globalThis.localStorage) {
  const listeners = new Set();
  let bound = null;

  const emit = () => {
    const values = get();
    for (const fn of listeners) fn(values);
  };

  function service() {
    if (bound) return bound;
    bound = sdk.services.get('core.device_settings', '>=1,<2');
    bound?.subscribe(OWNER, emit);
    return bound;
  }

  function stored() {
    try {
      const value = JSON.parse(storage.getItem(KEY));
      return value && typeof value === 'object' ? value : {};
    } catch {
      return {};
    }
  }

  function get() {
    return complete(service()?.get(OWNER) ?? stored());
  }

  return {
    get,
    set(values) {
      const core = service();
      if (core) return core.set(OWNER, values);
      try {
        storage.setItem(KEY, JSON.stringify({ ...stored(), ...values }));
      } catch {
        // storage is off or full: the setting is not kept
      }
      emit();
    },
    subscribe(fn) {
      service();
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}
