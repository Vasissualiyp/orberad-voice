"""The hosted providers, played by the stand-in server through `*_url` overrides: every request,
the choice between the two directions, and what each kind of refusal becomes. No test contacts a
provider; their addresses are compared as constants."""

from __future__ import annotations

import logging

import pytest

from fakeservers import clients, closed_port_url
from orberad_voice import config, providers
from orberad_voice.errors import VoiceError
from orberad_voice.testing import (
    DEEPGRAM_STT_PATH,
    DEEPGRAM_TTS_PATH,
    ELEVENLABS_STT_PATH,
    ELEVENLABS_TTS_PATH,
    STT_PATH,
    FakeSpeechServer,
    webm_like,
)

AUDIO = webm_like()
KEY = "made-up-provider-key"
ENV = {"K": KEY}
SENTENCE = "the quick test sentence"
ELEVEN_VOICE = "JBFqnCBsd6RMkjVDRZzb"
STT_PATHS = {
    "openai": STT_PATH,
    "groq": STT_PATH,
    "deepgram": DEEPGRAM_STT_PATH,
    "elevenlabs": ELEVENLABS_STT_PATH,
}
TTS_PATHS = {"deepgram": DEEPGRAM_TTS_PATH, "elevenlabs": ELEVENLABS_TTS_PATH}


@pytest.fixture
def server():
    with FakeSpeechServer() as found:
        yield found


def _section(server, stt: str = "", tts: str = "", **extra):
    section = {}
    if stt:
        section |= {"stt_provider": stt, "stt_url": server.url + STT_PATHS[stt], "stt_key_env": "K"}
    if tts:
        section |= {"tts_provider": tts, "tts_url": server.url + TTS_PATHS[tts], "tts_key_env": "K"}
    return section | extra


def _stt(server, provider: str, ui=None, **extra):
    return clients(_section(server, stt=provider, **extra), ui, environ=ENV)[0]


def _tts(server, provider: str, ui=None, **extra):
    return clients(_section(server, tts=provider, **extra), ui, environ=ENV)[1]


def _refused(call) -> VoiceError:
    with pytest.raises(VoiceError) as found:
        call()
    return found.value


def test_the_preset_addresses_models_and_headers() -> None:
    found = {
        (kind, name): (p.url, p.model, p.header, p.scheme, p.voice)
        for kind, presets in providers.PRESETS.items()
        for name, p in presets.items()
    }
    bearer, token, xi = (
        ("Authorization", "Bearer "),
        ("Authorization", "Token "),
        ("xi-api-key", ""),
    )
    openai = "https://api.openai.com/v1/audio/transcriptions"
    groq = "https://api.groq.com/openai/v1/audio/transcriptions"
    assert found == {
        ("stt", "openai"): (openai, "gpt-transcribe", *bearer, ""),
        ("stt", "groq"): (groq, "whisper-large-v3-turbo", *bearer, ""),
        ("stt", "deepgram"): ("https://api.deepgram.com/v1/listen", "nova-3", *token, ""),
        ("stt", "elevenlabs"): (
            "https://api.elevenlabs.io/v1/speech-to-text",
            "scribe_v3",
            *xi,
            "",
        ),
        ("tts", "deepgram"): (
            "https://api.deepgram.com/v1/speak",
            "aura-2-thalia-en",
            *token,
            "",
        ),
        ("tts", "elevenlabs"): (
            "https://api.elevenlabs.io/v1/text-to-speech",
            "eleven_flash_v2_5",
            *xi,
            ELEVEN_VOICE,
        ),
    }


@pytest.mark.parametrize("kind", ["stt", "tts"])
def test_without_an_override_the_preset_address_is_used(kind: str) -> None:
    for name, preset in providers.PRESETS[kind].items():
        section = {f"{kind}_provider": name, f"{kind}_key_env": "K"}
        loaded = config.load(section, {}, environ=ENV)
        endpoint = getattr(loaded, kind)
        assert (endpoint.url, endpoint.model, endpoint.key) == (preset.url, preset.model, KEY)
        assert loaded.problems == () and getattr(loaded, "tts" if kind == "stt" else "stt") is None
        assert loaded.voice == preset.voice


