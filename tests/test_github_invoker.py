from __future__ import annotations

import logging
from http import HTTPStatus

import hikari
import pytest
from github_bot import (
    ADMINS,
    CALLER,
    CHANNEL,
    ERROR_ICON,
    GUILD,
    ME,
    RED,
    SUCCESS_ICON,
    GitHubBot,
    chosen_connection,
    option,
    overwrite,
    role,
    text_channel,
)
from hub_fakes import CREATED_AT, FakeGitHubService
from librebots.tools.v1.github_pb2 import (
    CONNECTION_STATUS_ACTIVE,
    CONNECTION_STATUS_PAUSED,
    PROBLEM_KIND_UNSPECIFIED,
    PROBLEM_KIND_WEBHOOK_GONE,
    TARGET_KIND_REPOSITORY,
    Connection,
    Webhook,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

NEW_CHANNEL = hikari.Snowflake(201)
DELETED_CHANNEL = hikari.Snowflake(299)
TO_CHANNEL = option("channel", CHANNEL, hikari.OptionType.CHANNEL)
TO_NEW_CHANNEL = option("channel", NEW_CHANNEL, hikari.OptionType.CHANNEL)
HUB = chosen_connection("hub")
NO_WEBHOOKS = overwrite(hikari.Permissions.NONE, hikari.Permissions.MANAGE_WEBHOOKS)
NO_VIEW = overwrite(hikari.Permissions.NONE, hikari.Permissions.VIEW_CHANNEL)
STARTING = [
    f"### {ERROR_ICON} Just a moment",
    "I'm still starting up and don't know this server's channels yet.",
    "-# Try again in a few seconds.",
]
UNKNOWN = [
    f"### {ERROR_ICON} Unknown connection",
    "This server has no such connection.",
    "-# Choose one from the list the option offers, or look at </github list:900>.",
]

type GitHub = tuple[FakeGitHubService, GitHubServiceStub]


def refused_in(channel_id: int, missing: str = "the permission Manage Webhooks") -> list[str]:
    return [
        f"### {ERROR_ICON} Missing permission",
        f"In <#{channel_id}> you need {missing} for this.",
        "-# Someone who may manage webhooks there, or an administrator, can do it.",
    ]


def connection(
    fake: FakeGitHubService, connection_id: str = "hub", channel_id: int = CHANNEL, *, paused: bool = False
) -> Connection:
    return fake.add(
        Connection(
            id=connection_id,
            guild_id=GUILD,
            channel_id=channel_id,
            webhook_id=590 + len(fake.connections),
            target_kind=TARGET_KIND_REPOSITORY,
            target=f"libre-bots/{connection_id}",
            status=CONNECTION_STATUS_PAUSED if paused else CONNECTION_STATUS_ACTIVE,
            pause_reason=PROBLEM_KIND_WEBHOOK_GONE if paused else PROBLEM_KIND_UNSPECIFIED,
            created_at=CREATED_AT,
        )
    )


def without_webhooks_for_everyone(bot: GitHubBot) -> None:
    """@everyone may view and send but not manage webhooks; the bot keeps them in the first channel through its own
    overwrite."""
    bot.roles[GUILD] = role(GUILD, hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.SEND_MESSAGES)
    bot.channel.permission_overwrites = {ME: overwrite(hikari.Permissions.MANAGE_WEBHOOKS, hikari.Permissions.NONE)}


def before_the_guild_arrives(bot: GitHubBot) -> None:
    bot.cache.get_guild.return_value = None
    bot.cache.get_guild_channel.side_effect = None
    bot.cache.get_guild_channel.return_value = None
    bot.cache.get_roles_view_for_guild.return_value = {}
    bot.rest.fetch_roles.return_value = list(bot.roles.values())


async def test_add_needs_the_invokers_manage_webhooks_in_the_channel(bot: GitHubBot, github: GitHub) -> None:
    bot.channel.permission_overwrites = {CALLER: NO_WEBHOOKS}

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.accent == RED
    assert answer.texts == refused_in(CHANNEL)
    bot.rest.create_webhook.assert_not_awaited()
    assert github[0].created == []


async def test_the_invokers_refusal_speaks_german(bot: GitHubBot) -> None:
    bot.channel.permission_overwrites = {CALLER: NO_WEBHOOKS}

    answer = await bot.command("add", TO_CHANNEL, locale=hikari.Locale.DE)

    assert answer.texts == [
        f"### {ERROR_ICON} Fehlendes Recht",
        "In <#200> brauchst du dafür das Recht Webhooks verwalten.",
        "-# Das kann jemand tun, der dort Webhooks verwalten darf, oder ein Admin.",
    ]


async def test_an_administrator_needs_no_permission_in_the_channel(bot: GitHubBot) -> None:
    bot.channel.permission_overwrites = {CALLER: NO_WEBHOOKS}
    bot.caller.permissions = hikari.Permissions.ADMINISTRATOR

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.texts[0].startswith(f"# {SUCCESS_ICON} GitHub connected to <#200>")


async def test_channel_needs_the_invokers_manage_webhooks_where_the_connection_posts(
    bot: GitHubBot, github: GitHub
) -> None:
    connection(github[0])
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "releases")
    bot.channel.permission_overwrites = {CALLER: NO_WEBHOOKS}

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    assert answer.texts == refused_in(CHANNEL)
    bot.rest.create_webhook.assert_not_awaited()


