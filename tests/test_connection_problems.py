from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, Mapping
from http import HTTPStatus
from typing import Any
from unittest.mock import NonCallableMagicMock, create_autospec

import grpc
import hikari
import pytest
from github_bot import ERROR_ICON, RED, Answer, application_emojis, catalog, mentioned
from hub_fakes import CREATED_AT, FakeGitHubService, ProblemItem, serving
from librebots.hub.v1.shards_pb2 import ShardSet
from librebots.kit import CommandMentions, GuildLanguages
from librebots.tools.v1.github_pb2 import (
    PROBLEM_KIND_UNSPECIFIED,
    PROBLEM_KIND_WEBHOOK_GONE,
    ConfirmConnectionProblemRequest,
    ConnectionProblem,
    ProblemKind,
    WatchConnectionProblemsResponse,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools.connection_problems import ConnectionProblems

GUILD = 100
CHANNEL = 200
UPDATES = 210
SAFETY = 220
SNAPSHOT_DONE = WatchConnectionProblemsResponse(snapshot_done=True)
WEBHOOK_GONE = [
    f"### {ERROR_ICON} GitHub events stopped",
    "GitHub's events for **libre-bots/hub** no longer arrive in <#200> because the webhook I posted them with was "
    "deleted.",
    "-# Someone who may manage webhooks in <#200> can repair this with </github channel:900>, in the same channel or "
    "another one. Nothing changes in GitHub.",
]
WEBHOOK_GONE_ELSEWHERE = [
    WEBHOOK_GONE[0],
    "GitHub's events for a GitHub connection no longer arrive in <#200> because the webhook I posted them with was "
    "deleted.",
    WEBHOOK_GONE[2],
]
CHANNEL_GONE = [
    f"### {ERROR_ICON} GitHub events stopped",
    "GitHub's events for a GitHub connection are paused because their channel was deleted.",
    "-# Someone who may manage webhooks can repair this with </github channel:900> in another channel. Nothing "
    "changes in GitHub.",
]


class Watched:
    def __init__(
        self,
        fake: FakeGitHubService,
        problems: ConnectionProblems,
        bot: NonCallableMagicMock,
        languages: NonCallableMagicMock,
    ) -> None:
        self.fake = fake
        self.problems = problems
        self.bot = bot
        self.rest: NonCallableMagicMock = bot.rest
        self.guild: NonCallableMagicMock = bot.cache.get_guild.return_value
        self.languages = languages

    async def next_stream(self) -> asyncio.Queue[ProblemItem]:
        async with asyncio.timeout(2):
            return await self.fake.streams.get()

    def failing(self, errors: Mapping[int, hikari.HTTPError]) -> None:
        """Let posting in the channels named in `errors` fail with their error."""

        async def create_message(channel: hikari.SnowflakeishOr[hikari.TextableChannel], **_: Any) -> hikari.Message:
            if (error := errors.get(int(channel))) is not None:
                raise error
            return create_autospec(hikari.Message, instance=True)

        self.rest.create_message.side_effect = create_message

    async def guild_payload(self, name: str, payload: Mapping[str, Any]) -> None:
        shard = create_autospec(hikari.api.GatewayShard, instance=True)
        event = hikari.ShardPayloadEvent(app=self.bot, shard=shard, name=name, payload=payload)
        await self.problems.remember_safety_alerts_channel(event)

    async def handled(self, item: ProblemItem) -> None:
        stream = await self.next_stream()
        await stream.put(item)
        await self.fake.until(lambda: len(self.fake.confirmed) == 1)

    def notices(self) -> list[tuple[int, Answer]]:
        """Every notice the bot tried to post, with its channel, in order."""
        sent: list[tuple[int, Answer]] = []
        for call in self.rest.create_message.await_args_list:
            assert call.kwargs["user_mentions"] is False
            assert call.kwargs["role_mentions"] is False
            assert call.kwargs["mentions_everyone"] is False
            sent.append((call.args[0], Answer(call.kwargs["components"])))
        return sent

    def tried_channels(self) -> list[int]:
        return [channel for channel, _ in self.notices()]


def connection_problem(
    problem_id: int, *, target: str = "libre-bots/hub", kind: ProblemKind.ValueType = PROBLEM_KIND_WEBHOOK_GONE
) -> ConnectionProblem:
    return ConnectionProblem(
        problem_id=problem_id,
        guild_id=GUILD,
        connection_id="hub",
        channel_id=CHANNEL,
        kind=kind,
        target=target,
        created_at=CREATED_AT,
    )


def problem(
    problem_id: int, *, target: str = "libre-bots/hub", kind: ProblemKind.ValueType = PROBLEM_KIND_WEBHOOK_GONE
) -> ProblemItem:
    return WatchConnectionProblemsResponse(problem=connection_problem(problem_id, target=target, kind=kind))


def guild_available(guild_id: int) -> hikari.GuildAvailableEvent:
    event = create_autospec(hikari.GuildAvailableEvent, instance=True)
    event.guild_id = hikari.Snowflake(guild_id)
    return event


def confirmed(problem_id: int) -> ConfirmConnectionProblemRequest:
    return ConfirmConnectionProblemRequest(guild_id=GUILD, problem_id=problem_id)


def missing(channel_id: int) -> hikari.NotFoundError:
    return hikari.NotFoundError(
        url=f"https://discord.com/api/v10/channels/{channel_id}/messages", headers={}, raw_body=b""
    )


def refused(channel_id: int) -> hikari.ForbiddenError:
    return hikari.ForbiddenError(
        url=f"https://discord.com/api/v10/channels/{channel_id}/messages", headers={}, raw_body=b""
    )


@pytest.fixture
async def watched() -> AsyncGenerator[Watched]:
    fake = FakeGitHubService()
    bot = create_autospec(hikari.GatewayBot, instance=True)
    bot.rest = create_autospec(hikari.api.RESTClient, instance=True)
    bot.cache = create_autospec(hikari.api.Cache, instance=True)
    guild = create_autospec(hikari.GatewayGuild, instance=True)
    guild.id = hikari.Snowflake(GUILD)
    guild.public_updates_channel_id = None
    bot.cache.get_guild.return_value = guild
    icons = application_emojis(bot, bot.rest)
    await icons.load(300)
    languages = create_autospec(GuildLanguages, instance=True)
    languages.locale.return_value = "en-US"
    mentions = create_autospec(CommandMentions, instance=True)
    mentions.mention.side_effect = mentioned
    async with serving(github=fake) as hub:
        problems = ConnectionProblems(
            bot, GitHubServiceStub(hub.channel), languages, catalog(), icons, mentions, retry_after=0
        )
        problems.start([2, 0], 4)
        yield Watched(fake, problems, bot, languages)
        await problems.close()


async def test_follows_the_problems_of_the_process_shards(watched: Watched) -> None:
    await watched.next_stream()

    assert [request.shards for request in watched.fake.watched] == [ShardSet(shard_ids=[0, 2], shard_count=4)]


async def test_posts_a_red_notice_in_the_connections_channel_and_confirms_the_problem(watched: Watched) -> None:
    stream = await watched.next_stream()

    await stream.put(problem(7))
    await stream.put(SNAPSHOT_DONE)
    await watched.fake.until(lambda: len(watched.fake.confirmed) == 1)

    ((channel, notice),) = watched.notices()
    assert channel == CHANNEL
    assert notice.accent == RED
    assert notice.texts == WEBHOOK_GONE
    assert watched.fake.confirmed == [confirmed(7)]
    watched.languages.locale.assert_awaited_with(GUILD)


async def test_posts_problems_that_arrive_after_the_snapshot(watched: Watched) -> None:
    stream = await watched.next_stream()
    await stream.put(SNAPSHOT_DONE)

    await stream.put(problem(8))
    await stream.put(problem(9))
    await watched.fake.until(lambda: len(watched.fake.confirmed) == 2)

    assert watched.fake.confirmed == [confirmed(8), confirmed(9)]
    assert watched.tried_channels() == [CHANNEL, CHANNEL]


async def test_a_deleted_channel_sends_the_notice_to_the_community_updates_channel(watched: Watched) -> None:
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": str(SAFETY)})
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL, UPDATES]
    assert watched.notices()[-1][1].texts == CHANNEL_GONE
    assert watched.fake.confirmed == [confirmed(7)]