def test_openai_request(server) -> None:
    stt = _stt(server, "openai", {"stt_language": "en-GB", "stt_prompt": "tests"})
    assert stt.transcribe(AUDIO).text == SENTENCE
    sent = server.requests[0]
    assert sent["headers"]["authorization"] == f"Bearer {KEY}"
    assert sent["fields"] == {
        "model": "gpt-transcribe",
        "response_format": "json",
        "prompt": "tests",
        "languages[]": "en",
        "file": AUDIO,
        "filename": "audio.webm",
    }
    stt.transcribe(AUDIO, language="", prompt="")
    assert set(server.requests[1]["fields"]) == {"model", "response_format", "file", "filename"}


def test_groq_request(server) -> None:
    stt = _stt(server, "groq", {"stt_language": "pt-BR", "stt_prompt": "tests"})
    assert stt.transcribe(AUDIO).text == SENTENCE
    sent = server.requests[0]
    assert sent["headers"]["authorization"] == f"Bearer {KEY}"
    assert sent["fields"] == {
        "model": "whisper-large-v3-turbo",
        "response_format": "json",
        "temperature": "0",
        "language": "pt",
        "prompt": "tests",
        "file": AUDIO,
        "filename": "audio.webm",
    }


def test_deepgram_transcription_request(server) -> None:
    stt = _stt(server, "deepgram", {"stt_prompt": "not sent"})
    assert stt.transcribe(AUDIO).text == SENTENCE
    stt.transcribe(AUDIO, language="en-US")
    first, second = server.requests
    assert first["headers"]["authorization"] == f"Token {KEY}"
    assert first["headers"]["content-type"] == "audio/webm"
    assert first["body"] == AUDIO and first["path"] == DEEPGRAM_STT_PATH
    assert first["query"] == {
        "model": "nova-3",
        "smart_format": "true",
        "language": "multi",
        "mip_opt_out": "true",
    }
    assert second["query"]["language"] == "en-US"


def test_elevenlabs_transcription_request(server) -> None:
    stt = _stt(server, "elevenlabs", {"stt_prompt": "not sent"})
    assert stt.transcribe(AUDIO).text == SENTENCE
    stt.transcribe(AUDIO, language="en-US")
    first, second = server.requests
    assert first["headers"]["xi-api-key"] == KEY and "authorization" not in first["headers"]
    assert first["query"] == {}  # zero retention only when asked for
    assert first["fields"] == {
        "model_id": "scribe_v3",
        "tag_audio_events": "false",
        "file": AUDIO,
        "filename": "audio.webm",
    }
    assert second["fields"]["language_code"] == "en"


@pytest.mark.parametrize(
    ("form", "query"),
    [
        ("mp3", {"encoding": "mp3"}),
        ("wav", {"encoding": "linear16", "container": "wav"}),
        ("opus", {"encoding": "opus", "container": "ogg"}),
    ],
)
def test_deepgram_speech_request(server, form: str, query: dict) -> None:
    assert _tts(server, "deepgram").speak(SENTENCE, format=form).audio
    sent = server.requests[0]
    assert sent["headers"]["authorization"] == f"Token {KEY}"
    assert sent["json"] == {"text": SENTENCE}
    assert sent["query"] == {"model": "aura-2-thalia-en", **query, "mip_opt_out": "true"}


def test_a_deepgram_voice_is_a_model(server) -> None:
    tts = _tts(server, "deepgram", {"tts_voice": "aura-2-other-en"}, tts_voices=["alloy"])
    tts.speak(SENTENCE)
    assert server.requests[0]["query"]["model"] == "aura-2-other-en"
    assert _refused(lambda: tts.speak(SENTENCE, voice="alloy")).code == "bad_request"
    _tts(server, "deepgram", tts_model="aura-2-own-en").speak(SENTENCE)
    assert server.requests[1]["query"]["model"] == "aura-2-own-en" and len(server.requests) == 2


@pytest.mark.parametrize(
    ("form", "output"),
    [("mp3", "mp3_44100_128"), ("wav", "wav_24000"), ("opus", "opus_48000_64")],
)
def test_elevenlabs_speech_request(server, form: str, output: str) -> None:
    assert _tts(server, "elevenlabs").speak(SENTENCE, format=form).audio
    sent = server.requests[0]
    assert sent["headers"]["xi-api-key"] == KEY
    assert sent["path"] == f"{ELEVENLABS_TTS_PATH}/{ELEVEN_VOICE}"
    assert sent["query"] == {"output_format": output}  # zero retention only when asked for
    assert sent["json"] == {"text": SENTENCE, "model_id": "eleven_flash_v2_5"}