async def test_channel_needs_the_invokers_manage_webhooks_in_the_new_channel(bot: GitHubBot, github: GitHub) -> None:
    connection(github[0])
    releases = text_channel(NEW_CHANNEL, "releases")
    releases.permission_overwrites = {CALLER: NO_WEBHOOKS}
    bot.channels[NEW_CHANNEL] = releases

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    assert answer.texts == refused_in(NEW_CHANNEL)
    bot.rest.create_webhook.assert_not_awaited()
    assert github[0].updated == []


@pytest.mark.parametrize("admin", [False, True], ids=["role", "administrator"])
async def test_a_connection_whose_channel_is_gone_is_repaired_with_server_wide_manage_webhooks(
    bot: GitHubBot, github: GitHub, admin: bool
) -> None:
    fake, _ = github
    connection(fake, channel_id=DELETED_CHANNEL, paused=True)
    without_webhooks_for_everyone(bot)
    if admin:
        bot.roles[ADMINS] = role(ADMINS, hikari.Permissions.VIEW_CHANNEL)
        bot.caller.permissions = hikari.Permissions.ADMINISTRATOR

    answer = await bot.command("channel", HUB, TO_CHANNEL)

    assert answer.texts[0] == f"### {SUCCESS_ICON} Channel set"
    assert fake.connections["hub"].channel_id == CHANNEL


@pytest.mark.parametrize("subcommand", ["channel", "remove", "secret"])
async def test_a_connection_whose_channel_is_gone_is_unknown_without_server_wide_manage_webhooks(
    bot: GitHubBot, github: GitHub, subcommand: str
) -> None:
    fake, _ = github
    connection(fake, channel_id=DELETED_CHANNEL, paused=True)
    without_webhooks_for_everyone(bot)
    bot.roles[ADMINS] = role(ADMINS, hikari.Permissions.VIEW_CHANNEL)
    bot.channel.permission_overwrites = {
        ME: overwrite(hikari.Permissions.MANAGE_WEBHOOKS, hikari.Permissions.NONE),
        CALLER: overwrite(hikari.Permissions.MANAGE_WEBHOOKS, hikari.Permissions.NONE),
    }
    options = [HUB, TO_CHANNEL] if subcommand == "channel" else [HUB]

    answer = await bot.command(subcommand, *options)
    listed = await bot.command("list")

    assert answer.texts == UNKNOWN
    assert (fake.updated, fake.deleted, fake.rotated) == ([], [], [])
    assert not [text for text in listed.texts if "libre-bots/hub" in text]


