from __future__ import annotations

import hikari
import pytest
from github_bot import (
    CHANNEL,
    ERROR_ICON,
    GUILD,
    GitHubBot,
    chosen_connection,
    option,
)
from hub_fakes import CREATED_AT, FakeGitHubService
from librebots.tools.v1.github_pb2 import (
    CONNECTION_STATUS_ACTIVE,
    CONNECTION_STATUS_PAUSED,
    PROBLEM_KIND_UNSPECIFIED,
    PROBLEM_KIND_WEBHOOK_GONE,
    TARGET_KIND_REPOSITORY,
    Connection,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools.ext.github.replies import choice_value, is_github_name

TO_CHANNEL = option("channel", CHANNEL, hikari.OptionType.CHANNEL)
FORGED = [
    "**bold** and [a link](https://example.org)",
    "libre-bots/hub\n# A heading",
    "a" * 5000,
]
REPAIR = "</github channel:900>"

type GitHub = tuple[FakeGitHubService, GitHubServiceStub]


def named(fake: FakeGitHubService, target: str, *, paused: bool = False) -> Connection:
    return fake.add(
        Connection(
            id="hub",
            guild_id=GUILD,
            channel_id=CHANNEL,
            webhook_id=590,
            url="http://localhost:8080/github/hub",
            target_kind=TARGET_KIND_REPOSITORY,
            target=target,
            status=CONNECTION_STATUS_PAUSED if paused else CONNECTION_STATUS_ACTIVE,
            pause_reason=PROBLEM_KIND_WEBHOOK_GONE if paused else PROBLEM_KIND_UNSPECIFIED,
            created_at=CREATED_AT,
        )
    )


def shows_nothing_of(target: str, texts: list[str]) -> bool:
    return not [text for text in texts if target in text or target[:40] in text]


@pytest.mark.parametrize(
    ("target", "github_like"),
    [
        ("libre-bots", True),
        ("libre-bots/hub", True),
        ("my_org/my.repo_name-2", True),
        ("mona_octocorp/tools", True),
        ("mona octocorp/tools", False),
        ("my-org/my.repo_name-2", True),
        ("a" * 39 + "/" + "b" * 100, True),
        ("a" * 40, False),
        ("a" * 39 + "/" + "b" * 101, False),
        ("libre-bots/hub/extra", False),
        ("libre-bots/hub\n", False),
        ("", False),
    ],
)
def test_only_names_that_look_like_githubs_count(target: str, github_like: bool) -> None:
    assert is_github_name(target) is github_like


@pytest.mark.parametrize("target", FORGED, ids=["markdown", "newline", "long"])
async def test_list_shows_an_unusual_name_as_such(bot: GitHubBot, github: GitHub, target: str) -> None:
    named(github[0], target)

    answer = await bot.command("list")

    assert answer.texts[1].startswith("### Unusual name\nRepository in <#200>")
    assert shows_nothing_of(target, answer.texts)


@pytest.mark.parametrize("target", FORGED, ids=["markdown", "newline", "long"])
async def test_the_hint_shows_an_unusual_name_as_such(bot: GitHubBot, github: GitHub, target: str) -> None:
    named(github[0], target, paused=True)

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint == [
        f"{ERROR_ICON} A connection with an unusual name is paused: its webhook was deleted. {REPAIR} repairs it."
    ]


@pytest.mark.parametrize("target", FORGED, ids=["markdown", "newline", "long"])
@pytest.mark.parametrize(
    ("subcommand", "line", "text"),
    [
        ("channel", 1, "I now post GitHub's events for a connection with an unusual name in <#200>."),
        ("remove", 1, "I no longer post GitHub's events for a connection with an unusual name in <#200>."),
        ("secret", 0, "# "),
    ],
)
async def test_each_reply_shows_an_unusual_name_as_such(
    bot: GitHubBot, github: GitHub, target: str, subcommand: str, line: int, text: str
) -> None:
    named(github[0], target)
    options = [chosen_connection("hub"), TO_CHANNEL] if subcommand == "channel" else [chosen_connection("hub")]

    answer = await bot.command(subcommand, *options)

    if subcommand == "secret":
        assert answer.texts[0].endswith("\n-# For a connection with an unusual name in <#200>.")
    else:
        assert answer.texts[line] == text
    assert shows_nothing_of(target, answer.texts)


@pytest.mark.parametrize("target", FORGED, ids=["markdown", "newline", "long"])
async def test_the_connection_option_shows_an_unusual_name_as_such(bot: GitHubBot, github: GitHub, target: str) -> None:
    named(github[0], target)

    assert await bot.offered("remove", "") == [("Unusual name in #github", choice_value("hub"))]


async def test_an_unusual_name_reads_in_german(bot: GitHubBot, github: GitHub) -> None:
    named(github[0], FORGED[0], paused=True)

    listed = await bot.command("list", locale=hikari.Locale.DE)
    removed = await bot.command("remove", chosen_connection("hub"), locale=hikari.Locale.DE)

    assert listed.texts[1].startswith("### Ungewöhnlicher Name\n")
    assert removed.texts[1] == (
        "Ich poste die Events von GitHub für eine Verbindung mit einem ungewöhnlichen Namen in <#200> nicht mehr."
    )


async def test_the_german_hint_names_an_unusual_name(bot: GitHubBot, github: GitHub) -> None:
    named(github[0], FORGED[0], paused=True)

    answer = await bot.command("add", TO_CHANNEL, locale=hikari.Locale.DE)

    assert answer.hint == [
        f"{ERROR_ICON} Eine Verbindung mit einem ungewöhnlichen Namen ist pausiert: Der Webhook wurde gelöscht. "
        f"{REPAIR} repariert das."
    ]


async def test_markdown_in_a_github_name_is_escaped_in_messages_only(bot: GitHubBot, github: GitHub) -> None:
    named(github[0], "mona_octocorp/my_repo", paused=True)

    listed = await bot.command("list")
    rotated = await bot.command("secret", chosen_connection("hub"))
    offered = await bot.offered("remove", "")

    assert listed.texts[1].startswith("### mona\\_octocorp/my\\_repo\n")
    assert rotated.hint is not None
    assert rotated.hint[0].startswith(f"{ERROR_ICON} **mona\\_octocorp/my\\_repo** is paused")
    assert rotated.texts[0].endswith("For the repository **mona\\_octocorp/my\\_repo** in <#200>.")
    assert offered == [("mona_octocorp/my_repo in #github", choice_value("hub"))]