def test_elevenlabs_voice_and_model_overrides(server) -> None:
    ui = {"tts_voice": "own.voice+1"}
    tts = _tts(server, "elevenlabs", ui, tts_model="other", tts_voices=[".", ".."])
    tts.speak(SENTENCE)
    assert server.requests[0]["path"] == f"{ELEVENLABS_TTS_PATH}/own.voice%2B1"
    assert server.requests[0]["json"]["model_id"] == "other"
    assert tts.status().default_voice == "own.voice+1"
    for voice in (".", ".."):
        assert _refused(lambda v=voice: tts.speak(SENTENCE, voice=v)).code == "bad_request"
    assert len(server.requests) == 1


def test_deepgram_is_asked_not_to_train_on_every_request(server) -> None:
    """Speech to text, the live preview, text to speech, all to an overridden address."""
    stt, tts = clients(_section(server, stt="deepgram", tts="deepgram"), environ=ENV)
    stt.transcribe(AUDIO)
    stt.transcribe(AUDIO, priority="preview")
    tts.speak(SENTENCE)
    tts.speak(SENTENCE, format="opus")
    assert len(server.requests) == 4
    assert all(sent["query"].get("mip_opt_out") == "true" for sent in server.requests)


def test_deepgram_model_improvement_leaves_the_opt_out_out(server) -> None:
    section = _section(server, stt="deepgram", tts="deepgram", deepgram_model_improvement=True)
    stt, tts = clients(section, environ=ENV)
    stt.transcribe(AUDIO)
    tts.speak(SENTENCE)
    assert [("mip_opt_out" in sent["query"]) for sent in server.requests] == [False, False]


def test_elevenlabs_zero_retention_only_when_asked(server) -> None:
    section = _section(server, stt="elevenlabs", tts="elevenlabs", elevenlabs_zero_retention=True)
    stt, tts = clients(section, environ=ENV)
    stt.transcribe(AUDIO)
    tts.speak(SENTENCE)
    first, second = server.requests
    assert first["query"] == {"enable_logging": "false"}
    assert second["query"] == {"output_format": "mp3_44100_128", "enable_logging": "false"}
    assert first["fields"]["model_id"] == "scribe_v3"


@pytest.mark.parametrize("name", ["deepgram_model_improvement", "elevenlabs_zero_retention"])
def test_a_privacy_switch_must_be_true_or_false(server, name: str) -> None:
    provider = name.split("_", maxsplit=1)[0]
    section = _section(server, stt=provider, tts=provider, **{name: "yes"})
    loaded = config.load(section, {}, environ=ENV)
    assert loaded.problems == (f"{name} is not true or false",)
    for endpoint in (loaded.stt, loaded.tts):  # the private way stays
        assert endpoint.query == ((("mip_opt_out", "true"),) if provider == "deepgram" else ())


def test_the_switches_touch_no_other_provider(server) -> None:
    extra = {"deepgram_model_improvement": False, "elevenlabs_zero_retention": True}
    stt = _stt(server, "groq", **extra)
    stt.transcribe(AUDIO)
    assert server.requests[0]["query"] == {}
    custom, _ = clients({"stt_url": server.url_stt, **extra}, environ=ENV)
    custom.transcribe(AUDIO)
    assert server.requests[1]["query"] == {}


def test_the_directions_are_independent(server) -> None:
    section = _section(server, stt="groq", tts="elevenlabs")
    stt, tts = clients(section, environ=ENV)
    assert (stt.status().provider, tts.status().provider) == ("groq", "elevenlabs")
    mixed = {"stt_url": server.url_stt, **_section(server, tts="deepgram")}
    stt, tts = clients(mixed, environ=ENV)
    assert (stt.status().provider, tts.status().provider) == ("custom", "deepgram")
    stt.transcribe(AUDIO)
    assert "authorization" not in server.requests[-1]["headers"]  # the key of the other side


