from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
import uuid
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import github_event
import pytest
from github_event import EXAMPLES, SECRET_VARIABLE, main, signature, signed_delivery

URL = "http://localhost:8080/github/connection-1"


def test_the_signature_matches_githubs_documented_example() -> None:
    # The example from GitHub's guide to validating webhook deliveries.
    signed = signature("It's a Secret to Everybody", b"Hello, World!")

    assert signed == "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"


def test_a_delivery_carries_githubs_headers_and_a_signed_body() -> None:
    request = signed_delivery(URL, "secret-1", "push")
    body = request.data
    assert isinstance(body, bytes)

    assert request.full_url == URL
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/json"
    assert request.get_header("X-github-event") == "push"
    assert uuid.UUID(request.get_header("X-github-delivery") or "")
    expected = hmac.new(b"secret-1", body, hashlib.sha256).hexdigest()
    assert request.get_header("X-hub-signature-256") == f"sha256={expected}"
    assert body == (EXAMPLES / "push.json").read_bytes()


def test_every_delivery_gets_a_new_id() -> None:
    first = signed_delivery(URL, "secret-1", "ping")
    second = signed_delivery(URL, "secret-1", "ping")

    assert first.get_header("X-github-delivery") != second.get_header("X-github-delivery")


@pytest.mark.parametrize(
    ("example", "event"),
    [("ping-organization", "ping"), ("pull_request", "pull_request"), ("workflow_run", "workflow_run")],
)
def test_the_event_is_the_name_before_the_first_dash(example: str, event: str) -> None:
    assert signed_delivery(URL, "secret-1", example).get_header("X-github-event") == event


def test_the_examples_cover_the_events_the_relay_posts() -> None:
    examples = {path.stem for path in EXAMPLES.glob("*.json")}

    assert {"ping", "ping-organization", "push", "pull_request", "issues", "release", "workflow_run"} <= examples
    assert (EXAMPLES / "LICENSE.octokit-webhooks").is_file()


def test_the_workflow_run_example_is_a_failed_run() -> None:
    run = json.loads((EXAMPLES / "workflow_run.json").read_text(encoding="utf-8"))

    assert (run["action"], run["workflow_run"]["conclusion"]) == ("completed", "failure")


def test_an_unknown_example_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main([URL, "fork"])

    assert "invalid choice" in capsys.readouterr().err


def test_a_hub_that_does_not_answer_fails(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["http://127.0.0.1:1/github/connection-1", "ping"]) == 1
    assert "The hub did not answer" in capsys.readouterr().err


class FakeRelay(BaseHTTPRequestHandler):
    received: list[tuple[Message[str, str], bytes]] = []

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        FakeRelay.received.append((self.headers, body))
        self.send_response(202)
        self.end_headers()
        self.wfile.write(b"queued\n")

    def log_message(self, format: str, *args: object) -> None:
        pass


class StallingRelay(BaseHTTPRequestHandler):
    """Answers with its headers and then sends no body."""

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(202)
        self.send_header("Content-Length", "100")
        self.end_headers()
        self.wfile.flush()
        time.sleep(1)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def relaying(handler: type[BaseHTTPRequestHandler]) -> Generator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/github/connection-1"
    finally:
        stopping = threading.Thread(target=server.shutdown, daemon=True)
        stopping.start()
        stopping.join(timeout=5)
        thread.join(timeout=5)
        server.server_close()
        assert not stopping.is_alive() and not thread.is_alive(), "the fake relay did not stop within 5 seconds"


def answering(typed: str) -> Callable[[str], str]:
    def ask(prompt: str) -> str:
        return typed

    return ask


@pytest.fixture(autouse=True)
def secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SECRET_VARIABLE, "secret-1")


@pytest.fixture
def relay() -> Iterator[str]:
    FakeRelay.received = []
    with relaying(FakeRelay) as url:
        yield url


def test_main_sends_the_signed_example(relay: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([relay, "release"]) == 0

    ((headers, body),) = FakeRelay.received
    assert headers["X-GitHub-Event"] == "release"
    assert hmac.compare_digest(
        headers["X-Hub-Signature-256"], "sha256=" + hmac.new(b"secret-1", body, hashlib.sha256).hexdigest()
    )
    assert capsys.readouterr().out == "202 queued\n"


@pytest.mark.parametrize("url", ["", "localhost:8080/github/connection-1"], ids=["empty", "no-scheme"])
def test_a_payload_url_without_http_is_refused(url: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main([url, "ping"])

    assert "the payload URL starts with http:// or https://" in capsys.readouterr().err


def test_the_secret_is_asked_for_when_the_environment_has_none(
    relay: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(SECRET_VARIABLE)
    monkeypatch.setattr(github_event.getpass, "getpass", answering("secret-2"))

    assert main([relay, "ping"]) == 0

    ((headers, body),) = FakeRelay.received
    assert headers["X-Hub-Signature-256"] == "sha256=" + hmac.new(b"secret-2", body, hashlib.sha256).hexdigest()


def test_an_empty_secret_is_refused(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv(SECRET_VARIABLE)
    monkeypatch.setattr(github_event.getpass, "getpass", answering(""))

    with pytest.raises(SystemExit):
        main([URL, "ping"])

    assert "the secret is empty" in capsys.readouterr().err


def test_an_answer_that_stops_halfway_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(github_event, "TIMEOUT", 0.2)

    with relaying(StallingRelay) as url:
        assert main([url, "ping"]) == 1

    assert "The hub did not finish its answer within 0.2 seconds" in capsys.readouterr().err
