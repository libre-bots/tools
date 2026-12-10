from __future__ import annotations

import logging
from http import HTTPStatus

import grpc
import hikari
import pytest
from github_bot import (
    CHANNEL,
    ERROR_ICON,
    GUILD,
    ME,
    RED,
    SUCCESS_ICON,
    TOOLS,
    WARNING_ICON,
    WEBHOOK,
    WEBHOOK_TOKEN,
    GitHubBot,
    option,
    overwrite,
    role,
    webhook_limit_reached,
    webhook_limit_reply,
)
from hub_fakes import FakeGitHubService
from librebots.kit import HubRequestError
from librebots.tools.v1.github_pb2 import CreateConnectionRequest, RotateSecretRequest, Webhook
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools.app import ASSETS

CHOSEN_CHANNEL = option("channel", CHANNEL, hikari.OptionType.CHANNEL)
STAFF = hikari.Snowflake(500)
ADDED = [
    f"# {SUCCESS_ICON} GitHub connected to <#200>\n"
    "-# Enter the address and the secret in GitHub, and its events show up in the channel.",
    "### Payload URL\n```\nhttp://localhost:8080/github/connection-1\n```",
    f"### Secret\n```\nsecret-1\n```\n"
    f"{WARNING_ICON} **I show this secret only now. Copy it before you close this message.**",
    "### In GitHub\n"
    "1. In the repository or organisation, open **Settings → Webhooks → Add webhook**.\n"
    "2. Paste the payload URL and the secret, and set the content type to `application/json`.\n"
    "3. Choose the events: pushes, pull requests, issues, releases and workflow runs, or just everything. "
    "Then add the webhook.",
    "-# GitHub pings the address first; </github list:900> then shows the repository or organisation.",
]
PERMISSIONS_TITLE = f"### {ERROR_ICON} Missing permissions"
PERMISSIONS_HINT = "-# Give them to me in the channel's settings, or choose another channel."

type GitHub = tuple[FakeGitHubService, GitHubServiceStub]


