from __future__ import annotations

import logging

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
    chosen_connection,
    option,
    overwrite,
    text_channel,
    webhook_limit_reached,
    webhook_limit_reply,
)
from google.protobuf.field_mask_pb2 import FieldMask
from hub_fakes import CREATED_AT, FakeGitHubService
from librebots.tools.v1.github_pb2 import (
    CONNECTION_STATUS_ACTIVE,
    CONNECTION_STATUS_PAUSED,
    PROBLEM_KIND_UNSPECIFIED,
    PROBLEM_KIND_WEBHOOK_GONE,
    TARGET_KIND_REPOSITORY,
    Connection,
    UpdateConnectionRequest,
    Webhook,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools.app import ASSETS

NEW_CHANNEL = hikari.Snowflake(201)
OLD_WEBHOOK = hikari.Snowflake(590)
URL = "http://localhost:8080/github/hub"
TO_NEW_CHANNEL = option("channel", NEW_CHANNEL, hikari.OptionType.CHANNEL)
TO_SAME_CHANNEL = option("channel", CHANNEL, hikari.OptionType.CHANNEL)
HUB = chosen_connection("hub")
NOTHING_CHANGES = "-# Nothing changes in GitHub: the payload URL and the secret stay the same."
SECRET_MOVES = (
    f"-# {WARNING_ICON} Whoever knows the connection's secret can now post in <#201> through it; </github secret:900> "
    "replaces the secret."
)
UNKNOWN = [
    f"### {ERROR_ICON} Unknown connection",
    "This server has no such connection.",
    "-# Choose one from the list the option offers, or look at </github list:900>.",
]

type GitHub = tuple[FakeGitHubService, GitHubServiceStub]


def connection_in_the_first_channel(fake: FakeGitHubService, *, paused: bool = False) -> Connection:
    return fake.add(
        Connection(
            id="hub",
            guild_id=GUILD,
            channel_id=CHANNEL,
            webhook_id=OLD_WEBHOOK,
            url=URL,
            target_kind=TARGET_KIND_REPOSITORY,
            target="libre-bots/hub",
            status=CONNECTION_STATUS_PAUSED if paused else CONNECTION_STATUS_ACTIVE,
            pause_reason=PROBLEM_KIND_WEBHOOK_GONE if paused else PROBLEM_KIND_UNSPECIFIED,
            created_at=CREATED_AT,
        )
    )


def gone(webhook_id: int) -> hikari.NotFoundError:
    return hikari.NotFoundError(url=f"https://discord.com/api/v10/webhooks/{webhook_id}", headers={}, raw_body=b"")


async def test_channel_moves_the_connection_and_deletes_the_old_webhook_after_the_hub(
    bot: GitHubBot, github: GitHub
) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake)
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "releases")
    updates_before_deleting: list[int] = []

    async def delete_webhook(webhook: hikari.SnowflakeishOr[hikari.PartialWebhook]) -> None:
        updates_before_deleting.append(len(fake.updated))

    bot.rest.delete_webhook.side_effect = delete_webhook

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    bot.rest.create_webhook.assert_awaited_once_with(NEW_CHANNEL, "LibreTools", avatar=ASSETS / "avatar.png")
    assert fake.updated == [
        UpdateConnectionRequest(
            guild_id=GUILD,
            connection_id="hub",
            webhook=Webhook(channel_id=NEW_CHANNEL, webhook_id=WEBHOOK, token=WEBHOOK_TOKEN),
            update_mask=FieldMask(paths=["webhook"]),
        )
    ]
    bot.rest.delete_webhook.assert_awaited_once_with(OLD_WEBHOOK)
    assert updates_before_deleting == [1]
    moved = fake.connections["hub"]
    assert (moved.channel_id, moved.webhook_id, moved.url) == (NEW_CHANNEL, WEBHOOK, URL)
    assert answer.accent == TOOLS.accent_color
    assert answer.texts == [
        f"### {SUCCESS_ICON} Channel set",
        "I now post GitHub's events for the repository **libre-bots/hub** in <#201>.",
        NOTHING_CHANGES,
        SECRET_MOVES,
    ]