@pytest.mark.parametrize(("kind", "provider"), [("stt", "openai"), ("tts", "elevenlabs")])
def test_a_preset_needs_a_key_that_the_settings_name(kind: str, provider: str) -> None:
    environ = {"OPENAI_API_KEY": KEY, "ELEVENLABS_API_KEY": KEY, "XI_API_KEY": KEY}
    loaded = config.load({f"{kind}_provider": provider}, {}, environ=environ)
    assert getattr(loaded, kind) is None
    assert loaded.problems == (
        f"{kind}_provider {provider} needs a key: set {kind}_key_file or {kind}_key_env",
    )


def test_openai_speech_is_not_offered() -> None:
    section = {"tts_provider": "openai", "tts_url": "https://example.com/s", "tts_key_env": "K"}
    loaded = config.load(section, {}, environ=ENV)
    assert loaded.tts is None and loaded.tts_provider == ""
    assert loaded.problems == (
        "OpenAI ends its speech models (tts-1, tts-1-hd, gpt-4o-mini-tts) on 6 January 2027; "
        "choose another provider or a server of your own",
    )


@pytest.mark.parametrize("value", ["mistral", KEY, 3, ["openai"]])
def test_an_unknown_provider_is_off(value) -> None:
    section = {"stt_provider": value, "stt_url": "https://example.com/s"}
    loaded = config.load(section, {}, environ={})
    assert loaded.stt is None
    assert loaded.problems == (
        "stt_provider must be one of: custom, openai, groq, deepgram, elevenlabs",
    )


def test_an_override_gets_no_key_over_plain_http() -> None:
    section = {"stt_provider": "openai", "stt_key_env": "K", "stt_url": "http://192.0.2.10/v1"}
    loaded = config.load(section, {}, environ=ENV)
    assert loaded.stt is None
    assert loaded.problems == ("stt: a key is never sent over plain http",)


def test_no_fallback_when_the_chosen_server_is_down(server) -> None:
    section = {"stt_url": closed_port_url(), **_section(server, tts="deepgram")}
    stt, _ = clients(section, environ=ENV)
    assert _refused(lambda: stt.transcribe(AUDIO)).code == "unreachable"
    assert server.requests == []


def _openai(code: str, kind: str = "invalid_request_error", **extra):
    return {"error": {"code": code, "type": kind, "message": "made up", **extra}}


def _deepgram(code: str, message: str = "made up"):
    return {"err_code": code, "err_msg": message}


def _eleven(code: str, kind: str, **extra):
    return {"detail": {"type": kind, "code": code, "message": "made up", **extra}}


@pytest.mark.parametrize(
    ("status", "body", "code"),
    [
        (401, _openai("invalid_api_key"), "refused"),
        (401, _deepgram("INVALID_AUTH", "Invalid credentials."), "refused"),
        (401, _eleven("invalid_api_key", "authentication_error"), "refused"),
        (403, _deepgram("INSUFFICIENT_PERMISSIONS"), "refused"),
        (402, _deepgram("ASR_PAYMENT_REQUIRED"), "quota"),
        (402, _eleven("insufficient_credits", "payment_required"), "quota"),
        (429, _openai("credit_balance_exhausted", "insufficient_quota"), "quota"),
        (429, _openai("organization_spend_limit_exceeded"), "quota"),
        (429, _openai("project_spend_limit_exceeded"), "quota"),
        (429, _openai("organization_usage_limit_exceeded"), "quota"),
        (429, _openai("slow_down", "rate_limit_error"), "busy"),
        (429, _deepgram("TOO_MANY_REQUESTS"), "busy"),
        (429, _eleven("concurrent_limit_exceeded", "rate_limit_error"), "busy"),
        (429, _eleven("daily_generation_limit_reached", "rate_limit_error"), "quota"),
        (429, b"slow down", "busy"),
        (404, _openai("model_not_found"), "model"),
        (404, _eleven("voice_not_found", "not_found"), "model"),
        (404, b"", "model"),
        (400, _openai("model_decommissioned"), "model"),
        (400, _openai("invalid_value", param="model"), "model"),
        (400, _deepgram("Bad Request", "No such model/language/tier combination found."), "model"),
        (400, _eleven("unsupported_model", "validation_error"), "model"),
        (403, _deepgram("X", "Project does not have access to the requested model."), "model"),
        (403, _eleven("model_access_denied", "authorization_error"), "model"),
        (400, _eleven("invalid_voice_id", "validation_error"), "model"),
        (403, _eleven("voice_access_denied", "authorization_error"), "model"),
        (403, _eleven("forbidden", "authorization_error"), "refused"),
        (400, _openai("invalid_value", param="prompt"), "bad_answer"),
        (400, _deepgram("Bad Request", "failed to process audio: corrupt or unsupported data"),
         "undecodable"),
        (500, _deepgram("X"), "bad_answer"),
        (503, b"[]", "bad_answer"),
    ],
)  # fmt: skip
def test_refusals(server, status: int, body, code: str) -> None:
    stt, tts = clients(_section(server, stt="deepgram", tts="deepgram"), environ=ENV)
    for path, call, client in (
        (DEEPGRAM_STT_PATH, lambda: stt.transcribe(AUDIO), stt),
        (DEEPGRAM_TTS_PATH, lambda: tts.speak(SENTENCE), tts),
    ):
        server.reply(path, status=status, body=body)
        assert _refused(call).code == code
        assert client.status().down_s == 0  # neither down


