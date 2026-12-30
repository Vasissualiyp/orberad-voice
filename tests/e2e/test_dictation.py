"""Dictating into the message box of an agent."""

from __future__ import annotations

import re

import pytest
from orberad.testing import browser, web
from playwright.sync_api import expect

from . import audio
from .conftest import SPOKEN, STT_PATH, WEBM, Voice

pytestmark = pytest.mark.e2e

# speech must be on record for 300 ms; the file starts with half a second of quiet
SPEAK_MS = 1600
INSERTED = re.compile(rf"^Please {SPOKEN} ?$")


def dictate(found: Voice, ms: int = SPEAK_MS) -> None:
    """Press the microphone, let it listen, press it again."""
    found.mic.click()
    expect(found.mic).to_have_attribute("aria-pressed", "true")
    found.page.wait_for_timeout(ms)
    found.mic.click()


def key_focus(found: Voice) -> None:
    """Give the chat the key focus without a text field."""
    found.page.locator("[data-log]").click(position={"x": 5, "y": 5})


def test_no_mic_when_off(voice) -> None:
    with voice(stt=False) as found:
        found.chat()
        expect(found.mic).to_have_count(0)
        key_focus(found)
        found.page.keyboard.press("v")
        found.page.wait_for_timeout(500)
        assert found.count("captures") == 0
        state = found.page.evaluate("fetch('/api/x/voice/state').then((r) => r.json())")
        assert state["stt"] is False


def test_dictate_inserts_at_caret_and_does_not_send(voice) -> None:
    with voice() as found:
        found.chat()
        found.box.fill("Please ")
        found.mic.click()
        expect(found.mic).to_have_attribute("aria-pressed", "true")
        expect(found.mic).to_have_attribute("data-state", "recording")
        expect(found.page.get_by_role("timer", name="Recording time")).to_contain_text("0:0")
        expect(found.page.get_by_role("button", name="Cancel dictation")).to_be_visible()
        expect(found.box).to_be_editable()
        found.page.wait_for_timeout(SPEAK_MS)
        found.mic.click()
        expect(found.box).to_have_value(INSERTED)
        expect(found.mic).to_have_attribute("aria-pressed", "false")
        expect(found.page.locator(".voice-live")).to_be_hidden()
        assert found.posted("/send") == []
        (request,) = found.transcriptions()
        data = request["fields"]["file"]
        assert data.startswith(WEBM)


def test_the_worklet_is_what_listens(voice) -> None:
    with voice() as found:
        found.chat()
        dictate(found)
        expect(found.box).to_have_value(re.compile(SPOKEN))
        assert found.count("worklets") >= 1
        assert found.count("processors") == 0


def test_cancel_uploads_nothing(voice) -> None:
    with voice() as found:
        found.chat()
        found.box.fill("kept")
        found.mic.click()
        expect(found.mic).to_have_attribute("aria-pressed", "true")
        found.page.wait_for_timeout(SPEAK_MS)
        found.page.get_by_role("button", name="Cancel dictation").click()
        expect(found.mic).to_have_attribute("data-state", "idle")
        found.page.wait_for_timeout(500)
        expect(found.box).to_have_value("kept")
        assert found.transcriptions() == []


def test_v_and_escape_keys(voice) -> None:
    with voice() as found:
        found.chat()
        key_focus(found)
        found.page.keyboard.press("v")
        expect(found.mic).to_have_attribute("aria-pressed", "true")
        found.page.keyboard.press("Escape")
        expect(found.mic).to_have_attribute("data-state", "idle")
        assert found.transcriptions() == []

        found.page.keyboard.press("v")
        expect(found.mic).to_have_attribute("aria-pressed", "true")
        found.page.wait_for_timeout(SPEAK_MS)
        found.page.keyboard.press("v")
        expect(found.box).to_have_value(re.compile(SPOKEN))
        # the focus stayed where it was, so the next key is a command and not a letter
        expect(found.box).not_to_be_focused()

        found.page.keyboard.press("?")
        expect(found.page.locator(".sheet[open]")).to_contain_text("Dictate")


def test_escape_while_typing_cancels(voice) -> None:
    with voice() as found:
        found.chat()
        found.mic.click()
        expect(found.mic).to_have_attribute("aria-pressed", "true")
        found.box.press("a")
        found.box.press("Escape")
        expect(found.mic).to_have_attribute("data-state", "idle")
        expect(found.box).to_have_value("a")
        assert found.transcriptions() == []


def test_server_error_keeps_text_and_shows_toast(voice, speech) -> None:
    speech.reply(STT_PATH, status=500, body={"error": "something broke"})
    with voice() as found:
        found.watch.allow("502")
        found.chat()
        found.box.fill("kept")
        dictate(found)
        expect(
            found.page.locator(".toast").filter(has_text="Transcriber unavailable")
        ).to_be_visible()
        expect(found.box).to_have_value("kept")
        expect(found.mic).to_have_attribute("data-offline", "")
        expect(found.mic).to_have_attribute("title", re.compile("cannot be reached"))