async def test_without_a_community_updates_channel_the_safety_channel_gets_the_notice(watched: Watched) -> None:
    await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": str(SAFETY)})
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL, SAFETY]
    assert watched.notices()[-1][1].texts == CHANNEL_GONE


async def test_a_channel_that_refuses_the_bot_is_passed_over(watched: Watched) -> None:
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": str(SAFETY)})
    watched.failing({CHANNEL: refused(CHANNEL), UPDATES: refused(UPDATES)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL, UPDATES, SAFETY]
    assert watched.notices()[-1][1].texts == WEBHOOK_GONE_ELSEWHERE


async def test_only_a_missing_own_channel_counts_as_deleted(watched: Watched) -> None:
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": str(SAFETY)})
    watched.failing({CHANNEL: refused(CHANNEL), UPDATES: missing(UPDATES)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL, UPDATES, SAFETY]
    assert watched.notices()[-1][1].texts == WEBHOOK_GONE_ELSEWHERE


@pytest.mark.parametrize(
    "error",
    [
        hikari.BadRequestError(
            url="https://discord.com/api/v10/channels/200/messages",
            headers={},
            raw_body=b"",
            message="Message was blocked by AutoMod",
            code=200000,
        ),
        hikari.UnauthorizedError(url="https://discord.com/api/v10/channels/200/messages", headers={}, raw_body=b""),
    ],
    ids=["automod", "unauthorized"],
)
async def test_any_refusal_of_a_channel_passes_it_over(
    watched: Watched, caplog: pytest.LogCaptureFixture, error: hikari.HTTPError
) -> None:
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    watched.failing({CHANNEL: error})

    with caplog.at_level(logging.INFO, logger="tools.connection_problems"):
        await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL, UPDATES]
    assert watched.notices()[-1][1].texts == WEBHOOK_GONE_ELSEWHERE
    assert f"Channel 200 of guild 100 refused the notice of problem 7: {type(error).__name__}" in caplog.text
    assert len(watched.fake.watched) == 1


async def test_a_failed_confirmation_does_not_post_the_notice_again(watched: Watched) -> None:
    watched.fake.failing_confirms = 1
    first = await watched.next_stream()

    await first.put(problem(7))
    second = await watched.next_stream()
    await second.put(problem(7))
    await watched.fake.until(lambda: len(watched.fake.confirmed) == 1)

    assert watched.tried_channels() == [CHANNEL]
    assert watched.fake.confirmed == [confirmed(7)]


async def test_a_stream_left_after_a_failure_is_cancelled(watched: Watched) -> None:
    watched.rest.create_message.side_effect = hikari.InternalServerError(
        url="https://discord.com/api/v10/channels/200/messages",
        status=HTTPStatus.INTERNAL_SERVER_ERROR,
        headers={},
        raw_body=b"",
    )
    first = await watched.next_stream()

    await first.put(problem(7))
    await watched.next_stream()
    await watched.fake.until(lambda: watched.fake.closed_streams == 1)

    assert watched.fake.confirmed == []


async def test_a_missing_community_updates_channel_is_passed_over(watched: Watched) -> None:
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": str(SAFETY)})
    watched.failing({CHANNEL: missing(CHANNEL), UPDATES: missing(UPDATES)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL, UPDATES, SAFETY]
    assert watched.notices()[-1][1].texts == CHANNEL_GONE


@pytest.mark.parametrize(
    ("updates", "safety", "errors"),
    [
        (None, None, {CHANNEL: missing(CHANNEL)}),
        (None, None, {CHANNEL: refused(CHANNEL)}),
        (UPDATES, SAFETY, {CHANNEL: missing(CHANNEL), UPDATES: refused(UPDATES), SAFETY: refused(SAFETY)}),
    ],
    ids=["channel-gone", "channel-refuses", "every-channel-refuses"],
)
async def test_without_a_channel_that_takes_it_only_the_log_names_the_problem(
    watched: Watched,
    caplog: pytest.LogCaptureFixture,
    updates: int | None,
    safety: int | None,
    errors: Mapping[int, hikari.HTTPError],
) -> None:
    watched.guild.public_updates_channel_id = None if updates is None else hikari.Snowflake(updates)
    if safety is not None:
        await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": str(safety)})
    watched.failing(errors)

    with caplog.at_level(logging.WARNING, logger="tools.connection_problems"):
        await watched.handled(problem(7))

    assert watched.tried_channels() == [channel for channel in (CHANNEL, updates, safety) if channel is not None]
    assert "Could not post the notice of problem 7 of guild 100 in channel 200 or a notice channel" in caplog.text
    assert "libre-bots/hub" not in caplog.text
    assert watched.fake.confirmed == [confirmed(7)]


async def test_a_channel_named_twice_is_tried_once(watched: Watched) -> None:
    watched.guild.public_updates_channel_id = hikari.Snowflake(CHANNEL)
    await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": str(SAFETY)})
    watched.failing({CHANNEL: refused(CHANNEL)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL, SAFETY]


async def test_a_guild_the_cache_lacks_is_waited_for(watched: Watched) -> None:
    watched.bot.cache.get_guild.return_value = None
    arrived = guild_available(GUILD)
    arrived.guild = watched.guild
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    watched.bot.wait_for.return_value = arrived
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7))

    call = watched.bot.wait_for.await_args
    assert call is not None
    assert call.args == (hikari.GuildAvailableEvent,)
    assert call.kwargs["timeout"] == 10
    assert [call.kwargs["predicate"](guild_available(guild_id)) for guild_id in (GUILD, 101)] == [True, False]
    assert watched.tried_channels() == [CHANNEL, UPDATES]
    watched.rest.fetch_guild.assert_not_awaited()


async def test_a_guild_arriving_during_the_wait_brings_its_safety_channel(watched: Watched) -> None:
    watched.bot.cache.get_guild.return_value = None
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)

    async def arrive(*_: object, **__: object) -> hikari.GuildAvailableEvent:
        # hikari passes the raw payload on before the waiter learns that the guild is there.
        await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": str(SAFETY)})
        arrived = guild_available(GUILD)
        arrived.guild = watched.guild
        return arrived

    watched.bot.wait_for.side_effect = arrive
    watched.failing({CHANNEL: refused(CHANNEL), UPDATES: refused(UPDATES)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL, UPDATES, SAFETY]


async def test_the_bot_remembers_the_last_thousand_problems_it_handled(watched: Watched) -> None:
    for problem_id in range(1, 1002):
        await watched.problems.post_notice_and_confirm(connection_problem(problem_id))
    assert len(watched.notices()) == 1001

    await watched.problems.post_notice_and_confirm(connection_problem(1001))
    await watched.problems.post_notice_and_confirm(connection_problem(2))
    assert len(watched.notices()) == 1001

    await watched.problems.post_notice_and_confirm(connection_problem(1))
    assert len(watched.notices()) == 1002


async def test_a_guild_that_does_not_arrive_is_fetched_for_its_community_updates_channel(watched: Watched) -> None:
    watched.bot.cache.get_guild.return_value = None
    watched.bot.wait_for.side_effect = TimeoutError
    fetched = create_autospec(hikari.RESTGuild, instance=True)
    fetched.public_updates_channel_id = hikari.Snowflake(UPDATES)
    watched.rest.fetch_guild.return_value = fetched
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7))

    watched.rest.fetch_guild.assert_awaited_once_with(GUILD)
    assert watched.tried_channels() == [CHANNEL, UPDATES]


