"""Sends one of GitHub's example deliveries to a connection's payload URL, signed with its secret, as GitHub would.

    GITHUB_EVENT_SECRET=... uv run python dev/github_event.py <payload url> <example>

The secret comes from `GITHUB_EVENT_SECRET`, or else the script asks for it, so that it stays out of command lines.
The examples are the files in `dev/github-events`; the part of a file's name before the first `-` is the event, so
`ping-organization` is a ping from an organisation.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

EXAMPLES = Path(__file__).parent / "github-events"
SECRET_VARIABLE = "GITHUB_EVENT_SECRET"
TIMEOUT = 10


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Send a signed GitHub example delivery to a connection.")
    parser.add_argument("url", help="the connection's payload URL")
    parser.add_argument("example", choices=sorted(path.stem for path in EXAMPLES.glob("*.json")))
    arguments = parser.parse_args(argv)
    if not arguments.url.startswith(("http://", "https://")):
        parser.error("the payload URL starts with http:// or https://")
    secret = os.environ.get(SECRET_VARIABLE) or getpass.getpass("The connection's secret: ")
    if not secret:
        parser.error(f"the secret is empty; set {SECRET_VARIABLE} or type it when asked")

    request = signed_delivery(arguments.url, secret, arguments.example)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            print(response.status, response.read().decode().strip())
    except urllib.error.HTTPError as exc:
        print(exc.code, exc.read().decode().strip(), file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"The hub did not answer: {exc.reason}", file=sys.stderr)
        return 1
    except TimeoutError:
        print(f"The hub did not finish its answer within {TIMEOUT} seconds", file=sys.stderr)
        return 1
    return 0


def signed_delivery(url: str, secret: str, example: str) -> urllib.request.Request:
    """A POST of the example to `url` with GitHub's headers and a new delivery id."""
    body = (EXAMPLES / f"{example}.json").read_bytes()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "GitHub-Hookshot/example",
        "X-GitHub-Event": example.partition("-")[0],
        "X-GitHub-Delivery": str(uuid.uuid4()),
        "X-Hub-Signature-256": signature(secret, body),
    }
    return urllib.request.Request(url, data=body, headers=headers, method="POST")


def signature(secret: str, body: bytes) -> str:
    """GitHub's `X-Hub-Signature-256` of `body`: its HMAC-SHA256 under the secret, in hex, after `sha256=`."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