@pytest.mark.parametrize(
    ("header", "waited"), [("7", 7), ("9999999999", 60), ("soon", 0), (None, 0)]
)
def test_retry_after_is_passed_on_capped(server, header, waited: int) -> None:
    stt = _stt(server, "groq")
    server.reply(STT_PATH, status=429, retry_after=header)
    error = _refused(lambda: stt.transcribe(AUDIO))
    assert (error.code, error.retry_after) == ("busy", waited)


def test_a_refusal_does_not_count_as_up(server) -> None:
    stt = _stt(server, "groq")
    stt._health.unreachable()
    server.reply(STT_PATH, status=401)
    assert _refused(lambda: stt.transcribe(AUDIO)).code == "refused"
    assert stt.status().down_s > 0


def test_neither_the_key_nor_the_server_text_gets_out(server, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="orberad")
    said = "words of the server"
    stt = _stt(server, "openai")
    errors = []
    for status in (401, 402, 404, 429, 500):
        server.reply(STT_PATH, status=status, body=_openai(said, message=f"{said} {KEY}"))
        errors.append(_refused(lambda: stt.transcribe(AUDIO)))
    everything = caplog.text + repr(stt.status()) + repr(stt.loaded.stt) + repr(stt.loaded)
    everything += "".join(f"{e} {e!r} {e.__context__!r} {e.__cause__!r}" for e in errors)
    assert KEY not in everything and said not in everything


@pytest.mark.parametrize(
    ("url", "words"),
    [
        ("http://127.0.0.1:8178/x", "the computer that runs Orberad"),
        ("http://localhost/x", "the computer that runs Orberad"),
        ("http://[::1]:8/x", "the computer that runs Orberad"),
        ("http://[::ffff:127.0.0.1]/x", "the computer that runs Orberad"),
        ("http://192.0.2.10/x", "your own network"),
        ("http://198.51.100.7/x", "your own network"),
        ("http://[fd00::5]/x", "your own network"),
        ("http://[fe80::5]/x", "your own network"),
        ("http://8.8.8.8/x", "8.8.8.8"),
        ("http://box1:8178/x", "box1"),
        ("https://speech.example.com/x", "speech.example.com"),
        ("https://api.openai.com/v1/audio/transcriptions", "OpenAI (api.openai.com)"),
        ("https://api.groq.com/other", "Groq (api.groq.com)"),
        ("https://api.deepgram.com/v1/listen", "Deepgram (api.deepgram.com)"),
        ("https://api.elevenlabs.io/v1/speech-to-text", "ElevenLabs (api.elevenlabs.io)"),
        ("https://api.openai.com.example.com/x", "api.openai.com.example.com"),
    ],
)
def test_destination(url: str, words: str) -> None:
    assert providers.destination(url) == words


def test_an_overridden_preset_names_the_address_in_use(server) -> None:
    stt = _stt(server, "openai")
    assert stt.status().destination == "the computer that runs Orberad"
    elsewhere = {"stt_provider": "openai", "stt_url": "https://example.com/v1", "stt_key_env": "K"}
    assert clients(elsewhere, environ=ENV)[0].status().destination == "example.com"
    off, silent = clients({})
    assert (off.status().provider, off.status().destination) == ("custom", "")
    assert silent.status().destination == ""