async def test_a_guild_discord_does_not_show_leaves_only_the_connections_channel(watched: Watched) -> None:
    watched.bot.cache.get_guild.return_value = None
    watched.bot.wait_for.side_effect = TimeoutError
    watched.rest.fetch_guild.side_effect = hikari.ForbiddenError(
        url="https://discord.com/api/v10/guilds/100", headers={}, raw_body=b""
    )
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL]
    assert watched.fake.confirmed == [confirmed(7)]


@pytest.mark.parametrize(
    ("name", "payload"),
    [("GUILD_UPDATE", {"id": str(GUILD), "safety_alerts_channel_id": None}), ("GUILD_DELETE", {"id": str(GUILD)})],
    ids=["unset", "guild-gone"],
)
async def test_the_safety_channel_follows_the_guild_payloads(
    watched: Watched, name: str, payload: Mapping[str, Any]
) -> None:
    await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": str(SAFETY)})
    await watched.guild_payload("MESSAGE_CREATE", {"id": str(GUILD)})
    await watched.guild_payload(name, payload)
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL]


async def test_a_changed_safety_channel_gets_the_notice(watched: Watched) -> None:
    await watched.guild_payload("GUILD_CREATE", {"id": str(GUILD), "safety_alerts_channel_id": "221"})
    await watched.guild_payload("GUILD_UPDATE", {"id": str(GUILD), "safety_alerts_channel_id": str(SAFETY)})
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7))

    assert watched.tried_channels() == [CHANNEL, SAFETY]


