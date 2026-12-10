from __future__ import annotations

import logging
from http import HTTPStatus
from typing import cast

import hikari
import pytest
from github_bot import (
    CHANNEL,
    ERROR_ICON,
    GUILD,
    RED,
    SUCCESS_ICON,
    TOOLS,
    WARNING_ICON,
    WEBHOOK,
    GitHubBot,
    chosen_connection,
    option,
    overwrite,
    text_channel,
)
from google.protobuf.timestamp_pb2 import Timestamp
from hub_fakes import CREATED_AT, FakeGitHubService
from librebots.tools.v1.github_pb2 import (
    CONNECTION_STATUS_ACTIVE,
    CONNECTION_STATUS_PAUSED,
    CONNECTION_STATUS_WAITING_FOR_PING,
    PROBLEM_KIND_UNSPECIFIED,
    PROBLEM_KIND_WEBHOOK_GONE,
    TARGET_KIND_ORGANIZATION,
    TARGET_KIND_REPOSITORY,
    Connection,
    ConnectionStatus,
    DeleteConnectionRequest,
    RotateSecretRequest,
    Webhook,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools.ext.github.replies import choice_value

OTHER_CHANNEL = hikari.Snowflake(201)
OTHER_GUILD = hikari.Snowflake(101)
LAST_DELIVERY = Timestamp(seconds=1_796_100_000)
LIST_HEADER = "# GitHub connections\n-# Where this server gets GitHub's events."
LIST_FOOTER = (
    "-# Add one with </github add:900>, move or repair one with </github channel:900>, remove one with "
    "</github remove:900>."
)
UNKNOWN = [
    f"### {ERROR_ICON} Unknown connection",
    "This server has no such connection.",
    "-# Choose one from the list the option offers, or look at </github list:900>.",
]

type GitHub = tuple[FakeGitHubService, GitHubServiceStub]


def repository(fake: FakeGitHubService) -> Connection:
    return fake.add(
        Connection(
            id="hub",
            guild_id=GUILD,
            channel_id=CHANNEL,
            webhook_id=WEBHOOK,
            url="http://localhost:8080/github/hub",
            target_kind=TARGET_KIND_REPOSITORY,
            target="libre-bots/hub",
            status=CONNECTION_STATUS_ACTIVE,
            created_at=CREATED_AT,
            last_delivery_at=LAST_DELIVERY,
        )
    )


def waiting(fake: FakeGitHubService) -> Connection:
    return fake.add(
        Connection(
            id="new",
            guild_id=GUILD,
            channel_id=OTHER_CHANNEL,
            webhook_id=601,
            url="http://localhost:8080/github/new",
            status=CONNECTION_STATUS_WAITING_FOR_PING,
            created_at=CREATED_AT,
        )
    )


def paused_organisation(fake: FakeGitHubService) -> Connection:
    return fake.add(
        Connection(
            id="org",
            guild_id=GUILD,
            channel_id=CHANNEL,
            webhook_id=602,
            url="http://localhost:8080/github/org",
            target_kind=TARGET_KIND_ORGANIZATION,
            target="libre-bots",
            status=CONNECTION_STATUS_PAUSED,
            pause_reason=PROBLEM_KIND_WEBHOOK_GONE,
            created_at=CREATED_AT,
            last_delivery_at=LAST_DELIVERY,
        )
    )


def elsewhere(fake: FakeGitHubService) -> Connection:
    return fake.add(
        Connection(
            id="elsewhere",
            guild_id=OTHER_GUILD,
            channel_id=900,
            webhook_id=603,
            target_kind=TARGET_KIND_REPOSITORY,
            target="someone/else",
            status=CONNECTION_STATUS_ACTIVE,
        )
    )


async def test_list_shows_target_channel_status_and_last_delivery(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    repository(fake)
    waiting(fake)
    paused_organisation(fake)
    elsewhere(fake)

    answer = await bot.command("list")

    assert answer.accent == TOOLS.accent_color
    assert answer.texts == [
        LIST_HEADER,
        f"### libre-bots\nOrganisation in <#200> · {ERROR_ICON} Paused: the webhook I post with was deleted\n"
        "-# Last delivery <t:1796100000:R>",
        f"### libre-bots/hub\nRepository in <#200> · {SUCCESS_ICON} Active\n-# Last delivery <t:1796100000:R>",
        f"### Waiting for GitHub\nIn <#201> · {WARNING_ICON} Waiting for GitHub's ping; add the webhook in GitHub to "
        "finish.\n-# No delivery yet",
        LIST_FOOTER,
    ]


async def test_list_speaks_the_callers_language(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    waiting(fake)
    paused_organisation(fake)

    answer = await bot.command("list", locale=hikari.Locale.DE)

    assert answer.texts == [
        "# GitHub-Verbindungen\n-# Woher dieser Server die Events von GitHub bekommt.",
        f"### libre-bots\nOrganisation in <#200> · {ERROR_ICON} Pausiert: Der Webhook, mit dem ich poste, wurde "
        "gelöscht\n-# Letzte Lieferung <t:1796100000:R>",
        f"### Wartet auf GitHub\nIn <#201> · {WARNING_ICON} Wartet auf den Ping von GitHub; füge den Webhook in GitHub "
        "hinzu, um fertig zu werden.\n-# Noch keine Lieferung",
        "-# Füge eine mit </github add:900> hinzu, verlege oder repariere eine mit </github channel:900>, entferne "
        "eine mit </github remove:900>.",
    ]


def longest_name(number: int) -> str:
    return f"{'a' * 39}/{number:03}{'b' * 97}"


async def test_list_shows_paused_connections_before_the_others(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    for number in range(30):
        fake.add(
            Connection(
                id=f"c{number}",
                guild_id=GUILD,
                channel_id=CHANNEL,
                target=longest_name(number),
                status=CONNECTION_STATUS_PAUSED if number >= 28 else CONNECTION_STATUS_ACTIVE,
                pause_reason=PROBLEM_KIND_WEBHOOK_GONE if number >= 28 else PROBLEM_KIND_UNSPECIFIED,
            )
        )

    answer = await bot.command("list")

    titles = [text.partition("\n")[0] for text in answer.texts[1:-2]]
    assert titles[:3] == [f"### {longest_name(28)}", f"### {longest_name(29)}", f"### {longest_name(0)}"]
    assert answer.texts[-2].startswith("And ")


async def test_list_shows_a_status_it_does_not_know_plainly(bot: GitHubBot, github: GitHub) -> None:
    github[0].add(
        Connection(
            id="new",
            guild_id=GUILD,
            channel_id=CHANNEL,
            target="libre-bots/hub",
            status=cast(ConnectionStatus.ValueType, 9),
        )
    )

    answer = await bot.command("list")

    assert answer.texts[1] == "### libre-bots/hub\nIn <#200> · Unknown status\n-# No delivery yet"


async def test_list_without_connections_says_how_to_add_one(bot: GitHubBot, github: GitHub) -> None:
    elsewhere(github[0])

    answer = await bot.command("list")

    assert answer.texts == [LIST_HEADER, "No connections yet. Add one with </github add:900>."]


@pytest.mark.parametrize("locale", [hikari.Locale.EN_US, hikari.Locale.DE])
async def test_list_fills_discords_4000_characters_and_counts_the_rest(
    bot: GitHubBot, github: GitHub, locale: hikari.Locale
) -> None:
    fake, _ = github
    for number in range(40):
        fake.add(
            Connection(
                id=f"c{number}",
                guild_id=GUILD,
                channel_id=1234567890123456789,
                target_kind=TARGET_KIND_ORGANIZATION,
                target=longest_name(number),
                status=CONNECTION_STATUS_PAUSED,
                pause_reason=PROBLEM_KIND_UNSPECIFIED,
                last_delivery_at=LAST_DELIVERY,
            )
        )

    answer = await bot.command("list", locale=locale)

    rows = answer.texts[1:-2]
    assert sum(len(text) for text in answer.texts) <= 4000
    assert len(rows) > 10
    assert answer.texts[-2] in (
        f"And {40 - len(rows)} more connections.",
        f"Und {40 - len(rows)} weitere Verbindungen.",
    )


async def test_list_shows_at_most_as_many_rows_as_discord_takes_components(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    for number in range(40):
        fake.add(Connection(id=f"c{number}", guild_id=GUILD, channel_id=CHANNEL, status=CONNECTION_STATUS_ACTIVE))

    answer = await bot.command("list")

    assert len(answer.texts) == 1 + 34 + 2
    assert answer.texts[-2] == "And 6 more connections."


async def test_list_shows_neither_the_payload_url_nor_the_secret(bot: GitHubBot) -> None:
    added = await bot.command("add", option("channel", CHANNEL, hikari.OptionType.CHANNEL))
    assert "http://localhost:8080/github/connection-1" in added.texts[1]
    assert "secret-1" in added.texts[2]

    listed = await bot.command("list")

    assert not [
        text for text in listed.texts if "http://localhost:8080/github/connection-1" in text or "secret-1" in text
    ]


async def test_remove_deletes_the_connection_and_its_webhook(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    repository(fake)

    answer = await bot.command("remove", chosen_connection("hub"))

    bot.rest.delete_webhook.assert_awaited_once_with(WEBHOOK)
    assert fake.deleted == [DeleteConnectionRequest(guild_id=GUILD, connection_id="hub")]
    assert fake.connections == {}
    assert answer.accent == TOOLS.accent_color
    assert answer.texts == [
        f"### {SUCCESS_ICON} Connection removed",
        "I no longer post GitHub's events for the repository **libre-bots/hub** in <#200>.",
        "-# Delete the webhook in GitHub too, under Settings → Webhooks, or GitHub keeps sending to an address that "
        "no longer exists.",
    ]


async def test_remove_speaks_the_callers_language(bot: GitHubBot, github: GitHub) -> None:
    waiting(github[0])

    answer = await bot.command("remove", chosen_connection("new"), locale=hikari.Locale.DE)

    assert answer.texts == [
        f"### {SUCCESS_ICON} Verbindung entfernt",
        "Ich poste die Events von GitHub für die Verbindung, die noch auf GitHub wartet, in <#201> nicht mehr.",
        "-# Lösche den Webhook auch in GitHub unter Settings → Webhooks, sonst sendet GitHub weiter an eine Adresse, "
        "die es nicht mehr gibt.",
    ]


async def test_remove_takes_a_webhook_that_is_already_gone(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    paused_organisation(fake)
    bot.rest.delete_webhook.side_effect = hikari.NotFoundError(
        url="https://discord.com/api/v10/webhooks/602", headers={}, raw_body=b""
    )

    answer = await bot.command("remove", chosen_connection("org"))

    assert fake.connections == {}
    assert answer.texts[1] == "I no longer post GitHub's events for the organisation **libre-bots** in <#200>."


@pytest.mark.parametrize(
    "error",
    [
        hikari.ForbiddenError(url="https://discord.com/api/v10/webhooks/600", headers={}, raw_body=b""),
        hikari.InternalServerError(
            url="https://discord.com/api/v10/webhooks/600",
            status=HTTPStatus.INTERNAL_SERVER_ERROR,
            headers={},
            raw_body=b"",
        ),
    ],
    ids=["forbidden", "server-error"],
)
async def test_remove_says_where_a_webhook_it_could_not_delete_is_left(
    bot: GitHubBot, github: GitHub, error: hikari.HTTPError
) -> None:
    fake, _ = github
    repository(fake)
    bot.rest.delete_webhook.side_effect = error

    answer = await bot.command("remove", chosen_connection("hub"))

    assert fake.connections == {}
    assert answer.accent == TOOLS.accent_color
    assert answer.texts[3:] == [
        f"-# {WARNING_ICON} I could not delete my webhook in <#200>; you can delete it in that channel's settings "
        "under Integrations."
    ]


async def test_remove_deletes_the_webhook_only_after_the_hub_deleted_the_connection(
    bot: GitHubBot, github: GitHub
) -> None:
    fake, _ = github
    repository(fake)
    connections_when_deleting: list[int] = []

    async def delete_webhook(webhook: hikari.SnowflakeishOr[hikari.PartialWebhook]) -> None:
        connections_when_deleting.append(len(fake.connections))

    bot.rest.delete_webhook.side_effect = delete_webhook

    await bot.command("remove", chosen_connection("hub"))

    assert connections_when_deleting == [0]


async def test_remove_keeps_the_webhook_when_the_hub_is_unavailable(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    repository(fake)
    fake.unavailable = True

    answer = await bot.command("remove", chosen_connection("hub"))

    assert answer.texts[0] == "### Not reachable right now"
    bot.rest.delete_webhook.assert_not_awaited()
    assert "hub" in fake.connections


async def test_remove_finishes_when_the_hub_deleted_the_connection_without_answering(
    bot: GitHubBot, github: GitHub
) -> None:
    fake, _ = github
    repository(fake)
    fake.answer_lost = True

    answer = await bot.command("remove", chosen_connection("hub"))

    assert fake.connections == {}
    bot.rest.delete_webhook.assert_awaited_once_with(WEBHOOK)
    assert answer.texts[0] == f"### {SUCCESS_ICON} Connection removed"
    assert answer.texts[3:] == [
        f'-# {WARNING_ICON} I could not confirm that this connection\'s webhook "LibreTools" in <#200> is gone. Other '
        "connections' webhooks have the same name, so delete only this one, in that channel's settings under "
        "Integrations."
    ]


async def test_remove_after_a_lost_answer_says_so_in_german(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    repository(fake)
    fake.answer_lost = True

    answer = await bot.command("remove", chosen_connection("hub"), locale=hikari.Locale.DE)

    assert answer.texts[3:] == [
        f"-# {WARNING_ICON} Ich konnte nicht bestätigen, dass der Webhook „LibreTools“ dieser Verbindung in <#200> "
        "gelöscht ist. Die Webhooks anderer Verbindungen heißen genauso, lösche deshalb nur diesen, in den "
        "Einstellungen des Kanals unter Integrationen."
    ]


async def test_remove_deletes_the_webhook_the_hub_names(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    repository(fake)
    fake.moved_after_listing["hub"] = Webhook(channel_id=OTHER_CHANNEL, webhook_id=610, token="moved")

    answer = await bot.command("remove", chosen_connection("hub"))

    bot.rest.delete_webhook.assert_awaited_once_with(610)
    assert answer.texts[1] == "I no longer post GitHub's events for the repository **libre-bots/hub** in <#201>."


async def test_remove_of_a_connection_removed_meanwhile_keeps_the_webhook(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    repository(fake)
    fake.removed_after_listing.add("hub")

    answer = await bot.command("remove", chosen_connection("hub"))

    assert answer.texts == UNKNOWN
    bot.rest.delete_webhook.assert_not_awaited()


async def test_remove_refuses_an_unknown_connection(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    elsewhere(fake)

    answer = await bot.command("remove", chosen_connection("elsewhere"))

    assert answer.accent == RED
    assert answer.texts == UNKNOWN
    bot.rest.delete_webhook.assert_not_awaited()
    assert fake.deleted == []


async def test_secret_shows_the_new_secret_once(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    repository(fake)

    answer = await bot.command("secret", chosen_connection("hub"))

    assert fake.rotated == [RotateSecretRequest(guild_id=GUILD, connection_id="hub")]
    assert answer.accent == TOOLS.accent_color
    assert answer.texts == [
        f"# {SUCCESS_ICON} New secret\n-# For the repository **libre-bots/hub** in <#200>.",
        "### Payload URL\n```\nhttp://localhost:8080/github/hub\n```",
        f"### Secret\n```\nsecret-1\n```\n"
        f"{WARNING_ICON} **I show this secret only now. Copy it before you close this message.**",
        "-# In GitHub, open the webhook under **Settings → Webhooks**, paste the new secret and save it; the payload "
        "URL stays the same. Until then I refuse GitHub's deliveries.",
    ]


async def test_secret_speaks_the_callers_language(bot: GitHubBot, github: GitHub) -> None:
    repository(github[0])

    answer = await bot.command("secret", chosen_connection("hub"), locale=hikari.Locale.DE)

    assert answer.texts == [
        f"# {SUCCESS_ICON} Neues Secret\n-# Für das Repository **libre-bots/hub** in <#200>.",
        "### Payload URL\n```\nhttp://localhost:8080/github/hub\n```",
        f"### Secret\n```\nsecret-1\n```\n"
        f"{WARNING_ICON} **Dieses Secret zeige ich nur jetzt. Kopiere es, bevor du diese Nachricht schließt.**",
        "-# Öffne in GitHub den Webhook unter **Settings → Webhooks**, füge das neue Secret ein und speichere; die "
        "Payload URL bleibt gleich. Bis dahin lehne ich die Lieferungen von GitHub ab.",
    ]


async def test_secret_logs_no_secret(bot: GitHubBot, github: GitHub, caplog: pytest.LogCaptureFixture) -> None:
    repository(github[0])

    with caplog.at_level(logging.DEBUG):
        await bot.command("secret", chosen_connection("hub"))

    assert "Replaced the secret of a GitHub connection in channel 200 of guild 100" in caplog.text
    assert "secret-1" not in caplog.text


async def test_secret_refuses_an_unknown_connection(bot: GitHubBot, github: GitHub) -> None:
    elsewhere(github[0])

    answer = await bot.command("secret", chosen_connection("elsewhere"))

    assert answer.accent == RED
    assert answer.texts == UNKNOWN


@pytest.mark.parametrize("subcommand", ["channel", "remove", "secret"])
async def test_the_connection_option_offers_the_guilds_connections(
    bot: GitHubBot, github: GitHub, subcommand: str
) -> None:
    fake, _ = github
    repository(fake)
    waiting(fake)
    elsewhere(fake)

    offered = await bot.offered(subcommand, "")

    assert offered == [
        ("libre-bots/hub in #github", choice_value("hub")),
        ("Waiting for GitHub in 201", choice_value("new")),
    ]


@pytest.mark.parametrize(("typed", "offered"), [("/HUB", ["hub"]), ("#git", ["hub", "org"]), ("waiting", ["new"])])
async def test_the_connection_option_matches_target_and_channel(
    bot: GitHubBot, github: GitHub, typed: str, offered: list[str]
) -> None:
    fake, _ = github
    repository(fake)
    waiting(fake)
    paused_organisation(fake)

    choices = await bot.offered("remove", typed)

    assert [value for _, value in choices] == [choice_value(connection_id) for connection_id in offered]


async def test_the_connection_option_leaves_out_a_channel_the_member_cannot_view(
    bot: GitHubBot, github: GitHub
) -> None:
    fake, _ = github
    repository(fake)
    waiting(fake)
    bot.channel.permission_overwrites = {GUILD: overwrite(hikari.Permissions.NONE, hikari.Permissions.VIEW_CHANNEL)}

    assert await bot.offered("remove", "") == [("Waiting for GitHub in 201", choice_value("new"))]


async def test_the_connection_option_names_an_uncached_channel_by_its_full_id(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    fake.add(
        Connection(
            id="far",
            guild_id=GUILD,
            channel_id=1234567890123456789,
            target="libre-bots/far",
            status=CONNECTION_STATUS_ACTIVE,
        )
    )

    assert await bot.offered("remove", "") == [("libre-bots/far in 1234567890123456789", choice_value("far"))]


@pytest.mark.parametrize("admin", [True, False], ids=["administrator", "role-allowed"])
async def test_the_connection_option_names_a_channel_the_member_may_view(
    bot: GitHubBot, github: GitHub, admin: bool
) -> None:
    repository(github[0])
    staff = hikari.Snowflake(500)
    bot.channel.permission_overwrites = {
        GUILD: overwrite(hikari.Permissions.NONE, hikari.Permissions.VIEW_CHANNEL),
        staff: overwrite(hikari.Permissions.VIEW_CHANNEL, hikari.Permissions.NONE),
    }
    if admin:
        bot.caller.permissions = hikari.Permissions.ADMINISTRATOR
    else:
        bot.caller.role_ids = [GUILD, staff]

    assert await bot.offered("remove", "") == [("libre-bots/hub in #github", choice_value("hub"))]


async def test_the_connection_option_offers_nothing_when_the_hub_fails(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    repository(fake)
    fake.unlistable = True

    assert await bot.offered("remove", "") == []


async def test_the_connection_option_gives_the_hub_two_seconds(bot: GitHubBot, github: GitHub) -> None:
    fake, _ = github
    repository(fake)

    await bot.offered("remove", "")

    (time_left,) = fake.list_time_left
    assert time_left is not None
    assert 1 < time_left < 3


async def test_secret_for_a_connection_waiting_for_github_shows_how_to_add_the_webhook(
    bot: GitHubBot, github: GitHub
) -> None:
    waiting(github[0])
    bot.channels[OTHER_CHANNEL] = text_channel(OTHER_CHANNEL, "releases")

    answer = await bot.command("secret", chosen_connection("new"))

    assert answer.texts[1] == "### Payload URL\n```\nhttp://localhost:8080/github/new\n```"
    assert answer.texts[3] == (
        "### In GitHub\n"
        "1. In the repository or organisation, open **Settings → Webhooks → Add webhook**.\n"
        "2. Paste the payload URL and the secret, and set the content type to `application/json`.\n"
        "3. Choose the events: pushes, pull requests, issues, releases and workflow runs, or just everything. "
        "Then add the webhook."
    )


async def test_the_connection_option_does_not_send_the_payload_urls_path(bot: GitHubBot, github: GitHub) -> None:
    connection = repository(github[0])

    ((_, value),) = await bot.offered("remove", "")

    assert value == choice_value("hub")
    assert len(str(value)) == 16
    assert str(value) not in connection.url and connection.id not in str(value)
