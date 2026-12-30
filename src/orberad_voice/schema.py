"""The two settings schemas: what the Settings page shows for the server and edits for a device.

Where the audio goes, what is sent with it, what may run and how much the server takes on are
marked `x-file-only`: the page shows them and the settings route refuses them.
"""

from __future__ import annotations

from typing import Any

from orberad_voice import providers
from orberad_voice.config import VoiceConfig


def _file_only(kind: str, default: Any, title: str, description: str) -> dict[str, Any]:
    rule: dict[str, Any] = {
        "type": kind,
        "title": title,
        "default": default,
        "description": description,
    }
    if kind == "array":
        rule["items"] = {"type": "string"}
    return {**rule, "x-file-only": True}


def _provider(kind: str, title: str, description: str) -> dict[str, Any]:
    rule = _file_only("string", providers.CUSTOM, title, description)
    return {**rule, "enum": list(providers.names(kind))}


PROVIDERS: dict[str, Any] = {
    "stt_provider": _provider(
        "stt",
        "Speech-to-text provider",
        "custom = the server at the address below; or a hosted provider, which needs a key.",
    ),
    "tts_provider": _provider(
        "tts",
        "Text-to-speech provider",
        "custom = the server at the address below; or a hosted provider, which needs a key.",
    ),
}

FILE_ONLY: dict[str, Any] = {
    **PROVIDERS,
    "deepgram_model_improvement": _file_only(
        "boolean",
        False,
        "Deepgram may train on requests",
        "Off = every Deepgram request carries mip_opt_out=true (Deepgram's documentation names "
        "pricing impacts). On = it is left out and Deepgram may keep and use the audio and text.",
    ),
    "elevenlabs_zero_retention": _file_only(
        "boolean",
        False,
        "ElevenLabs zero retention",
        "On = enable_logging=false on every ElevenLabs request; ElevenLabs offers this to select "
        "enterprise customers only.",
    ),
    "stt_url": _file_only(
        "string",
        "",
        "Speech-to-text address",
        "Speech-to-text server; empty = the provider's, or none.",
    ),
    "stt_model": _file_only(
        "string", "", "Speech-to-text model", 'Sent as "model" to the speech-to-text server.'
    ),
    "stt_key_env": _file_only(
        "string",
        "",
        "Speech-to-text token variable",
        "Name of the environment variable with its token.",
    ),
    "stt_key_file": _file_only(
        "string", "", "Speech-to-text token file", "Path of the file with its token."
    ),
    "tts_url": _file_only(
        "string",
        "",
        "Text-to-speech address",
        "Text-to-speech server; empty = the provider's, or none.",
    ),
    "tts_model": _file_only(
        "string", "", "Text-to-speech model", 'Sent as "model" to the text-to-speech server.'
    ),
    "tts_key_env": _file_only(
        "string",
        "",
        "Text-to-speech token variable",
        "Name of the environment variable with its token.",
    ),
    "tts_key_file": _file_only(
        "string", "", "Text-to-speech token file", "Path of the file with its token."
    ),
    "tts_voices": _file_only("array", [], "Allowed voices", "Voice names that may be asked for."),
    "max_seconds": _file_only(
        "integer", 120, "Longest recording (seconds)", "A recording stops itself after this long."
    ),
    "max_bytes": _file_only(
        "integer", 8_000_000, "Largest recording (bytes)", "The largest recording the server takes."
    ),
    "slots": _file_only("integer", 2, "Transcriptions at once", "Transcriptions at the same time."),
    "phantoms_extra": _file_only(
        "array", [], "Phrases to drop", "More phrases to drop from transcripts."
    ),
    "player": _file_only(
        "array", [], "Audio player", "Program that plays audio for `orberad voice say --play`."
    ),
}

SERVER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "title": "Voice",
    "properties": {
        **PROVIDERS,  # first on the page: they say where speech goes
        "stt_language": {
            "title": "Speech language",
            "type": "string",
            "default": "",
            "maxLength": 16,
            "pattern": "^[a-z]{0,3}(-[A-Za-z]{2,4})?$",
            "x-restart": True,
            "description": "Language code sent to the STT server, e.g. en; empty lets the server "
            "detect it. Takes effect after a restart.",
        },
        "stt_prompt": {
            "title": "Words to recognise",
            "type": "string",
            "default": "",
            "maxLength": 500,
            "x-restart": True,
            "description": "Words that help recognition (names, jargon). One line. "
            "Takes effect after a restart.",
        },
        "stt_timeout_s": {
            "title": "Speech-to-text time limit (seconds)",
            "description": "How long to wait for the speech-to-text server. "
            "Takes effect after a restart.",
            "type": "number",
            "default": 60,
            "minimum": 5,
            "maximum": 300,
            "x-restart": True,
        },
        "tts_voice": {
            "title": "Voice",
            "type": "string",
            "default": "",
            "maxLength": 40,
            "x-restart": True,
            "description": "Voice name; empty = the server's default. "
            "Takes effect after a restart.",
        },
        "tts_timeout_s": {
            "title": "Text-to-speech time limit (seconds)",
            "description": "How long to wait for the text-to-speech server. "
            "Takes effect after a restart.",
            "type": "number",
            "default": 5,
            "minimum": 2,
            "maximum": 30,
            "x-restart": True,
        },
        "live_preview": {
            "title": "Live preview",
            "type": "boolean",
            "default": False,
            "x-restart": True,
            "description": "Show a grey preview while dictating (more requests). "
            "Takes effect after a restart.",
        },
        **FILE_ONLY,
    },
}

_WHERE = {  # kind -> (what goes, what is said when nothing does)
    "stt": ("Dictated audio", "Speech to text is off: nothing is sent."),
    "tts": ("Text to be spoken", "Speech output is off: nothing is sent."),
}


def server_schema(loaded: VoiceConfig) -> dict[str, Any]:
    """SERVER_SCHEMA saying where, with this configuration, audio and text go."""
    properties = dict(SERVER_SCHEMA["properties"])
    for kind, endpoint in (("stt", loaded.stt), ("tts", loaded.tts)):
        what, off = _WHERE[kind]
        where = off
        if endpoint is not None:
            place = providers.destination(endpoint.url)
            verb = "stays on" if place == providers.HERE else "goes to"
            where = f"{what} {verb} {place}."
        rule = properties[f"{kind}_provider"]
        properties[f"{kind}_provider"] = {**rule, "description": f"{where} {rule['description']}"}
    return {**SERVER_SCHEMA, "properties": properties}


LEVEL: dict[str, Any] = {
    "type": "string",
    "enum": ["off", "low", "normal", "high"],
    "default": "off",
}

DEVICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "title": "Voice",
    "properties": {
        "end_snap": {
            **LEVEL,
            "title": "End with a double snap",
            "description": "A double finger snap ends a dictation.",
        },
        "end_clap": {
            **LEVEL,
            "title": "End with a double clap",
            "description": "A double clap ends a dictation.",
        },
        "end_knock": {
            **LEVEL,
            "title": "End with a double knock",
            "description": "A double knock on the desk ends a dictation.",
        },
        "clap_start": {
            "title": "Start with a double clap",
            **LEVEL,
            "description": "Desktop: a double clap starts a dictation; the microphone stays open. "
            "While this is on and no ending clap was chosen, a double clap also ends one.",
        },
        "send_after_gesture": {
            "title": "Send after a gesture",
            "type": "boolean",
            "default": True,
            "description": "Send the message 1.5 s after a gesture ended the dictation "
            "(Cancel keeps it).",
        },
    },
}
