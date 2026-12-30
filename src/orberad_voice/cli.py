"""`orberad voice`: try the configured speech servers by hand."""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
from typing import Any, TextIO

from orberad_voice import providers
from orberad_voice.errors import VoiceError
from orberad_voice.testing import tone_wav

SENTENCE = "the quick test sentence"
NO_PLAYER = "set [plugins.voice] player to a program that plays audio from stdin"
PLAY_TIMEOUT_S = 120
USAGE_CODES = ("bad_request", "too_short", "too_large", "too_long", "not_audio")


class _Failed(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _exit_status(error: VoiceError) -> int:
    if error.code in ("off", "refused", "quota", "model"):
        return 3
    return 2 if error.code in USAGE_CODES else 1


def _transcribe(args: argparse.Namespace, out: TextIO) -> int:
    stt = args.booted.services.require("voice.stt")
    status = stt.status()
    if not status.configured:
        raise VoiceError("off")
    try:
        with open(args.file, "rb") as handle:
            audio = handle.read(status.max_bytes + 1)
    except OSError as error:
        raise _Failed(2, "bad_request", f"cannot read the file: {error.strerror}") from None
    done = stt.transcribe(audio, language=args.language, priority="interactive")
    if args.json:
        found = {"text": done.text, "chars": done.chars, "ms": done.ms, "dropped": done.dropped}
        print(json.dumps(found, ensure_ascii=False), file=out)
    else:
        print(_printable(done.text), file=out)
    return 0


def _printable(text: str) -> str:
    """The server wrote it: nothing in it may steer the terminal."""
    return "".join(c if c.isprintable() else " " for c in text)


def _write(path: str, audio: bytes) -> None:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                os.fchmod(fd, 0o600)
            handle.write(audio)
    except OSError as error:
        raise _Failed(2, "bad_request", f"cannot write the file: {error.strerror}") from None


def _play(argv: tuple[str, ...], audio: bytes) -> None:
    try:
        done = subprocess.run(argv, input=audio, timeout=PLAY_TIMEOUT_S, check=False)
    except OSError:
        raise _Failed(2, "bad_request", NO_PLAYER) from None
    except subprocess.TimeoutExpired:
        raise _Failed(1, "error", "the player did not finish") from None
    if done.returncode:
        raise _Failed(1, "error", f"the player failed with status {done.returncode}")


def _say(args: argparse.Namespace, out: TextIO) -> int:
    if not args.output and not args.play:
        raise _Failed(2, "bad_request", "give -o FILE or --play")
    tts = args.booted.services.require("voice.tts")
    player = tts.loaded.player if tts.loaded else ()
    if args.play and not player:
        raise _Failed(2, "bad_request", NO_PLAYER)
    speech = tts.speak(args.text, voice=args.voice)
    found: dict[str, Any] = {"mime": speech.mime, "bytes": len(speech.audio), "ms": speech.ms}
    if args.output:
        _write(args.output, speech.audio)
        found["file"] = args.output
    else:
        _play(player, speech.audio)
    if args.json:
        print(json.dumps(found, ensure_ascii=False), file=out)
    elif args.output:
        print(f"{found['bytes']} bytes of {speech.mime} written", file=out)
    return 0


def _where_to_look(kind: str, code: str) -> str:
    """The settings a failure with `code` is about."""
    key = f"{kind}_key_file or {kind}_key_env"
    names = "stt_model" if kind == "stt" else "tts_model, tts_voice"
    model = f"{names} and {kind}_url"  # a wrong path is answered like a wrong model
    about = {
        "refused": key,
        "quota": f"the account of the key ({key})",
        "model": model,
        "timeout": f"{kind}_url and {kind}_timeout_s",
        "busy": "",  # nothing to change: try again
    }
    return about.get(code, f"{kind}_url and {kind}_provider")


def _try(kind: str, section: Any, status: Any, call: Any) -> dict[str, Any]:
    provider = section.get(f"{kind}_provider") or providers.CUSTOM
    found = {
        "provider": provider if provider in providers.names(kind) else "unknown",
        "destination": status.destination,
    }
    if not section.get(f"{kind}_url") and provider == providers.CUSTOM:
        return {"state": "off", **found}
    if not status.configured:
        return {"state": "fail", "error": "not usable, see the problems", **found}
    try:
        return {"state": "ok", "ms": call().ms, **found}
    except VoiceError as error:
        look = _where_to_look(kind, error.code)
        return {"state": "fail", "error": error.message, "look_at": look, **found}


def _line(kind: str, entry: dict[str, Any]) -> str:
    detail = entry.get("error") or (f"{entry['ms']} ms" if "ms" in entry else "")
    where = f", {entry['destination']}" if entry["destination"] else ""
    line = f"{kind}: {entry['state']} [{entry['provider']}{where}]"
    line += f" ({detail})" if detail else ""
    return line + (f"; look at {entry['look_at']}" if entry.get("look_at") else "")


def _check(args: argparse.Namespace, out: TextIO) -> int:
    stt = args.booted.services.require("voice.stt")
    tts = args.booted.services.require("voice.tts")
    section = args.booted.config.section("plugins.voice")
    found: dict[str, Any] = {
        "stt": _try(
            "stt",
            section,
            stt.status(),
            lambda: stt.transcribe(tone_wav(1.0), priority="interactive"),
        ),
        "tts": _try("tts", section, tts.status(), lambda: tts.speak(SENTENCE)),
        "problems": list(stt.loaded.problems) if stt.loaded else [],
    }
    if args.json:
        print(json.dumps(found, ensure_ascii=False), file=out)
    else:
        for kind in ("stt", "tts"):
            print(_line(kind, found[kind]), file=out)
        for problem in found["problems"]:
            print(f"problem: {problem}", file=out)
    return int(any(found[kind]["state"] == "fail" for kind in ("stt", "tts")))


class VoiceCommand:
    @staticmethod
    def configure(parser: argparse.ArgumentParser) -> None:
        commands = parser.add_subparsers(dest="voice_command", metavar="SUBCOMMAND")
        sub = commands.add_parser("transcribe", help="turn a recording into text")
        sub.add_argument("file", metavar="FILE")
        sub.add_argument("--language", help="language code; empty lets the server detect it")
        sub = commands.add_parser("say", help="turn text into speech")
        sub.add_argument("text", metavar="TEXT")
        sub.add_argument("--voice")
        how = sub.add_mutually_exclusive_group()
        how.add_argument("-o", dest="output", metavar="FILE", help="write the audio to FILE")
        how.add_argument("--play", action="store_true", help="pipe the audio to the player")
        commands.add_parser(
            "check",
            help="check the config and try both speech servers (a remote provider may charge)",
            description="Send a one second tone and one test sentence to the configured speech "
            "servers. A remote provider may charge for them.",
        )

    @staticmethod
    def run(args: argparse.Namespace, out: TextIO) -> int:
        handlers = {"transcribe": _transcribe, "say": _say, "check": _check}
        try:
            handler = handlers.get(args.voice_command)
            if handler is None:
                raise _Failed(2, "bad_request", "give a subcommand: transcribe, say or check")
            return handler(args, out)
        except VoiceError as error:
            failed = _Failed(_exit_status(error), error.code, error.message)
        except _Failed as error:
            failed = error
        if args.json:
            line = json.dumps({"error": failed.message, "code": failed.code})
        else:
            line = f"orberad voice: {failed.message}"
        print(line, file=sys.stderr)
        return failed.status


COMMAND = VoiceCommand
