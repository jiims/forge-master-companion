"""A report or an idea goes to GitHub by way of the browser, and nothing private with it."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from forge_master import feedback
from forge_master.ui import app, feedback_dialog
from forge_master.update import UpdateError


@pytest.fixture
def opened(monkeypatch):
    """The addresses that would have gone to the browser."""
    found: list[str] = []
    monkeypatch.setattr(
        feedback_dialog.QDesktopServices, "openUrl",
        lambda url: found.append(bytes(url.toEncoded()).decode()) or True,
    )
    return found


def read(address: str) -> tuple[str, str]:
    parts = urlsplit(address)
    assert (parts.netloc, parts.path) == ("github.com", "/jiims/forge-master-helper/issues/new")
    asked = parse_qs(parts.query, strict_parsing=True)
    assert set(asked) == {"title", "body"}
    return asked["title"][0], asked["body"][0]


@pytest.mark.parametrize("kind, start", [("bug", "Bug: "), ("idea", "Idea: "), ("report", "Report: ")])
def test_github_opens_with_the_words(window, opened, kind, start) -> None:
    dialog, words = window._feedback, 'Eggs & "pets" #1 100% + ü\nsecond line'
    window._feedback_button.click()
    assert dialog.isVisible() and not dialog.send.isEnabled()
    dialog.kinds[kind].click()
    dialog.title.setText("Eggs & pets #2 = 50%+")
    dialog.words.setPlainText(words)
    dialog.send.click()
    title, body = read(opened[0])
    assert title == f"{start}Eggs & pets #2 = 50%+"
    assert body.startswith(words) and "Forge Master Companion 1." in body
    assert not dialog.isVisible() and not dialog.title.text() and not dialog.words.toPlainText()


def test_long_text_goes_by_the_clipboard(window, opened) -> None:
    dialog, words = window._feedback, "ü long story " * 400
    window._feedback_button.click()
    dialog.title.setText("ü" * 200)
    dialog.words.setPlainText(words)
    dialog.send.click()
    assert len(opened[0]) <= feedback.LONGEST
    assert "Ctrl+V" in read(opened[0])[1]
    assert app.QApplication.clipboard().text().startswith(words.strip())


def test_nothing_private_goes_along(window, opened) -> None:
    dialog = window._feedback
    window._feedback_button.click()
    dialog.title.setText("x")
    dialog.words.setPlainText(f"{Path.home()}/thing https://discord.com/api/webhooks/123456/abc-DEF_ghi")
    dialog.send.click()
    body = read(opened[0])[1]
    assert "abc-DEF" not in body and f"{Path.home()}/" not in body


def test_what_was_typed_stays_until_it_is_sent(window, monkeypatch) -> None:
    dialog = window._feedback
    monkeypatch.setattr(feedback_dialog.QDesktopServices, "openUrl", lambda url: False)
    window._feedback_button.click()
    dialog.title.setText("a title")
    dialog.words.setPlainText("some words")
    dialog.send.click()
    assert dialog.isVisible() and "did not open" in dialog.problem.text()
    assert app.QApplication.clipboard().text().startswith("a title\n\nsome words")
    dialog.reject()
    window._feedback_button.click()
    assert dialog.title.text() == "a title" and dialog.words.toPlainText() == "some words"
    assert dialog.problem.isHidden()


def test_a_file_is_only_made_when_asked_for(window, opened) -> None:
    dialog = window._feedback
    for kind, wanted, files in (("bug", False, 0), ("idea", True, 0), ("bug", True, 1)):
        window._feedback_button.click()
        dialog.kinds[kind].click()
        dialog.with_file.setChecked(wanted)
        dialog.title.setText("a title")
        dialog.send.click()
        if window._writing is not None:
            window._writing.join()
        found = list(app.BUGS_DIRECTORY.glob("*.zip")) if app.BUGS_DIRECTORY.exists() else []
        assert len(found) == files, kind


def test_the_key_is_only_asked_for_when_github_wants_one(window, monkeypatch) -> None:
    page = window._settings_page
    assert page._key.isHidden() and page._key_hint.isHidden() and page._key_make.isHidden()
    window._updater.fail("update_no_connection")
    assert page._key.isHidden()
    window._updater.fail(UpdateError("update_need_key").key)
    assert not page._key.isHidden() and not page._key_hint.isHidden() and not page._key_make.isHidden()
    window._updater._become("newest")
    assert page._key.isHidden()