async def test_secret_refuses_a_connection_whose_channel_is_gone(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection(fake, channel_id=DELETED_CHANNEL, paused=True)

    answer = await bot.command("secret", HUB)
    german = await bot.command("secret", HUB, locale=hikari.Locale.DE)

    assert answer.accent == RED
    assert answer.texts == [
        f"### {ERROR_ICON} Channel deleted",
        "The channel for the repository **libre-bots/hub** was deleted, so a new secret is of no use yet.",
        "-# Repair the connection with </github channel:900> first.",
    ]
    assert german.texts == [
        f"### {ERROR_ICON} Kanal gelöscht",
        "Der Kanal für das Repository **libre-bots/hub** wurde gelöscht, deshalb nützt ein neues Secret noch nichts.",
        "-# Repariere die Verbindung zuerst mit </github channel:900>.",
    ]
    assert fake.rotated == []


@pytest.mark.parametrize("subcommand", ["channel", "remove", "secret"])
async def test_a_connection_in_a_channel_the_invoker_cannot_view_is_unknown(
    bot: GitHubBot, github: GitHub, subcommand: str
) -> None:
    fake, _ = github
    connection(fake)
    bot.channel.permission_overwrites = {CALLER: NO_VIEW}
    options = [HUB, TO_NEW_CHANNEL] if subcommand == "channel" else [HUB]
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "releases")

    answer = await bot.command(subcommand, *options)

    assert answer.texts == UNKNOWN
    assert (fake.updated, fake.deleted, fake.rotated) == ([], [], [])
    bot.rest.delete_webhook.assert_not_awaited()


@pytest.mark.parametrize("subcommand", ["remove", "secret"])
async def test_remove_and_secret_need_the_invokers_manage_webhooks(
    bot: GitHubBot, github: GitHub, subcommand: str
) -> None:
    fake, _ = github
    connection(fake)
    bot.channel.permission_overwrites = {CALLER: NO_WEBHOOKS}

    answer = await bot.command(subcommand, HUB)

    assert answer.texts == refused_in(CHANNEL)
    assert (fake.deleted, fake.rotated) == ([], [])


@pytest.mark.parametrize("subcommand", ["remove", "secret"])
async def test_an_administrator_may_change_a_connection_anywhere(
    bot: GitHubBot, github: GitHub, subcommand: str
) -> None:
    fake, _ = github
    connection(fake)
    bot.channel.permission_overwrites = {
        CALLER: overwrite(hikari.Permissions.NONE, hikari.Permissions.all_permissions())
    }
    bot.caller.permissions = hikari.Permissions.ADMINISTRATOR

    answer = await bot.command(subcommand, HUB)

    assert answer.texts[0].startswith(f"### {SUCCESS_ICON} Connection removed" if subcommand == "remove" else "# ")
    assert len(fake.deleted) + len(fake.rotated) == 1


async def test_list_shows_only_connections_the_invoker_can_view(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection(fake, "hub")
    connection(fake, "kit", NEW_CHANNEL)
    connection(fake, "gone", DELETED_CHANNEL)
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "staff")
    bot.channels[NEW_CHANNEL].permission_overwrites = {CALLER: NO_VIEW}

    answer = await bot.command("list")

    titles = [text.partition("\n")[0] for text in answer.texts[1:-1]]
    assert titles == ["### libre-bots/hub", "### libre-bots/gone"]
    assert not [text for text in answer.texts if "libre-bots/kit" in text]


async def test_list_counts_only_connections_the_invoker_can_view(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    for number in range(10):
        connection(fake, f"c{number}")
    for number in range(3):
        connection(fake, f"hidden{number}", NEW_CHANNEL)
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "staff")
    bot.channels[NEW_CHANNEL].permission_overwrites = {CALLER: NO_VIEW}

    answer = await bot.command("list")

    assert not [text for text in answer.texts if "more" in text or "hidden" in text]


async def test_the_hint_counts_only_connections_the_invoker_can_view(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection(fake, "kit", NEW_CHANNEL, paused=True)
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "staff")
    bot.channels[NEW_CHANNEL].permission_overwrites = {CALLER: NO_VIEW}

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.hint is None


