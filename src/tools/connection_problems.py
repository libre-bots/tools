from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection

import grpc.aio
import hikari
from librebots.hub.v1.shards_pb2 import ShardSet
from librebots.kit import ApplicationEmojis, Catalog, CommandMentions, GuildLanguages, HubError, call_hub
from librebots.tools.v1.github_pb2 import (
    PROBLEM_KIND_WEBHOOK_GONE,
    ConfirmConnectionProblemRequest,
    ConnectionProblem,
    WatchConnectionProblemsRequest,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub
from risa import ui

from tools.ext.github.replies import refusal, target_text

__all__ = ["ConnectionProblems"]

_LOGGER = logging.getLogger(__name__)
_GUILD_PAYLOADS = frozenset({"GUILD_CREATE", "GUILD_UPDATE", "GUILD_DELETE"})
# Enough for every problem a hub outage can leave unconfirmed, few enough to cost nothing.
_HANDLED_REMEMBERED = 1000


class ConnectionProblems:
    """Tells guilds about the problems of their GitHub connections, as the hub's `WatchConnectionProblems` sends them
    for this process's shards.

    `start` follows the stream until `close`. Each problem gets a short red notice in the guild's language, in the
    first of these channels that takes it: the connection's own, the guild's Community Updates channel, its Safety
    Notifications channel. A guild that has not arrived from the gateway yet is waited for up to `guild_wait`
    seconds. Posted or not, the problem is then confirmed. When the stream ends or fails it is followed again after
    `retry_after` seconds, and the hub sends the problems not confirmed yet once more.

    hikari does not read a guild's Safety Notifications channel, so the bot has to pass its `ShardPayloadEvent`s to
    `remember_safety_alerts_channel`.
    """

    def __init__(
        self,
        bot: hikari.GatewayBot,
        connections: GitHubServiceStub,
        languages: GuildLanguages,
        catalog: Catalog,
        icons: ApplicationEmojis,
        mentions: CommandMentions,
        *,
        retry_after: float = 5,
        timeout: float = 10,
        guild_wait: float = 10,
    ) -> None:
        self._bot = bot
        self._connections = connections
        self._languages = languages
        self._catalog = catalog
        self._icons = icons
        self._mentions = mentions
        self._retry_after = retry_after
        self._timeout = timeout
        self._guild_wait = guild_wait
        self._safety_alerts_channels: dict[int, int] = {}
        self._handled: dict[int, None] = {}
        self._watch: asyncio.Task[None] | None = None

    def start(self, shard_ids: Collection[int], shard_count: int) -> None:
        """Follow the hub's problems for these shards until `close`."""
        if self._watch is not None:
            raise RuntimeError("the connection problems are already followed")
        shards = ShardSet(shard_ids=sorted(shard_ids), shard_count=shard_count)
        self._watch = asyncio.create_task(self._follow_watch(shards), name="github connection problems")

    async def close(self) -> None:
        """Stop following the problems."""
        if self._watch is None:
            return
        self._watch.cancel()
        await asyncio.wait({self._watch})
        self._watch = None

    async def post_notice_and_confirm(self, problem: ConnectionProblem) -> None:
        """Post the problem's notice in the first channel that takes it, or only log it with its ids, and confirm it.

        The notice says that the channel was deleted when Discord no longer knows the connection's channel, and that
        the webhook was deleted otherwise; a notice outside the connection's channel leaves out the repository or
        organisation. A channel that is missing or refuses the notice is passed over. A problem
        this process has handled before, whose confirmation failed, is only confirmed. Leaves a problem of a kind this
        version has no notice for unconfirmed, for a newer version to handle.
        """
        if problem.kind != PROBLEM_KIND_WEBHOOK_GONE:
            _LOGGER.warning(
                "Leaving problem %s of guild %s unconfirmed, because its kind %s has no notice",
                problem.problem_id,
                problem.guild_id,
                problem.kind,
            )
            return
        request = ConfirmConnectionProblemRequest(guild_id=problem.guild_id, problem_id=problem.problem_id)
        if problem.problem_id in self._handled:
            await call_hub(
                "ConfirmConnectionProblem", self._connections.ConfirmConnectionProblem(request, timeout=self._timeout)
            )
            return

        guild: hikari.Guild | None = self._bot.cache.get_guild(problem.guild_id)
        if guild is None:
            # Right after the start the guild may not have arrived from the gateway yet.
            try:
                arrived = await self._bot.wait_for(
                    hikari.GuildAvailableEvent,
                    timeout=self._guild_wait,
                    predicate=lambda event: event.guild_id == problem.guild_id,
                )
                guild = arrived.guild
            except TimeoutError:
                try:
                    guild = await self._bot.rest.fetch_guild(problem.guild_id)
                except hikari.NotFoundError, hikari.ForbiddenError:
                    guild = None
        found = [
            problem.channel_id,
            None if guild is None else guild.public_updates_channel_id,
            self._safety_alerts_channels.get(problem.guild_id),
        ]
        locale = await self._languages.locale(problem.guild_id)
        named = target_text(self._catalog, locale, problem.target)
        # The other channels' readers may not see the connection's channel, so a notice there names no target.
        unnamed = self._catalog.text(locale, "tools-github-target", kind="hidden", target="")
        command = self._mentions.mention("github channel")
        key = "tools-github-problem-webhook-gone"
        posted_in: int | None = None
        for channel_id in dict.fromkeys(channel_id for channel_id in found if channel_id is not None):
            layout = refusal(
                self._catalog,
                self._icons,
                locale,
                key,
                target=named if channel_id == problem.channel_id else unnamed,
                channel=f"<#{problem.channel_id}>",
                command=command,
            )
            try:
                await self._bot.rest.create_message(
                    channel_id, **ui.render(layout), user_mentions=False, role_mentions=False, mentions_everyone=False
                )
            except hikari.ClientHTTPResponseError as exc:
                if channel_id == problem.channel_id and isinstance(exc, hikari.NotFoundError):
                    key = "tools-github-problem-channel-gone"
                _LOGGER.info(
                    "Channel %s of guild %s refused the notice of problem %s: %s",
                    channel_id,
                    problem.guild_id,
                    problem.problem_id,
                    type(exc).__name__,
                )
                continue
            posted_in = channel_id
            break
        if posted_in is None:
            _LOGGER.warning(
                "Could not post the notice of problem %s of guild %s in channel %s or a notice channel of the guild",
                problem.problem_id,
                problem.guild_id,
                problem.channel_id,
            )
        else:
            _LOGGER.info(
                "Posted the notice of problem %s of guild %s in channel %s",
                problem.problem_id,
                problem.guild_id,
                posted_in,
            )
        self._handled[problem.problem_id] = None
        if len(self._handled) > _HANDLED_REMEMBERED:
            del self._handled[next(iter(self._handled))]
        await call_hub(
            "ConfirmConnectionProblem", self._connections.ConfirmConnectionProblem(request, timeout=self._timeout)
        )

    async def remember_safety_alerts_channel(self, event: hikari.ShardPayloadEvent) -> None:
        """Keep each guild's Safety Notifications channel from the raw payloads of its guild events."""
        if event.name not in _GUILD_PAYLOADS:
            return
        guild_id = int(event.payload["id"])
        channel_id = event.payload.get("safety_alerts_channel_id")
        if event.name == "GUILD_DELETE" or channel_id is None:
            self._safety_alerts_channels.pop(guild_id, None)
        else:
            self._safety_alerts_channels[guild_id] = int(channel_id)

    async def _follow_watch(self, shards: ShardSet) -> None:
        while True:
            try:
                call = self._connections.WatchConnectionProblems(WatchConnectionProblemsRequest(shards=shards))
                try:
                    async for message in call:
                        if message.snapshot_done:
                            _LOGGER.info("Following the problems of the GitHub connections")
                        else:
                            await self.post_notice_and_confirm(message.problem)
                finally:
                    call.cancel()
                _LOGGER.warning("The hub ended the problem watch; reconnecting in %g seconds", self._retry_after)
            except grpc.aio.AioRpcError as exc:
                _LOGGER.warning(
                    "The problem watch failed with %s: %s; reconnecting in %g seconds",
                    exc.code().name,
                    exc.details(),
                    self._retry_after,
                )
            except HubError as exc:
                _LOGGER.warning("Handling a problem failed: %s; reconnecting in %g seconds", exc, self._retry_after)
            except hikari.HTTPError as exc:
                _LOGGER.warning(
                    "Posting a problem's notice failed with %s; reconnecting in %g seconds",
                    type(exc).__name__,
                    self._retry_after,
                )
            except Exception:
                _LOGGER.exception(
                    "The problem watch failed unexpectedly; reconnecting in %g seconds", self._retry_after
                )
            await asyncio.sleep(self._retry_after)
