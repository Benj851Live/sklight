"""Tests for the local web page's access-token check (sklight_ui.Handler._auth).

The check is called on a stand-in request object, so no web server is started and no port is opened.
"""

from types import SimpleNamespace

import pytest

import sklight_ui as ui

TOKEN = "correct-token-for-tests"


@pytest.fixture(autouse=True)
def known_token(monkeypatch):
    monkeypatch.setattr(ui, "TOKEN", TOKEN)


def check(path):
    """Run the access check for a request to `path`; return (allowed, status codes sent)."""
    sent = []
    request = SimpleNamespace(path=path, send_response=sent.append, end_headers=lambda: None)
    return ui.Handler._auth(request), sent


def test_the_right_token_is_let_through_without_an_answer_being_sent():
    allowed, sent = check(f"/api/state?t={TOKEN}")
    assert allowed is True
    assert sent == []


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/api/state",
        "/api/state?t=",
        "/api/state?t=wrong",
        f"/api/state?t={TOKEN}x",
        f"/api/state?t={TOKEN[:-1]}",
        f"/api/state?token={TOKEN}",
        f"/api/state?T={TOKEN}",
    ],
)
def test_anything_else_is_answered_403(path):
    allowed, sent = check(path)
    assert allowed is False
    assert sent == [403]