async def test_add_needs_the_invoker_to_view_the_channel(bot: GitHubBot, github: GitHub) -> None:
    bot.channel.permission_overwrites = {CALLER: NO_VIEW}

    answer = await bot.command("add", TO_CHANNEL)

    assert answer.texts == refused_in(CHANNEL, "the permission View Channel")
    bot.rest.create_webhook.assert_not_awaited()


async def test_the_invokers_refusal_names_every_missing_permission(bot: GitHubBot) -> None:
    bot.channel.permission_overwrites = {
        CALLER: overwrite(hikari.Permissions.NONE, hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.MANAGE_WEBHOOKS)
    }

    answer = await bot.command("add", TO_CHANNEL)
    german = await bot.command("add", TO_CHANNEL, locale=hikari.Locale.DE)

    assert answer.texts == refused_in(CHANNEL, "the permissions View Channel, Manage Webhooks")
    assert german.texts[1] == "In <#200> brauchst du dafür die Rechte Kanäle ansehen, Webhooks verwalten."


async def test_channel_needs_the_invoker_to_view_the_new_channel(bot: GitHubBot, github: GitHub) -> None:
    connection(github[0])
    releases = text_channel(NEW_CHANNEL, "releases")
    releases.permission_overwrites = {CALLER: NO_VIEW}
    bot.channels[NEW_CHANNEL] = releases

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    assert answer.texts == refused_in(NEW_CHANNEL, "the permission View Channel")
    assert github[0].updated == []