async def test_channel_speaks_the_callers_language(bot: GitHubBot, github: GitHub) -> None:
    connection_in_the_first_channel(github[0])
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "releases")

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL, locale=hikari.Locale.DE)

    assert answer.texts == [
        f"### {SUCCESS_ICON} Kanal festgelegt",
        "Ich poste die Events von GitHub für das Repository **libre-bots/hub** jetzt in <#201>.",
        "-# In GitHub ändert sich nichts: Die Payload URL und das Secret bleiben gleich.",
        f"-# {WARNING_ICON} Wer das Secret der Verbindung kennt, kann darüber jetzt in <#201> posten; "
        "</github secret:900> ersetzt das Secret.",
    ]


async def test_the_same_channel_repairs_a_connection_whose_webhook_was_deleted(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake, paused=True)
    bot.rest.delete_webhook.side_effect = gone(OLD_WEBHOOK)

    answer = await bot.command("channel", HUB, TO_SAME_CHANNEL)

    bot.rest.create_webhook.assert_awaited_once_with(CHANNEL, "LibreTools", avatar=ASSETS / "avatar.png")
    repaired = fake.connections["hub"]
    assert (repaired.channel_id, repaired.webhook_id, repaired.status, repaired.pause_reason) == (
        CHANNEL,
        WEBHOOK,
        CONNECTION_STATUS_ACTIVE,
        PROBLEM_KIND_UNSPECIFIED,
    )
    assert answer.texts == [
        f"### {SUCCESS_ICON} Channel set",
        "I now post GitHub's events for the repository **libre-bots/hub** in <#200>.",
        NOTHING_CHANGES,
    ]


async def test_an_old_webhook_that_is_already_gone_needs_nothing_more(bot: GitHubBot, github: GitHub) -> None:
    connection_in_the_first_channel(github[0])
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "releases")
    bot.rest.delete_webhook.side_effect = gone(OLD_WEBHOOK)

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    bot.rest.delete_webhook.assert_awaited_once_with(OLD_WEBHOOK)
    assert answer.texts[2:] == [NOTHING_CHANGES, SECRET_MOVES]


async def test_an_old_webhook_it_cannot_delete_is_mentioned(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake)
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "releases")
    bot.rest.delete_webhook.side_effect = hikari.ForbiddenError(
        url="https://discord.com/api/v10/webhooks/590", headers={}, raw_body=b""
    )

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    assert fake.connections["hub"].channel_id == NEW_CHANNEL
    assert answer.texts[2:] == [
        NOTHING_CHANGES,
        SECRET_MOVES,
        f"-# {WARNING_ICON} I could not delete my old webhook in <#200>; you can delete it in that channel's settings "
        "under Integrations.",
    ]


async def test_channel_says_which_permissions_are_missing_in_the_new_channel(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake)
    releases = text_channel(NEW_CHANNEL, "releases")
    releases.permission_overwrites = {ME: overwrite(hikari.Permissions.NONE, hikari.Permissions.MANAGE_WEBHOOKS)}
    bot.channels[NEW_CHANNEL] = releases

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    assert answer.accent == RED
    assert answer.texts == [
        f"### {ERROR_ICON} Missing permissions",
        "In <#201> I still need these permissions: Manage Webhooks.",
        "-# Give them to me in the channel's settings, or choose another channel.",
    ]
    bot.rest.create_webhook.assert_not_awaited()
    bot.rest.delete_webhook.assert_not_awaited()
    assert fake.updated == []


async def test_channel_deletes_the_new_webhook_when_the_hub_refuses(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake)
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "releases")
    fake.refusal = "REASON_INVALID_WEBHOOK"

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    bot.rest.delete_webhook.assert_awaited_once_with(WEBHOOK)
    assert answer.accent == RED
    assert answer.texts[0] == "### Something went wrong"
    kept = fake.connections["hub"]
    assert (kept.channel_id, kept.webhook_id) == (CHANNEL, OLD_WEBHOOK)