@pytest.mark.parametrize(
    "target",
    ["**bold** and [a link](https://example.org)", "libre-bots/hub\n# A heading", "a" * 5000],
    ids=["markdown", "newline", "long"],
)
async def test_a_notice_shows_an_unusual_name_as_such(watched: Watched, target: str) -> None:
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7, target=target))

    (_, webhook_gone), (_, channel_gone) = watched.notices()
    assert webhook_gone.texts[1] == (
        "GitHub's events for a connection with an unusual name no longer arrive in <#200> because the webhook I posted "
        "them with was deleted."
    )
    assert (
        channel_gone.texts[1] == "GitHub's events for a GitHub connection are paused because their channel was deleted."
    )
    assert not [text for text in webhook_gone.texts + channel_gone.texts if target[:40] in text]


async def test_writes_the_notices_in_the_guilds_language(watched: Watched) -> None:
    watched.languages.locale.return_value = "de"
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7, target=""))

    (_, webhook_gone), (_, channel_gone) = watched.notices()
    assert webhook_gone.texts == [
        f"### {ERROR_ICON} GitHub-Events gestoppt",
        "Die Events von GitHub für die Verbindung, die noch auf GitHub wartet, kommen in <#200> nicht mehr an, weil "
        "der Webhook gelöscht wurde, mit dem ich sie gepostet habe.",
        "-# Wer in <#200> Webhooks verwalten darf, kann das mit </github channel:900> reparieren, im selben oder in "
        "einem anderen Kanal. In GitHub ändert sich nichts.",
    ]
    assert channel_gone.texts == [
        f"### {ERROR_ICON} GitHub-Events gestoppt",
        "Die Events von GitHub für eine GitHub-Verbindung sind pausiert, weil ihr Kanal gelöscht wurde.",
        "-# Wer Webhooks verwalten darf, kann das mit </github channel:900> in einem anderen Kanal reparieren. In "
        "GitHub ändert sich nichts.",
    ]