async def test_before_the_guild_arrives_nothing_shows_and_the_list_says_why(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection(fake, "hub", paused=True)
    connection(fake, "gone", DELETED_CHANNEL, paused=True)
    before_the_guild_arrives(bot)

    listed = await bot.command("list")
    offered = await bot.offered("remove", "")
    hinted = await bot.command("remove", chosen_connection("nothing"))

    assert listed.texts == STARTING
    assert offered == []
    assert hinted.hint is None
    assert hinted.texts == STARTING


@pytest.mark.parametrize(
    ("fetched", "removed"),
    [("channel", True), ("missing", True), ("hidden", False)],
    ids=["exists", "deleted", "hidden-from-the-bot"],
)
async def test_before_the_guild_arrives_discord_says_where_a_connection_posts(
    bot: GitHubBot, github: GitHub, fetched: str, removed: bool
) -> None:
    fake, _ = github
    connection(fake)
    bot.channel.permission_overwrites = {CALLER: NO_VIEW} if fetched == "hidden" else {}
    before_the_guild_arrives(bot)
    if fetched == "channel":
        bot.rest.fetch_channel.return_value = bot.channel
    elif fetched == "missing":
        bot.rest.fetch_channel.side_effect = hikari.NotFoundError(
            url="https://discord.com/api/v10/channels/200", headers={}, raw_body=b""
        )
    else:
        bot.rest.fetch_channel.side_effect = hikari.ForbiddenError(
            url="https://discord.com/api/v10/channels/200", headers={}, raw_body=b""
        )

    answer = await bot.command("remove", HUB)

    bot.rest.fetch_channel.assert_awaited_with(CHANNEL)
    assert ("hub" not in fake.connections) is removed
    assert answer.texts[0] == (f"### {SUCCESS_ICON} Connection removed" if removed else UNKNOWN[0])


async def test_before_the_guild_arrives_a_hidden_channel_stays_hidden(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection(fake)
    bot.channel.permission_overwrites = {CALLER: NO_VIEW}
    before_the_guild_arrives(bot)
    bot.rest.fetch_channel.return_value = bot.channel

    answer = await bot.command("secret", HUB)

    assert answer.texts == UNKNOWN
    assert fake.rotated == []


async def test_the_starting_note_speaks_german(bot: GitHubBot) -> None:
    before_the_guild_arrives(bot)

    listed = await bot.command("list", locale=hikari.Locale.DE)

    assert listed.texts == [
        f"### {ERROR_ICON} Einen Moment",
        "Ich starte gerade noch und kenne die Kanäle dieses Servers noch nicht.",
        "-# Versuche es in ein paar Sekunden noch einmal.",
    ]


@pytest.mark.parametrize("viewable", [False, True], ids=["hidden", "viewable"])
async def test_secret_shows_a_new_secret_only_for_the_channel_the_hub_names(
    bot: GitHubBot, github: GitHub, viewable: bool
) -> None:
    fake, _ = github
    connection(fake)
    staff = text_channel(NEW_CHANNEL, "staff")
    staff.permission_overwrites = {} if viewable else {CALLER: NO_VIEW}
    bot.channels[NEW_CHANNEL] = staff
    fake.moved_after_listing["hub"] = Webhook(channel_id=NEW_CHANNEL, webhook_id=611, token="moved")

    answer = await bot.command("secret", HUB)

    assert fake.rotated != []
    if viewable:
        assert answer.texts[0].endswith("in <#201>.")
        assert answer.texts[2].startswith("### Secret\n```\nsecret-1\n```")
    else:
        assert answer.texts == UNKNOWN
        assert not [text for text in answer.texts if "secret-1" in text]


@pytest.mark.parametrize("locale", [hikari.Locale.EN_US, hikari.Locale.DE])
async def test_secret_is_not_shown_when_the_access_check_after_the_rotation_fails(
    bot: GitHubBot, github: GitHub, caplog: pytest.LogCaptureFixture, locale: hikari.Locale
) -> None:
    fake, _ = github
    connection(fake)
    before_the_guild_arrives(bot)
    bot.rest.fetch_channel.side_effect = [
        bot.channel,
        hikari.InternalServerError(
            url="https://discord.com/api/v10/channels/200",
            status=HTTPStatus.INTERNAL_SERVER_ERROR,
            headers={},
            raw_body=b"",
        ),
    ]

    with caplog.at_level(logging.ERROR):
        answer = await bot.command("secret", HUB, locale=locale)

    assert fake.rotated != []
    assert not [text for text in answer.texts if "secret-1" in text]
    assert "secret-1" not in caplog.text
    if locale == hikari.Locale.EN_US:
        assert answer.texts == [
            f"### {ERROR_ICON} Secret replaced, not shown",
            "I replaced the secret but could not check that you may see it, so I am not showing it.",
            "-# Someone who may manage webhooks in the connection's channel has to run </github secret:900> again; "
            "until then I refuse GitHub's deliveries.",
        ]
    else:
        assert answer.texts == [
            f"### {ERROR_ICON} Secret ersetzt, nicht gezeigt",
            "Ich habe das Secret ersetzt, konnte aber nicht prüfen, ob du es sehen darfst, und zeige es deshalb nicht.",
            "-# Wer im Kanal der Verbindung Webhooks verwalten darf, muss </github secret:900> noch einmal ausführen; "
            "bis dahin lehne ich die Lieferungen von GitHub ab.",
        ]


async def test_a_failed_check_after_a_move_to_a_hidden_channel_names_neither_channel_nor_secret(
    bot: GitHubBot, github: GitHub, caplog: pytest.LogCaptureFixture
) -> None:
    fake, _ = github
    connection(fake)
    staff = text_channel(NEW_CHANNEL, "staff")
    staff.permission_overwrites = {CALLER: NO_VIEW}
    bot.channels[NEW_CHANNEL] = staff
    fake.moved_after_listing["hub"] = Webhook(channel_id=NEW_CHANNEL, webhook_id=611, token="moved")
    before_the_guild_arrives(bot)
    bot.rest.fetch_channel.side_effect = [
        bot.channel,
        hikari.InternalServerError(
            url="https://discord.com/api/v10/channels/201",
            status=HTTPStatus.INTERNAL_SERVER_ERROR,
            headers={},
            raw_body=b"",
        ),
    ]

    with caplog.at_level(logging.DEBUG, logger="tools"):
        answer = await bot.command("secret", HUB)

    assert answer.texts[0] == f"### {ERROR_ICON} Secret replaced, not shown"
    assert fake.rotated != []
    for shown in (*answer.texts, caplog.text):
        assert "201" not in shown
        assert "staff" not in shown
        assert "secret-1" not in shown
