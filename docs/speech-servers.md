# Where speech is processed

Speech to text and text to speech are set up separately. Each is either `custom` (the default: a
server at an address you give, off while the address is empty) or a hosted provider. Nothing ever
falls back from one to the other: when the chosen one fails, you are told. The microphone's title
and the Settings page say where the audio goes: "the computer that runs agentctl", "your own
network" (an address that is not public), or the host name, with the provider's name when it is
the preset's own address. These words come from the address alone; a host name is never looked up.
On a phone, which shows no title, the recording line names a remote place ("to OpenAI").

## Speech to text on your own machine

[whisper.cpp](https://github.com/ggml-org/whisper.cpp), with `ffmpeg` installed (it is needed to
read what browsers record):

    git clone https://github.com/ggml-org/whisper.cpp.git
    cd whisper.cpp
    cmake -B build
    cmake --build build -j --config Release
    sh ./models/download-ggml-model.sh base
    ./build/bin/whisper-server -m models/ggml-base.bin -l auto --port 8178 \
        --inference-path /v1/audio/transcriptions --convert

    [plugins.voice]
    stt_url = "http://127.0.0.1:8178/v1/audio/transcriptions"

[speaches](https://github.com/speaches-ai/speaches) is another server of this shape. Publish it
on loopback only and download a model before the first request (its own guide also mounts a
volume for the model cache, so that a new container keeps the models):

    docker run --detach --publish 127.0.0.1:8000:8000 --name speaches \
        ghcr.io/speaches-ai/speaches:latest-cpu
    SPEACHES_BASE_URL=http://127.0.0.1:8000 uvx speaches-cli model download Systran/faster-whisper-small

    [plugins.voice]
    stt_url = "http://127.0.0.1:8000/v1/audio/transcriptions"
    stt_model = "Systran/faster-whisper-small"

## Text to speech on your own machine

[Kokoro-FastAPI](https://github.com/remsky/Kokoro-FastAPI), published on loopback only:

    docker run -p 127.0.0.1:8880:8880 ghcr.io/remsky/kokoro-fastapi-cpu:latest

    [plugins.voice]
    tts_url = "http://127.0.0.1:8880/v1/audio/speech"
    tts_model = "kokoro"
    tts_voice = "af_heart"

## Hosted providers

A preset fills in the address, model and voice. It needs a key of yours, named by `*_key_file` or
`*_key_env`; no other variable is read.

    [plugins.voice]
    stt_provider = "groq"
    stt_key_file = "/absolute/path/to/key"   # mode 0600

These presets were written after the providers' documentation, read on 2026-12-27, and **not tried
with a real key**.

| Preset | Address | Model | Notes |
|---|---|---|---|
| `stt_provider = "openai"` | `https://api.openai.com/v1/audio/transcriptions` | `gpt-transcribe` | |
| `stt_provider = "groq"` | `https://api.groq.com/openai/v1/audio/transcriptions` | `whisper-large-v3-turbo` | |
| `stt_provider = "deepgram"` | `https://api.deepgram.com/v1/listen` | `nova-3` | `stt_prompt` is not sent; an empty language means "multi" |
| `stt_provider = "elevenlabs"` | `https://api.elevenlabs.io/v1/speech-to-text` | `scribe_v3` | `stt_prompt` is not sent |
| `tts_provider = "deepgram"` | `https://api.deepgram.com/v1/speak` | `aura-2-thalia-en` | the voice is the model: names begin with `aura-` |
| `tts_provider = "elevenlabs"` | `https://api.elevenlabs.io/v1/text-to-speech` | `eleven_flash_v2_5` | voice `JBFqnCBsd6RMkjVDRZzb`; the voice is added to the address |

`stt_url`, `tts_url`, `stt_model`, `tts_model` and `tts_voice` override the preset. A voice left
over from another server is refused by a provider that does not have it: clear `tts_voice`.

Not offered:

- **OpenAI speech output**: its models `tts-1`, `tts-1-hd` and `gpt-4o-mini-tts` end on
  6 January 2027, and the replacement it names, `gpt-realtime-2.1-mini`, cannot run on
  `/v1/audio/speech`.
- **Groq speech output**: English and Arabic only, 200 characters a request, WAV only.
- **Mistral**: its current transcription models are in public preview.

## Mixed: local ears, remote voice

    [plugins.voice]
    stt_url = "http://127.0.0.1:8178/v1/audio/transcriptions"
    tts_provider = "elevenlabs"
    tts_key_env = "MY_SPEECH_KEY"

## What a remote provider learns

A speech-to-text provider hears what you say; a text-to-speech provider reads what is spoken to
you. Each has its own rules about keeping it and learning from it: read them on its own pages
([OpenAI](https://developers.openai.com/api/docs/guides/speech-to-text),
[Groq](https://console.groq.com/docs/model),
[Deepgram](https://developers.deepgram.com/reference/speech-to-text/listen-pre-recorded),
[ElevenLabs](https://elevenlabs.io/docs/api-reference/speech-to-text/convert)).

What each provider's own pages say (read on 2026-12-27), and what this plugin does about it:

- **Deepgram** trains on requests in its
  [Model Improvement Program](https://dpgr.am/deepgram-mip) unless a request carries
  `mip_opt_out=true`. This plugin sends it on every Deepgram request, in both directions and also
  to an overridden address; such requests are, in Deepgram's words, "retained only for the
  duration necessary to process the request". The opt-out may cost more: Deepgram's API
  reference says only "Refer to our Docs for pricing impacts before setting this to true", and
  the pages read give no figure. `deepgram_model_improvement = true` leaves the parameter out,
  and Deepgram may then keep and use your audio and text.
- **ElevenLabs** retains data by default and may use it to train its models. Its per-request
  zero retention (`enable_logging=false`) is for select enterprise customers only, so it is not
  sent unless you set `elevenlabs_zero_retention = true` (both directions). With an ordinary
  account, turn training off in the account: Terms and privacy > Data use > "Improve the models
  for everyone"; until then ElevenLabs may use the data.
- **OpenAI** does not use API data for training unless the account opts in; its table names no
  abuse-monitoring retention for `/v1/audio/transcriptions`. No switch is sent.
- **Groq** retains nothing of an inference request by default; it may log inputs and outputs for
  reliability or abuse monitoring for up to 30 days, which the account's Data Controls can turn
  off. No switch is sent.
