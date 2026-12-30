# orberad-voice

<img src="docs/orberad.svg" align="right" width="72" alt="The logo of Orberad">

Dictate into the message box of any agent of [Orberad](https://github.com/Vasissualiyp/orberad). Your speech goes only to the
speech server or provider you choose.

<img src="docs/screenshots/recording.png" width="800" alt="A chat with an agent while dictating: the stop button, the recording time and level, and Cancel">

## What it does

- A **microphone** beside the message box of every agent, and on the first prompt of a new agent.
  Press it (or `v`), speak, press it again: the words appear at the caret. Nothing is sent until you
  send it; pressing Send during a dictation finishes it first.
- An optional grey **live preview** while you speak.
- **Gestures** (per device, all off by default): a double finger snap, clap or knock ends a
  dictation; on a computer a double clap can start one.
- **Speech services** for other plugins, such as [orberad-voice-notes](https://github.com/Vasissualiyp/orberad-voice-notes): speech
  to text, text to speech.

## What you need

- [Orberad](https://github.com/Vasissualiyp/orberad) with plugin interface 1.12 or newer (below 2).
- Something that turns speech into text: a server of your own with an OpenAI-shaped
  `/v1/audio/transcriptions` endpoint, or an account and key at a hosted provider.
- Optionally the same for text to speech.
- A browser with a microphone, on a page served over HTTPS or from `localhost`: browsers give the
  microphone to no other page.
- Optional: a command-line audio player, only for `orberad voice say --play`.

The plugin ships no speech server, downloads and starts nothing, and sends nothing until you choose
where. No other plugin is needed.

## Install

1. [Install Orberad](https://github.com/Vasissualiyp/orberad#install).
2. Add the plugin:

   ```sh
   orberad plugin add https://github.com/Vasissualiyp/orberad-voice
   ```

3. Say where speech goes, in `config.toml`. A server on the same computer:

   ```toml
   [plugins.voice]
   stt_url = "http://127.0.0.1:8178/v1/audio/transcriptions"
   ```

   How to run such a server (whisper.cpp, speaches, Kokoro), the hosted providers and what each of
   them does with your data: [docs/speech-servers.md](docs/speech-servers.md).
4. Restart the server: `orberad web restart`.
5. See that it works: open a chat. A microphone stands beside the message box. `orberad voice check`
   says what is wrong otherwise (it sends a test tone and sentence; a remote provider may charge).

### From a checkout

Name the folder in the config file in place of `orberad plugin add`, then restart the server:

```toml
[plugins]
paths = ["~/src/orberad-voice"]
```

### Update, switch off, remove

```sh
orberad plugin update voice      # for a plugin added from git
orberad plugin disable voice     # `orberad plugin enable voice` turns it on again
orberad plugin remove voice      # keeps your settings; --purge deletes its stored data too
orberad web restart                    # after any of these
```

A checkout named in `[plugins] paths` is updated with `git pull` and removed by taking it out of the
file. More: [plugins in Orberad](https://github.com/Vasissualiyp/orberad/blob/main/docs/plugins.md).

## Use it

1. Open a chat and press the microphone, or `v` when no text field has the focus.
2. Speak, then press the button again. The words appear in the box:

   <img src="docs/screenshots/inserted.png" width="660" alt="The message box holds the dictated sentence: Ask the finished agents what is left to do">

3. Edit it if you like and send it. On a phone:

   <img src="docs/screenshots/phone.png" width="300" alt="Dictating on a phone">

`S` sends the box; `Esc` cancels a running dictation, also while you type.

A gesture is two hits 0.15 to 0.7 s apart. The line above the box says what it heard ("Snap heard:
snap again") or why a sharp sound did not count. After a gesture ended a dictation, a bar gives you
1.5 s to cancel before the message is sent. A gesture never sends to an agent that waits for a
permission or an answer. With `clap_start` on, the microphone stays open while a chat is shown, the
tab is visible and you used the page in the last ten minutes. The page only measures the shape of
loud sounds: nothing is recorded or sent until a double clap starts a dictation, announced by a
short tone.

From the command line (not inside an agent):

```sh
orberad voice check                      # try both; a remote provider may charge for it
orberad voice transcribe recording.wav
orberad voice say "the quick test sentence" -o sentence.mp3
```

`transcribe` takes `--language CODE`; `say` takes `--voice NAME` and needs `-o FILE` or `--play`. `--json`
prints the result as JSON.

The pictures show made-up data; the words come from the stand-in speech server of the tests.

## Settings

Server settings are in the `[plugins.voice]` table of the config file. Restart after a change.

    [plugins.voice]
    stt_url = "http://127.0.0.1:8178/v1/audio/transcriptions"
    tts_url = "http://127.0.0.1:8880/v1/audio/speech"

"config.toml only" settings are shown on the Settings page but cannot be changed there: they say
where your audio goes, what is sent with it, what runs, or how much the server takes on.

| Setting | Meaning | Default | Set in |
|---|---|---|---|
| `stt_provider` | `custom`, `openai`, `groq`, `deepgram` or `elevenlabs` | `custom` | config.toml only |
| `tts_provider` | `custom`, `deepgram` or `elevenlabs` | `custom` | config.toml only |
| `deepgram_model_improvement` | `true` = Deepgram requests no longer carry `mip_opt_out=true` | `false` | config.toml only |
| `elevenlabs_zero_retention` | `true` = ElevenLabs requests carry `enable_logging=false` (enterprise only) | `false` | config.toml only |
| `stt_url` | speech-to-text server; empty = the preset's, or no microphone | empty | config.toml only |
| `stt_model` | sent as `model` | empty | config.toml only |
| `stt_key_env` | environment variable that holds the key or token | empty | config.toml only |
| `stt_key_file` | file that holds the token (mode 0600 or 0400) | empty | config.toml only |
| `tts_url` | text-to-speech server; empty = the preset's, or no speech | empty | config.toml only |
| `tts_model`, `tts_key_env`, `tts_key_file` | as above, for speech | empty | config.toml only |
| `tts_voices` | voice names that may be asked for | `[]` (only `tts_voice`) | config.toml only |
| `max_seconds` | a recording stops itself (10 to 600) | 120 | config.toml only |
| `max_bytes` | largest recording (100000 to 25000000) | 8000000 | config.toml only |
| `slots` | transcriptions at once (1 to 8) | 2 | config.toml only |
| `phantoms_extra` | more phrases to drop from transcripts | `[]` | config.toml only |
| `player` | argv that plays audio from stdin, for `orberad voice say --play` | `[]` | config.toml only |
| `stt_language` | language code; empty = the server detects it | empty | web or config.toml |
| `stt_prompt` | words that help recognition | empty | web or config.toml |
| `stt_timeout_s` | 5 to 300 | 60 | web or config.toml |
| `tts_voice` | voice name; empty = the server's default | empty | web or config.toml |
| `tts_timeout_s` | 2 to 30 | 5 | web or config.toml |
| `live_preview` | grey preview while dictating (more requests) | off | web or config.toml |

A key is never sent over plain `http` except to the computer that runs Orberad (a loopback
address), preset or not.

Device settings (Settings, "this device"; kept in the browser):

| Setting | Meaning | Default |
|---|---|---|
| `end_snap`, `end_clap`, `end_knock` | gesture that ends a dictation: off, low, normal, high | off |
| `clap_start` | a double clap starts a dictation (computers only): off, low, normal, high | off |
| `send_after_gesture` | send 1.5 s after a gesture ended the dictation | on |

While `clap_start` is on and `end_clap` was never chosen, a double clap also ends a dictation. To
turn that off, choose another level for `end_clap` and then "off".

## Privacy and security

- The audio goes to the server or provider you chose, and nowhere else. A hosted one hears it.
- Neither audio nor text is stored, logged, or written to the audit log or journal.
- Text to be spoken is redacted of things that look like secrets before it leaves.
- Only the owner's devices may use the routes; a viewer sees no microphone; agents cannot use them,
  and the `orberad voice` commands refuse to run inside an agent.
- Server addresses and key references come from the config file only. Redirects are refused and
  proxy variables ignored.
- The microphone is released as soon as a recording ends, is cancelled or the page is left.

## Troubleshooting

- `orberad voice check` says what is wrong with the configuration, where speech goes, whether it
  answers and which setting to look at. It sends a one second tone and one test sentence, which
  a remote provider may charge for.
- "The speech service refused the key": the key file or variable, or the key's rights there.
- "The allowance or credit at the speech service is used up": top up or wait; asking again
  does not help.
- "The speech service does not know this model or voice, or the address is wrong": with your own
  server this is most often a mistyped path in `stt_url`/`tts_url`; else the model or voice.
- "The browser allows the microphone only on HTTPS or on localhost": use `tailscale serve`, a
  reverse proxy with TLS, or an SSH tunnel to localhost.
- "Could not decode the recording": the speech server must accept webm or mp4 audio (whisper.cpp
  needs `--convert`).

## Limits / not verified yet

- **Not tried with a real speech server or provider**, and the provider presets not with a real key.
- Not tried with real microphones and hands (gesture thresholds are tested on synthetic sound),
  Firefox or Safari.

## For other plugins

Declare `optional = ("voice",)` and ask for a service with a version range.

- Python: `voice.stt` 1.1 (`transcribe(audio, ...)`, `status()`, `available()`) and `voice.tts`
  1.1 (`speak(text, ...)`), errors as `orberad_voice.errors.VoiceError` with a stable `code`
  (`quota`, `model` and `refused` say that asking again will not help). `status()` names the
  `provider` and the `destination` in words. Use these services; keep no speech settings of your
  own.
- Python tests: `orberad_voice.testing` has `FakeStt`, `FakeTts`, `FakeSpeechServer` and generated
  test sounds.
- Browser: `voice.recorder` 1.0 (`toggle(target)`, `utterance()`, `mount(host, target)`,
  `subscribe(fn)`), `voice.speaker` 1.0 (`speak(text)`, `stop()`), `voice.matcher` 1.0
  (`keysOf`, `match`).
- Browser point `voice.gestures`: `{id, gestures: ['double-clap'|'triple-clap'], when(), on()}`.

## Development

In a fresh clone, with Orberad installed with its `[dev]` extra in the active environment:

    python -m pytest                      # everything, browser tests included
    python -m pytest -m "not e2e"         # without a browser
    node --test tests/js/*.test.mjs       # the browser logic

`ORBERAD_CORE=/path/to/orberad scripts/check full` adds the linters; core's checkout must have
`.venv` and `node_modules`. `orberad plugin check .` checks the tree.

## Licence

AGPL-3.0-or-later, see [LICENSE](LICENSE).
