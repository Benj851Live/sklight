"""Tests for the checks every request to the local web page must pass (sklight_ui.Handler).

Two questions are asked of every address the page answers:

1. Does a request that changes something need the access token? The token is the page's only
   guard against another web page in the same browser sending commands (a cross-site request): the
   other page cannot know it. A refused request must have no effect at all.
2. Does every answer carry the usual security headers?

The handler is driven through a stand-in connection that holds the request bytes and records the
answer, so no web server is started and no port is opened. Everything the handler could touch
(the Bluetooth fleet, the settings file, the background threads, the process exit) is replaced by
a recorder first, so a request that gets through changes nothing outside the test.
"""

import ast
import inspect
import io
import json
from types import SimpleNamespace

import pytest

import sklight_ui as ui

TOKEN = "correct-token-for-tests"

# Every address the page answers, found by reading the source in test_route_list_matches_the_code.
GET_ROUTES = ["/", "/api/state", "/api/scan", "/api/quit"]
POST_ROUTES = ["/api/set", "/api/label", "/api/preset"]
# The routes that change something. The two GET ones do change something: a scan starts the radio,
# quit closes the app. They are guarded by the token like the POST ones.
CHANGING_ROUTES = [("GET", "/api/scan"), ("GET", "/api/quit")] + [("POST", p) for p in POST_ROUTES]

# A body that each POST route accepts, so a request that is let through ends in its normal action.
POST_BODIES = {
    "/api/set": {"targets": "all", "kind": "power", "on": True},
    "/api/label": {"mac": "aa:bb:cc:dd:ee:01", "label": "Porch"},
    "/api/preset": {"add": {"n": "Test", "kind": "rgb", "r": 1, "g": 2, "b": 3}},
}

# The headers an answer from a web page like this is expected to carry.
SECURITY_HEADERS = ["X-Content-Type-Options", "X-Frame-Options", "Content-Security-Policy", "Referrer-Policy"]

# KNOWN GAP, listed for the owner (see SECURITY.md): the page sets none of the headers above on any
# answer. Each answer is named "<METHOD> <path>" or by what it is. The test below accepts a missing
# header only for a name in this list, and fails when a listed answer starts carrying all of the
# headers (then delete its line) or when an answer that is not listed lacks one. So the list can
# only shrink; a new route or a new kind of answer cannot join it by accident.
ANSWERS_WITHOUT_SECURITY_HEADERS = {
    "GET /",
    "GET /api/state",
    "GET /api/scan",
    "GET /api/quit",
    "GET /api/unknown (404)",
    "POST /api/set",
    "POST /api/label",
    "POST /api/preset",
    "POST /api/unknown (404)",
    "GET / without the token (403)",
    "POST /api/set without the token (403)",
}


class FakeConnection:
    """Stands in for the socket: hands the handler the request bytes, keeps what it answers."""

    def __init__(self, request_bytes):
        self.request_bytes = request_bytes
        self.answer = b""

    def makefile(self, mode, bufsize=-1):
        return io.BytesIO(self.request_bytes)

    def sendall(self, data):
        self.answer += bytes(data)


class Effects:
    """Records everything the handler could do outside itself."""

    def __init__(self):
        self.calls = []

    def record(self, name, result=None):
        def recorder(*args, **kwargs):
            self.calls.append(name)
            for arg in args:
                if inspect.iscoroutine(arg):
                    arg.close()  # the work is not run; closing it avoids a "never awaited" warning
            return result

        return recorder


@pytest.fixture(autouse=True)
def known_token(monkeypatch):
    monkeypatch.setattr(ui, "TOKEN", TOKEN)


@pytest.fixture
def effects(monkeypatch):
    seen = Effects()
    monkeypatch.setattr(ui, "run_async", seen.record("run_async", SimpleNamespace(result=lambda timeout=None: None)))
    monkeypatch.setattr(ui, "save_cfg", seen.record("save_cfg"))
    monkeypatch.setattr(ui.APP, "apply", seen.record("apply"))
    monkeypatch.setattr(ui.APP, "cfg", {"labels": {}, "scenes": {}, "presets": [], "known": [], "expected": 0})
    monkeypatch.setattr(ui.threading, "Thread", seen.record("thread", SimpleNamespace(start=lambda: None)))
    monkeypatch.setattr(ui.os, "_exit", seen.record("exit"))
    return seen