async def test_a_discord_failure_leaves_the_problem_for_the_next_stream(watched: Watched) -> None:
    watched.rest.create_message.side_effect = [
        hikari.InternalServerError(
            url="https://discord.com/api/v10/channels/200/messages",
            status=HTTPStatus.INTERNAL_SERVER_ERROR,
            headers={},
            raw_body=b"",
        ),
        create_autospec(hikari.Message, instance=True),
    ]
    first = await watched.next_stream()

    await first.put(problem(7))
    second = await watched.next_stream()
    assert watched.fake.confirmed == []
    await second.put(problem(7))
    await watched.fake.until(lambda: len(watched.fake.confirmed) == 1)

    assert watched.fake.confirmed == [confirmed(7)]


async def test_leaves_a_problem_of_an_unknown_kind_unconfirmed(
    watched: Watched, caplog: pytest.LogCaptureFixture
) -> None:
    stream = await watched.next_stream()

    with caplog.at_level(logging.WARNING, logger="tools.connection_problems"):
        await stream.put(problem(6, kind=PROBLEM_KIND_UNSPECIFIED))
        await stream.put(problem(7))
        await watched.fake.until(lambda: len(watched.fake.confirmed) == 1)

    assert watched.fake.confirmed == [confirmed(7)]
    assert "Leaving problem 6 of guild 100 unconfirmed" in caplog.text
    assert watched.tried_channels() == [CHANNEL]


@pytest.mark.parametrize("end", [grpc.StatusCode.UNAVAILABLE, None], ids=["failed", "ended"])
async def test_reconnects_when_the_stream_ends(watched: Watched, end: grpc.StatusCode | None) -> None:
    first = await watched.next_stream()
    await first.put(SNAPSHOT_DONE)

    await first.put(end)
    second = await watched.next_stream()
    await second.put(problem(7))
    await watched.fake.until(lambda: len(watched.fake.confirmed) == 1)

    assert len(watched.fake.watched) == 2
    assert watched.fake.confirmed == [confirmed(7)]


async def test_close_stops_following(watched: Watched) -> None:
    await watched.next_stream()

    await watched.problems.close()
    await watched.fake.until(lambda: watched.fake.closed_streams == 1)

    assert watched.fake.streams.empty()
    assert len(watched.fake.watched) == 1
    await watched.problems.close()


async def test_starts_only_once(watched: Watched) -> None:
    with pytest.raises(RuntimeError):
        watched.problems.start([0], 1)


async def test_a_notice_elsewhere_names_no_target_also_when_the_own_channel_is_gone(watched: Watched) -> None:
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    watched.failing({CHANNEL: missing(CHANNEL)})

    await watched.handled(problem(7))

    (own_channel, own), (fallback_channel, fallback) = watched.notices()
    assert (own_channel, fallback_channel) == (CHANNEL, UPDATES)
    assert "**libre-bots/hub**" in own.texts[1]
    assert not [text for text in fallback.texts if "libre-bots/hub" in text]


async def test_a_notice_elsewhere_hides_the_target_in_german_too(watched: Watched) -> None:
    watched.languages.locale.return_value = "de"
    watched.guild.public_updates_channel_id = hikari.Snowflake(UPDATES)
    watched.failing({CHANNEL: refused(CHANNEL)})

    await watched.handled(problem(7))

    assert watched.notices()[-1][1].texts[1] == (
        "Die Events von GitHub für eine GitHub-Verbindung kommen in <#200> nicht mehr an, weil der Webhook gelöscht "
        "wurde, mit dem ich sie gepostet habe."
    )
