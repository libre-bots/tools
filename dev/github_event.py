"""Sends one of GitHub's example deliveries to a connection's payload URL, signed with its secret, as GitHub would.

    uv run python dev/github_event.py <payload url> <secret> <example>

The examples are the files in `dev/github-events`; the part of a file's name before the first `-` is the event, so
`ping-organization` is a ping from an organisation.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

EXAMPLES = Path(__file__).parent / "github-events"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Send a signed GitHub example delivery to a connection.")
    parser.add_argument("url", help="the connection's payload URL")
    parser.add_argument("secret", help="the connection's secret")
    parser.add_argument("example", choices=sorted(path.stem for path in EXAMPLES.glob("*.json")))
    arguments = parser.parse_args(argv)
    if not arguments.url.startswith(("http://", "https://")):
        parser.error("the payload URL starts with http:// or https://")

    request = signed_delivery(arguments.url, arguments.secret, arguments.example)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            print(response.status, response.read().decode().strip())
    except urllib.error.HTTPError as exc:
        print(exc.code, exc.read().decode().strip(), file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"The hub did not answer: {exc.reason}", file=sys.stderr)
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