def ask(method, path, token=True, body=None):
    """Send one request to the handler; return (status code, headers by lower-case name, body bytes).

    `token` is True for the right token, False for none, or the text to send as the token."""
    if token is True:
        target = f"{path}?t={TOKEN}"
    elif token is False:
        target = path
    else:
        target = f"{path}?t={token}"
    payload = json.dumps(body).encode() if body is not None else b""
    head = f"{method} {target} HTTP/1.1\r\nHost: test\r\nContent-Length: {len(payload)}\r\n\r\n"
    connection = FakeConnection(head.encode() + payload)
    ui.Handler(connection, ("127.0.0.1", 0), SimpleNamespace())
    head_bytes, _, answer_body = connection.answer.partition(b"\r\n\r\n")
    lines = head_bytes.decode("latin-1").split("\r\n")
    status = int(lines[0].split()[1])
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    return status, headers, answer_body


def routes_tested_in(function_name):
    """The route strings that Handler.<function_name> compares the request path with."""
    tree = ast.parse(inspect.getsource(getattr(ui.Handler, function_name)).lstrip())
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and isinstance(node.left, ast.Name) and node.left.id == "path":
            found += [c.value for c in node.comparators if isinstance(c, ast.Constant)]
    return found


def test_route_list_matches_the_code():
    """A new route in the page must be added to the lists above, or this test fails."""
    assert sorted(routes_tested_in("do_GET")) == sorted(GET_ROUTES)
    assert sorted(routes_tested_in("do_POST")) == sorted(POST_ROUTES)


def test_the_stand_in_connection_reaches_the_handler():
    """Control: with the right token a read-only request is answered 200 with the page state."""
    status, headers, body = ask("GET", "/api/state")
    assert status == 200
    assert headers["content-type"] == "application/json"
    assert "lanterns" in json.loads(body)


@pytest.mark.parametrize("method,path", CHANGING_ROUTES)
def test_a_changing_request_without_the_token_is_refused_and_does_nothing(effects, method, path):
    body = POST_BODIES.get(path)
    status, _headers, answer_body = ask(method, path, token=False, body=body)
    assert status == 403
    assert answer_body == b""
    assert effects.calls == []


@pytest.mark.parametrize("method,path", CHANGING_ROUTES)
def test_a_changing_request_with_a_wrong_token_is_refused_and_does_nothing(effects, method, path):
    status, _headers, answer_body = ask(method, path, token="wrong", body=POST_BODIES.get(path))
    assert status == 403
    assert answer_body == b""
    assert effects.calls == []


@pytest.mark.parametrize(
    "method,path,expected_effects",
    [
        ("GET", "/api/scan", ["run_async"]),
        ("GET", "/api/quit", ["run_async", "thread"]),
        ("POST", "/api/set", ["apply"]),
        ("POST", "/api/label", ["save_cfg"]),
        ("POST", "/api/preset", ["save_cfg"]),
    ],
)
def test_the_same_request_with_the_token_does_its_work(effects, method, path, expected_effects):
    """Control for the two tests above: they would not mean anything if the stand-ins hid the effect."""
    status, _headers, _body = ask(method, path, body=POST_BODIES.get(path))
    assert status == 200
    assert effects.calls == expected_effects


def test_every_route_needs_the_token_even_one_that_does_not_exist(effects):
    for method in ("GET", "POST"):
        status, _headers, _body = ask(method, "/api/unknown", token=False)
        assert status == 403
    assert effects.calls == []


def test_the_token_is_only_read_from_the_address_not_from_the_body(effects):
    status, _headers, _body = ask("POST", "/api/set", token=False, body={"t": TOKEN, "kind": "power"})
    assert status == 403
    assert effects.calls == []


def answers_to_check():
    """(name, how to ask) for every kind of answer the page gives."""
    cases = []
    for path in GET_ROUTES:
        cases.append((f"GET {path}", ("GET", path, True, None)))
    cases.append(("GET /api/unknown (404)", ("GET", "/api/unknown", True, None)))
    for path in POST_ROUTES:
        cases.append((f"POST {path}", ("POST", path, True, POST_BODIES[path])))
    cases.append(("POST /api/unknown (404)", ("POST", "/api/unknown", True, {})))
    cases.append(("GET / without the token (403)", ("GET", "/", False, None)))
    cases.append(("POST /api/set without the token (403)", ("POST", "/api/set", False, POST_BODIES["/api/set"])))
    return cases


@pytest.mark.parametrize("name,request_args", answers_to_check(), ids=[name for name, _ in answers_to_check()])
def test_every_answer_carries_the_security_headers_or_is_a_known_gap(effects, name, request_args):
    method, path, token, body = request_args
    _status, headers, _body = ask(method, path, token=token, body=body)
    missing = [h for h in SECURITY_HEADERS if h.lower() not in headers]
    if name in ANSWERS_WITHOUT_SECURITY_HEADERS:
        assert missing, f"{name} now carries every security header: remove it from the known-gap list"
    else:
        assert not missing, f"{name} lacks the security headers {missing}"


def test_the_known_gap_list_names_only_answers_that_exist():
    assert ANSWERS_WITHOUT_SECURITY_HEADERS <= {name for name, _ in answers_to_check()}
