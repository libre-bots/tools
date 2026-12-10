from __future__ import annotations

import hikari
import pytest
from github_bot import (
    CHANNEL,
    ERROR_ICON,
    GUILD,
    SUCCESS_ICON,
    GitHubBot,
    chosen_connection,
    option,
    role,
)
from hub_fakes import CREATED_AT, FakeGitHubService
from librebots.tools.v1.github_pb2 import (
    CONNECTION_STATUS_ACTIVE,
    CONNECTION_STATUS_PAUSED,
    PROBLEM_KIND_UNSPECIFIED,
    PROBLEM_KIND_WEBHOOK_GONE,
    TARGET_KIND_REPOSITORY,
    TARGET_KIND_UNSPECIFIED,
    Connection,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

DELETED_CHANNEL = hikari.Snowflake(299)
TO_CHANNEL = option("channel", CHANNEL, hikari.OptionType.CHANNEL)
REPAIR = "</github channel:900>"

type GitHub = tuple[FakeGitHubService, GitHubServiceStub]


def paused(fake: FakeGitHubService, connection_id: str, target: str, channel_id: int = CHANNEL) -> Connection:
    return fake.add(
        Connection(
            id=connection_id,
            guild_id=GUILD,
            channel_id=channel_id,
            webhook_id=500 + len(fake.connections),
            target_kind=TARGET_KIND_REPOSITORY if target else TARGET_KIND_UNSPECIFIED,
            target=target,
            status=CONNECTION_STATUS_PAUSED,
            pause_reason=PROBLEM_KIND_WEBHOOK_GONE,
            created_at=CREATED_AT,
        )
    )


def webhook_line(target: str) -> str:
    return f"{ERROR_ICON} {target} is paused: its webhook was deleted. {REPAIR} repairs it."


def channel_line(target: str) -> str:
    return f"{ERROR_ICON} {target} is paused: its channel was deleted. {REPAIR} repairs it."


async def test_add_puts_a_red_hint_about_a_paused_connection_above_its_reply(bot: GitHubBot, github: GitHub) -> None:
    paused(github[0], "hub", "libre-bots/hub")

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint == [webhook_line("**libre-bots/hub**")]
    assert answer.texts[0].startswith(f"# {SUCCESS_ICON} GitHub connected to <#200>")


async def test_the_hint_says_when_the_channel_was_deleted(bot: GitHubBot, github: GitHub) -> None:
    paused(github[0], "hub", "libre-bots/hub", DELETED_CHANNEL)

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint == [channel_line("**libre-bots/hub**")]


async def test_the_hint_names_a_connection_without_a_target_by_its_wait(bot: GitHubBot, github: GitHub) -> None:
    paused(github[0], "new", "")

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint == [webhook_line("A connection still waiting for GitHub")]


@pytest.mark.parametrize(
    ("locale", "line"),
    [
        (hikari.Locale.EN_US, "**libre-bots/hub** is paused for a reason this version does not know."),
        (hikari.Locale.DE, "**libre-bots/hub** ist pausiert, aus einem Grund, den diese Version nicht kennt."),
    ],
)
async def test_the_hint_names_no_cause_for_a_pause_it_does_not_know(
    bot: GitHubBot, github: GitHub, locale: hikari.Locale, line: str
) -> None:
    paused(github[0], "hub", "libre-bots/hub").pause_reason = PROBLEM_KIND_UNSPECIFIED

    answer = await bot.command("add", TO_CHANNEL, locale=locale)

    assert answer.hint == [f"{ERROR_ICON} {line}"]


async def test_the_hint_has_a_line_for_each_of_three_paused_connections(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    paused(fake, "hub", "libre-bots/hub")
    paused(fake, "kit", "libre-bots/kit", DELETED_CHANNEL)
    fake.add(Connection(id="web", guild_id=GUILD, channel_id=CHANNEL, status=CONNECTION_STATUS_ACTIVE))
    paused(fake, "tools", "libre-bots/tools")

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint == [
        "\n".join(
            [
                webhook_line("**libre-bots/hub**"),
                channel_line("**libre-bots/kit**"),
                webhook_line("**libre-bots/tools**"),
            ]
        )
    ]


async def test_the_hint_counts_more_than_three_paused_connections(bot: GitHubBot, github: GitHub) -> None:
    for name in ("hub", "kit", "tools", "web"):
        paused(github[0], name, f"libre-bots/{name}")

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint == [f"{ERROR_ICON} 4 connections are paused. </github list:900> shows them."]


async def test_the_hint_speaks_the_callers_language(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    paused(fake, "hub", "libre-bots/hub")
    paused(fake, "kit", "libre-bots/kit", DELETED_CHANNEL)
    paused(fake, "new", "")

    answer = await bot.command("add", TO_CHANNEL, locale=hikari.Locale.DE)

    assert answer.hint == [
        f"{ERROR_ICON} **libre-bots/hub** ist pausiert: Der Webhook wurde gelöscht. {REPAIR} repariert das.\n"
        f"{ERROR_ICON} **libre-bots/kit** ist pausiert: Der Kanal wurde gelöscht. {REPAIR} repariert das.\n"
        f"{ERROR_ICON} Eine Verbindung, die noch auf GitHub wartet, ist pausiert: Der Webhook wurde gelöscht. "
        f"{REPAIR} repariert das."
    ]


async def test_the_hint_counts_in_german_too(bot: GitHubBot, github: GitHub) -> None:
    for name in ("hub", "kit", "tools", "web"):
        paused(github[0], name, f"libre-bots/{name}")

    answer = await bot.command("add", TO_CHANNEL, locale=hikari.Locale.DE)

    assert answer.hint == [f"{ERROR_ICON} 4 Verbindungen sind pausiert. </github list:900> zeigt sie."]


async def test_without_paused_connections_there_is_no_hint(bot: GitHubBot, github: GitHub) -> None:
    github[0].add(Connection(id="hub", guild_id=GUILD, channel_id=CHANNEL, status=CONNECTION_STATUS_ACTIVE))

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint is None


async def test_add_stops_before_its_webhook_when_the_hub_cannot_list(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    paused(fake, "hub", "libre-bots/hub")
    fake.unlistable = True

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint is None
    assert answer.texts[0] == "### Not reachable right now"
    bot.rest.create_webhook.assert_not_awaited()


async def test_a_refusal_carries_the_hint_too(bot: GitHubBot, github: GitHub) -> None:
    paused(github[0], "hub", "libre-bots/hub")
    bot.roles[GUILD] = role(GUILD, hikari.Permissions.NONE)

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint == [webhook_line("**libre-bots/hub**")]
    assert answer.texts[0] == f"### {ERROR_ICON} Missing permissions"


async def test_secret_puts_the_hint_above_its_reply(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    paused(fake, "hub", "libre-bots/hub")
    fake.add(Connection(id="kit", guild_id=GUILD, channel_id=CHANNEL, target="libre-bots/kit"))

    answer = await bot.command("secret", chosen_connection("kit"))

    assert answer.hint == [webhook_line("**libre-bots/hub**")]
    assert answer.texts[0] == f"# {SUCCESS_ICON} New secret\n-# For **libre-bots/kit** in <#200>."


async def test_secret_stops_when_the_hub_cannot_list(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    paused(fake, "hub", "libre-bots/hub")
    fake.unlistable = True

    answer = await bot.command("secret", chosen_connection("hub"))

    assert answer.hint is None
    assert answer.texts[0] == "### Not reachable right now"
    assert fake.rotated == []


async def test_channel_leaves_out_the_connection_it_repairs(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    paused(fake, "hub", "libre-bots/hub")
    paused(fake, "kit", "libre-bots/kit")

    answer = await bot.command("channel", chosen_connection("hub"), TO_CHANNEL)

    assert answer.hint == [webhook_line("**libre-bots/kit**")]
    assert answer.texts[0] == f"### {SUCCESS_ICON} Channel set"


async def test_channel_repairing_the_only_paused_connection_shows_no_hint(bot: GitHubBot, github: GitHub) -> None:
    paused(github[0], "hub", "libre-bots/hub")

    answer = await bot.command("channel", chosen_connection("hub"), TO_CHANNEL)

    assert answer.hint is None


async def test_channel_refused_still_names_the_connection_in_the_hint(bot: GitHubBot, github: GitHub) -> None:
    paused(github[0], "hub", "libre-bots/hub")
    bot.roles[GUILD] = role(GUILD, hikari.Permissions.NONE)

    answer = await bot.command("channel", chosen_connection("hub"), TO_CHANNEL)

    assert answer.hint == [webhook_line("**libre-bots/hub**")]
    assert answer.texts[0] == f"### {ERROR_ICON} Missing permissions"


async def test_remove_leaves_out_the_connection_it_removes(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    paused(fake, "hub", "libre-bots/hub")
    paused(fake, "kit", "libre-bots/kit")

    answer = await bot.command("remove", chosen_connection("kit"))

    assert answer.hint == [webhook_line("**libre-bots/hub**")]
    assert answer.texts[0] == f"### {SUCCESS_ICON} Connection removed"


async def test_remove_of_an_unknown_connection_shows_the_hint(bot: GitHubBot, github: GitHub) -> None:
    paused(github[0], "hub", "libre-bots/hub")

    answer = await bot.command("remove", chosen_connection("gone"))

    assert answer.hint == [webhook_line("**libre-bots/hub**")]
    assert answer.texts[0] == f"### {ERROR_ICON} Unknown connection"


async def test_list_shows_the_paused_connections_without_the_hint(bot: GitHubBot, github: GitHub) -> None:
    paused(github[0], "hub", "libre-bots/hub")

    answer = await bot.command("list")

    assert answer.hint is None
    assert "Paused: the webhook I post with was deleted" in answer.texts[1]


async def test_list_says_when_it_does_not_know_the_reason_for_a_pause(bot: GitHubBot, github: GitHub) -> None:
    paused(github[0], "hub", "libre-bots/hub").pause_reason = PROBLEM_KIND_UNSPECIFIED

    answer = await bot.command("list")

    assert f"{ERROR_ICON} Paused: a reason this version does not know" in answer.texts[1]