async def test_channel_refuses_an_unknown_connection(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    fake.add(Connection(id="elsewhere", guild_id=101, channel_id=900, webhook_id=603, status=CONNECTION_STATUS_ACTIVE))

    answer = await bot.command("channel", chosen_connection("elsewhere"), TO_SAME_CHANNEL)

    assert answer.accent == RED
    assert answer.texts == UNKNOWN
    bot.rest.create_webhook.assert_not_awaited()
    assert fake.updated == []


async def test_a_connection_removed_meanwhile_gets_no_new_webhook(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake)

    async def create_webhook_while_it_is_removed(
        channel: hikari.SnowflakeishOr[hikari.WebhookChannelT], name: str, **_: object
    ) -> hikari.IncomingWebhook:
        del fake.connections["hub"]
        return bot.webhook

    bot.rest.create_webhook.side_effect = create_webhook_while_it_is_removed

    answer = await bot.command("channel", HUB, TO_SAME_CHANNEL)

    bot.rest.delete_webhook.assert_awaited_once_with(WEBHOOK)
    assert answer.texts == UNKNOWN


async def test_channel_says_when_the_new_channel_has_no_room_for_another_webhook(
    bot: GitHubBot, github: GitHub
) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake)
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "releases")
    bot.rest.create_webhook.side_effect = webhook_limit_reached(NEW_CHANNEL)

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    assert answer.accent == RED
    assert answer.texts == webhook_limit_reply(NEW_CHANNEL)
    assert fake.updated == []
    bot.rest.delete_webhook.assert_not_awaited()
    assert fake.connections["hub"].webhook_id == OLD_WEBHOOK


async def test_channel_deletes_the_new_webhook_when_the_hub_did_not_take_it(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake)
    fake.unavailable = True

    answer = await bot.command("channel", HUB, TO_SAME_CHANNEL)

    bot.rest.delete_webhook.assert_awaited_once_with(WEBHOOK)
    assert answer.texts[0] == "### Not reachable right now"
    assert fake.connections["hub"].webhook_id == OLD_WEBHOOK


async def test_channel_finishes_a_move_the_hub_made_without_answering(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake)
    bot.channels[NEW_CHANNEL] = text_channel(NEW_CHANNEL, "releases")
    fake.answer_lost = True

    answer = await bot.command("channel", HUB, TO_NEW_CHANNEL)

    bot.rest.delete_webhook.assert_awaited_once_with(OLD_WEBHOOK)
    assert fake.connections["hub"].webhook_id == WEBHOOK
    assert answer.texts == [
        f"### {SUCCESS_ICON} Channel set",
        "I now post GitHub's events for the repository **libre-bots/hub** in <#201>.",
        NOTHING_CHANGES,
        SECRET_MOVES,
    ]


async def test_channel_keeps_the_new_webhook_when_the_hub_cannot_say_whether_it_took_it(
    bot: GitHubBot, github: GitHub, caplog: pytest.LogCaptureFixture
) -> None:
    fake, _ = github
    connection_in_the_first_channel(fake)
    fake.unavailable = True

    async def create_webhook_while_the_hub_goes_away(
        channel: hikari.SnowflakeishOr[hikari.WebhookChannelT], name: str, **_: object
    ) -> hikari.IncomingWebhook:
        fake.unlistable = True
        return bot.webhook

    bot.rest.create_webhook.side_effect = create_webhook_while_the_hub_goes_away

    with caplog.at_level(logging.WARNING):
        answer = await bot.command("channel", HUB, TO_SAME_CHANNEL)

    bot.rest.delete_webhook.assert_not_awaited()
    assert answer.texts[0] == "### Not reachable right now"
    assert "Keeping webhook 600 in channel 200 of guild 100" in caplog.text