def test_denied_permission_explains(voice) -> None:
    deny = """navigator.mediaDevices.getUserMedia = () =>
      Promise.reject(new DOMException('no', 'NotAllowedError'));"""
    with voice(scripts=[deny]) as found:
        found.chat()
        found.mic.click()
        expect(found.page.locator(".toast").filter(has_text="Microphone blocked")).to_be_visible()
        expect(found.mic).to_have_attribute("aria-pressed", "false")


def test_insecure_page_explains(voice) -> None:
    insecure = "Object.defineProperty(window, 'isSecureContext', {get: () => false});"
    with voice(scripts=[insecure]) as found:
        found.chat()
        expect(found.mic).to_have_attribute("aria-disabled", "true")
        # aria-disabled is not the disabled attribute: a press opens the explanation
        found.mic.click(force=True)
        expect(found.page.locator(".sheet[open]")).to_contain_text("HTTPS or on localhost")
        assert found.count("captures") == 0


def test_silence_not_uploaded(voice) -> None:
    with voice(wav=audio.silence()) as found:
        found.chat()
        dictate(found)
        expect(found.page.locator(".toast").filter(has_text="No speech heard")).to_be_visible()
        assert found.transcriptions() == []


def test_leaving_the_chat_stops_the_recording(voice) -> None:
    with voice() as found:
        found.chat()
        found.mic.click()
        expect(found.mic).to_have_attribute("aria-pressed", "true")
        found.page.evaluate("async () => (await import('@orberad/sdk')).nav.go('/app/agents')")
        expect(found.mic).to_have_count(0)
        found.page.wait_for_timeout(500)
        assert found.transcriptions() == []


def test_send_during_dictation_sends_after_insert(voice) -> None:
    with voice() as found:
        found.chat()
        found.mic.click()
        found.page.wait_for_timeout(SPEAK_MS)
        # the box is empty: the running dictation alone lets Send be pressed
        with found.page.expect_request(lambda r: r.url.endswith("/send")) as sent:
            found.page.locator(".composer button.send").click()
        assert SPOKEN in sent.value.post_data_json["text"]
        expect(found.mic).to_have_attribute("data-state", "idle")
        expect(found.page.locator(".composer button.send")).to_be_disabled()


def test_send_keeps_the_text_when_the_dictation_fails(voice, speech) -> None:
    speech.reply(STT_PATH, status=500, body={"error": "broken"})
    with voice() as found:
        found.watch.allow("502")
        found.watch.allow("failed before a send")
        found.chat()
        found.box.fill("kept")
        found.mic.click()
        found.page.wait_for_timeout(SPEAK_MS)
        found.page.locator(".composer button.send").click()
        expect(found.page.locator(".toast").filter(has_text="Not sent")).to_be_visible()
        expect(found.box).to_have_value("kept")
        assert found.posted("/send") == []


def test_the_new_agent_prompt_takes_dictation(voice) -> None:
    with voice() as found:
        found.page.goto(f"{found.server.url}app/new")
        found.mic.click()
        expect(found.mic).to_have_attribute("aria-pressed", "true")
        popover = found.page.locator(".voice-popover")
        expect(popover.locator(".voice-timer")).to_be_in_viewport()
        line, button = popover.bounding_box(), found.mic.bounding_box()
        prompt = found.page.locator("textarea.new-prompt").bounding_box()
        assert line["x"] >= button["x"] + button["width"]  # beside its button
        assert line["y"] >= prompt["y"] + prompt["height"]  # and over no word of the prompt
        found.page.wait_for_timeout(SPEAK_MS)
        found.mic.click()
        expect(found.page.locator("textarea.new-prompt")).to_have_value(re.compile(SPOKEN))
        expect(popover).to_be_hidden()  # no empty box stays under the prompt


def test_viewer_sees_no_mic(voice) -> None:
    with voice() as found:
        session = web.HttpSession(found.server.url)
        link = found.page.evaluate(
            """async () => {
              const session = await (await fetch('/api/session')).json();
              const answer = await fetch('/api/pair', {method: 'POST', headers: {
                'content-type': 'application/json', 'x-orberad-csrf': session.csrf,
                'x-orberad-via': 'click'}, body: JSON.stringify({via: 'click', viewer: true})});
              return (await answer.json()).link;
            }"""
        )
        assert session and link
        context = found.page.context.browser.new_context(**browser.DESKTOP)
        context.set_default_timeout(10_000)
        page = context.new_page()
        browser.paired_page(found.server, page, link)
        viewer = Voice(page, found.server, found.speech, found.watch)
        viewer.chat(box=False)
        page.wait_for_timeout(1000)
        expect(viewer.mic).to_have_count(0)
        status = page.evaluate("fetch('/api/x/voice/state').then((r) => r.status)")
        assert status == 403