async def test_add_creates_the_webhook_and_shows_the_address_and_the_secret(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.rest.create_webhook.assert_awaited_once_with(CHANNEL, "LibreTools", avatar=ASSETS / "avatar.png")
    assert fake.created == [
        CreateConnectionRequest(
            guild_id=GUILD, webhook=Webhook(channel_id=CHANNEL, webhook_id=WEBHOOK, token=WEBHOOK_TOKEN)
        )
    ]
    assert answer.accent == TOOLS.accent_color
    assert answer.texts == ADDED
    bot.rest.delete_webhook.assert_not_awaited()


async def test_add_speaks_the_callers_language(bot: GitHubBot) -> None:
    answer = await bot.command("add", CHOSEN_CHANNEL, locale=hikari.Locale.DE)

    assert answer.texts == [
        f"# {SUCCESS_ICON} GitHub mit <#200> verbunden\n"
        "-# Trage die Adresse und das Secret in GitHub ein, dann erscheinen die Events im Kanal.",
        "### Payload URL\n```\nhttp://localhost:8080/github/connection-1\n```",
        f"### Secret\n```\nsecret-1\n```\n"
        f"{WARNING_ICON} **Dieses Secret zeige ich nur jetzt. Kopiere es, bevor du diese Nachricht schließt.**",
        "### In GitHub\n"
        "1. Öffne im Repository oder in der Organisation **Settings → Webhooks → Add webhook**.\n"
        "2. Füge die Payload URL und das Secret ein und stelle den Content type auf `application/json`.\n"
        "3. Wähle die Events: Pushes, Pull Requests, Issues, Releases und Workflow Runs, oder einfach alle. "
        "Dann füge den Webhook hinzu.",
        "-# GitHub pingt die Adresse zuerst an; danach zeigt </github list:900> das Repository oder die Organisation.",
    ]


async def test_add_logs_neither_the_secret_nor_the_webhook_token(
    bot: GitHubBot, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        await bot.command("add", CHOSEN_CHANNEL)

    assert "Connected GitHub to channel 200 of guild 100" in caplog.text
    assert "secret-1" not in caplog.text
    assert WEBHOOK_TOKEN not in caplog.text


@pytest.mark.parametrize(
    ("granted", "overwrites", "missing"),
    [
        (hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.SEND_MESSAGES, {}, "Manage Webhooks"),
        (hikari.Permissions.NONE, {}, "Manage Webhooks, View Channel, Send Messages"),
        (
            hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.SEND_MESSAGES | hikari.Permissions.MANAGE_WEBHOOKS,
            {GUILD: overwrite(hikari.Permissions.NONE, hikari.Permissions.SEND_MESSAGES)},
            "Send Messages",
        ),
    ],
    ids=["manage-webhooks", "all", "channel-overwrite"],
)
async def test_add_says_which_permissions_are_missing(
    bot: GitHubBot,
    github: GitHub,
    granted: hikari.Permissions,
    overwrites: dict[hikari.Snowflake, hikari.PermissionOverwrite],
    missing: str,
) -> None:
    fake, _ = github
    bot.roles[GUILD] = role(GUILD, granted)
    bot.channel.permission_overwrites = overwrites

    answer = await bot.command("add", CHOSEN_CHANNEL)

    assert answer.accent == RED
    assert answer.texts == [
        PERMISSIONS_TITLE,
        f"In <#200> I still need these permissions: {missing}.",
        PERMISSIONS_HINT,
    ]
    bot.rest.create_webhook.assert_not_awaited()
    assert fake.created == []


async def test_add_needs_no_more_with_administrator(bot: GitHubBot) -> None:
    moderators = hikari.Snowflake(500)
    bot.roles[GUILD] = role(GUILD, hikari.Permissions.NONE)
    bot.roles[moderators] = role(moderators, hikari.Permissions.ADMINISTRATOR)
    bot.member.role_ids = [GUILD, moderators]

    answer = await bot.command("add", CHOSEN_CHANNEL)

    assert answer.texts == ADDED


async def test_add_fetches_its_member_when_the_cache_lacks_it(bot: GitHubBot) -> None:
    bot.cache.get_member.return_value = None
    bot.rest.fetch_member.return_value = bot.member

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.rest.fetch_member.assert_awaited_once_with(GUILD, bot.me)
    assert answer.texts == ADDED


@pytest.mark.parametrize(
    "error",
    [
        hikari.NotFoundError(url="https://discord.com/api/v10/channels/200", headers={}, raw_body=b""),
        hikari.ForbiddenError(url="https://discord.com/api/v10/channels/200", headers={}, raw_body=b""),
    ],
    ids=["deleted", "hidden"],
)
async def test_add_refuses_a_channel_the_bot_cannot_see(bot: GitHubBot, error: hikari.HTTPError) -> None:
    bot.cache.get_guild_channel.side_effect = None
    bot.cache.get_guild_channel.return_value = None
    bot.rest.fetch_channel.side_effect = error

    answer = await bot.command("add", CHOSEN_CHANNEL)

    assert answer.texts[1] == "In <#200> I still need these permissions: Manage Webhooks, View Channel, Send Messages."
    bot.rest.create_webhook.assert_not_awaited()


async def test_a_role_allowed_in_the_channel_outweighs_a_denial_for_everyone(bot: GitHubBot) -> None:
    bot.member.role_ids = [GUILD, STAFF]
    bot.roles[STAFF] = role(STAFF, hikari.Permissions.NONE)
    bot.channel.permission_overwrites = {
        GUILD: overwrite(hikari.Permissions.NONE, hikari.Permissions.SEND_MESSAGES),
        STAFF: overwrite(hikari.Permissions.SEND_MESSAGES, hikari.Permissions.NONE),
    }

    answer = await bot.command("add", CHOSEN_CHANNEL)

    assert answer.texts == ADDED


async def test_a_role_denied_in_the_channel_is_missing_permissions(bot: GitHubBot) -> None:
    bot.member.role_ids = [GUILD, STAFF]
    bot.roles[STAFF] = role(STAFF, hikari.Permissions.NONE)
    bot.channel.permission_overwrites = {STAFF: overwrite(hikari.Permissions.NONE, hikari.Permissions.MANAGE_WEBHOOKS)}

    answer = await bot.command("add", CHOSEN_CHANNEL)

    assert answer.texts[1] == "In <#200> I still need these permissions: Manage Webhooks."


async def test_a_role_denied_in_the_channel_outweighs_an_allow_for_everyone(bot: GitHubBot) -> None:
    bot.roles[GUILD] = role(GUILD, hikari.Permissions.NONE)
    bot.member.role_ids = [GUILD, STAFF]
    bot.roles[STAFF] = role(STAFF, hikari.Permissions.NONE)
    bot.channel.permission_overwrites = {
        GUILD: overwrite(
            hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.SEND_MESSAGES | hikari.Permissions.MANAGE_WEBHOOKS,
            hikari.Permissions.NONE,
        ),
        STAFF: overwrite(hikari.Permissions.NONE, hikari.Permissions.SEND_MESSAGES),
    }

    answer = await bot.command("add", CHOSEN_CHANNEL)

    assert answer.texts[1] == "In <#200> I still need these permissions: Send Messages."


@pytest.mark.parametrize(
    ("allow", "deny", "missing"),
    [
        (hikari.Permissions.SEND_MESSAGES, hikari.Permissions.NONE, None),
        (hikari.Permissions.NONE, hikari.Permissions.VIEW_CHANNEL, "View Channel, Send Messages"),
    ],
    ids=["allowed", "denied"],
)
async def test_the_bots_own_overwrite_comes_last(
    bot: GitHubBot, allow: hikari.Permissions, deny: hikari.Permissions, missing: str | None
) -> None:
    bot.channel.permission_overwrites = {
        GUILD: overwrite(hikari.Permissions.NONE, hikari.Permissions.SEND_MESSAGES),
        ME: overwrite(allow, deny),
    }

    answer = await bot.command("add", CHOSEN_CHANNEL)

    if missing is None:
        assert answer.texts == ADDED
    else:
        assert answer.texts[1] == f"In <#200> I still need these permissions: {missing}."


async def test_add_reads_a_guild_the_cache_lacks_from_discord(bot: GitHubBot) -> None:
    bot.cache.get_roles_view_for_guild.return_value = {}
    bot.cache.get_guild_channel.side_effect = None
    bot.cache.get_guild_channel.return_value = None
    bot.cache.get_member.return_value = None
    bot.rest.fetch_roles.return_value = [
        role(GUILD, hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.SEND_MESSAGES)
    ]
    bot.rest.fetch_channel.return_value = bot.channel
    bot.rest.fetch_member.return_value = bot.member

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.rest.fetch_roles.assert_awaited_once_with(GUILD)
    bot.rest.fetch_channel.assert_awaited_once_with(CHANNEL)
    assert answer.texts[1] == "In <#200> I still need these permissions: Manage Webhooks."


async def test_add_in_german_names_the_permissions_in_german(bot: GitHubBot) -> None:
    bot.roles[GUILD] = role(GUILD, hikari.Permissions.NONE)

    answer = await bot.command("add", CHOSEN_CHANNEL, locale=hikari.Locale.DE)

    assert answer.texts == [
        f"### {ERROR_ICON} Fehlende Rechte",
        "In <#200> fehlen mir noch diese Rechte: Webhooks verwalten, Kanäle ansehen, Nachrichten senden.",
        "-# Gib sie mir in den Einstellungen des Kanals oder wähle einen anderen Kanal.",
    ]


async def test_add_deletes_the_webhook_again_when_the_hub_refuses(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    fake.refusal = "REASON_INVALID_WEBHOOK"

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.rest.delete_webhook.assert_awaited_once_with(WEBHOOK)
    assert answer.accent == RED
    assert answer.texts[0] == "### Something went wrong"
    assert fake.connections == {}


async def test_add_still_refuses_when_the_webhook_cannot_be_deleted_again(
    bot: GitHubBot, github: GitHub, caplog: pytest.LogCaptureFixture
) -> None:
    fake, _ = github
    fake.refusal = "REASON_INVALID_WEBHOOK"
    bot.rest.delete_webhook.side_effect = hikari.InternalServerError(
        url="https://discord.com/api/v10/webhooks/600",
        status=HTTPStatus.INTERNAL_SERVER_ERROR,
        headers={},
        raw_body=b"",
    )

    with caplog.at_level(logging.WARNING):
        answer = await bot.command("add", CHOSEN_CHANNEL)

    assert "Could not delete webhook 600 in channel 200 again" in caplog.text
    assert answer.texts[0] == "### Something went wrong"


async def test_add_reports_a_guild_the_hub_does_not_know_and_tries_again(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    fake.unregistered.add(GUILD)

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.reporter.joined.assert_awaited_once_with(GUILD, preferred_locale="de", member_count=12)
    assert len(fake.created) == 2
    assert answer.texts[1] == "### Payload URL\n```\nhttp://localhost:8080/github/connection-2\n```"
    bot.rest.delete_webhook.assert_not_awaited()


async def test_add_needs_its_own_user(bot: GitHubBot) -> None:
    bot.me = None

    answer = await bot.command("add", CHOSEN_CHANNEL)

    assert answer.texts[0] == "### Something went wrong"
    bot.rest.create_webhook.assert_not_awaited()


async def test_add_says_when_the_channel_has_no_room_for_another_webhook(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    bot.rest.create_webhook.side_effect = webhook_limit_reached(CHANNEL)

    answer = await bot.command("add", CHOSEN_CHANNEL)

    assert answer.accent == RED
    assert answer.texts == webhook_limit_reply(CHANNEL)
    assert fake.created == []
    bot.rest.delete_webhook.assert_not_awaited()


async def test_add_says_so_about_the_webhook_limit_in_german(bot: GitHubBot) -> None:
    bot.rest.create_webhook.side_effect = webhook_limit_reached(CHANNEL)

    answer = await bot.command("add", CHOSEN_CHANNEL, locale=hikari.Locale.DE)

    assert answer.texts == [
        f"### {ERROR_ICON} Zu viele Webhooks",
        "<#200> hat schon so viele Webhooks, wie Discord erlaubt.",
        "-# Lösche einen Webhook, den du nicht mehr brauchst, in den Einstellungen des Kanals unter Integrationen, "
        "oder wähle einen anderen Kanal.",
    ]


async def test_add_fails_on_other_refusals_of_the_webhook(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    bot.rest.create_webhook.side_effect = hikari.BadRequestError(
        url="https://discord.com/api/v10/channels/200/webhooks",
        headers={},
        raw_body=b"",
        message="Invalid Form Body",
        code=50035,
    )

    answer = await bot.command("add", CHOSEN_CHANNEL)

    assert answer.texts[0] == "### Something went wrong"
    assert fake.created == []


async def test_add_deletes_the_webhook_when_the_hub_did_not_take_it(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    fake.unavailable = True

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.rest.delete_webhook.assert_awaited_once_with(WEBHOOK)
    assert answer.texts[0] == "### Not reachable right now"
    assert fake.connections == {}


async def test_add_finishes_a_connection_the_hub_created_without_answering(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    fake.answer_lost = True

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.rest.delete_webhook.assert_not_awaited()
    assert [(connection.id, connection.webhook_id) for connection in fake.connections.values()] == [
        ("connection-1", WEBHOOK)
    ]
    assert fake.rotated == [RotateSecretRequest(guild_id=GUILD, connection_id="connection-1")]
    assert answer.texts[0].startswith(f"# {SUCCESS_ICON} GitHub connected to <#200>")
    assert answer.texts[1] == "### Payload URL\n```\nhttp://localhost:8080/github/connection-1\n```"
    assert answer.texts[2].startswith("### Secret\n```\nsecret-2\n```")


async def test_add_creates_no_webhook_while_the_hub_cannot_list(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    fake.unavailable = True
    fake.unlistable = True

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.rest.create_webhook.assert_not_awaited()
    assert answer.texts[0] == "### Not reachable right now"
    assert fake.created == []


async def test_add_keeps_the_webhook_when_the_hub_goes_away_while_creating(
    bot: GitHubBot, github: GitHub, caplog: pytest.LogCaptureFixture
) -> None:
    fake, _ = github
    fake.unavailable = True

    async def create_webhook_while_the_hub_goes_away(
        channel: hikari.SnowflakeishOr[hikari.WebhookChannelT], name: str, **_: object
    ) -> hikari.IncomingWebhook:
        fake.unlistable = True
        return bot.webhook

    bot.rest.create_webhook.side_effect = create_webhook_while_the_hub_goes_away

    with caplog.at_level(logging.WARNING):
        answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.rest.delete_webhook.assert_not_awaited()
    assert answer.texts[0] == "### Not reachable right now"
    assert "Keeping webhook 600 in channel 200 of guild 100" in caplog.text


async def test_add_deletes_the_webhook_when_it_cannot_report_an_unknown_guild(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    fake.unregistered.add(GUILD)
    bot.cache.get_guild.return_value = None

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.reporter.joined.assert_not_awaited()
    bot.rest.delete_webhook.assert_awaited_once_with(WEBHOOK)
    assert answer.texts[0] == "### Something went wrong"


async def test_add_deletes_the_webhook_when_reporting_the_guild_fails(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    fake.unregistered.add(GUILD)
    bot.reporter.joined.side_effect = HubRequestError("GuildJoined failed", code=grpc.StatusCode.INTERNAL, reason=None)

    answer = await bot.command("add", CHOSEN_CHANNEL)

    bot.rest.delete_webhook.assert_awaited_once_with(WEBHOOK)
    assert answer.texts[0] == "### Something went wrong"
    assert len(fake.created) == 1
