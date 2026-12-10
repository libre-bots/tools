from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import grpc
import grpc.aio
from google.protobuf.timestamp_pb2 import Timestamp
from google.rpc import error_details_pb2, status_pb2  # pyright: ignore[reportMissingTypeStubs]
from librebots.hub.v1 import guilds_pb2, guilds_pb2_grpc
from librebots.hub.v1.guilds_pb2_grpc import GuildServiceStub
from librebots.hub.v1.privacy_pb2_grpc import PrivacyServiceStub
from librebots.hub.v1.stats_pb2_grpc import StatsServiceStub
from librebots.kit import Hub
from librebots.tools.v1 import github_pb2, github_pb2_grpc

type ProblemItem = github_pb2.WatchConnectionProblemsResponse | grpc.StatusCode | None

PUBLIC_URL = "http://localhost:8080"
CREATED_AT = Timestamp(seconds=1_796_000_000)


class FakeGuildService(guilds_pb2_grpc.GuildServiceServicer):
    """The hub's GuildService, keeping the joins and leaves the bot reports; its other calls fail."""

    def __init__(self) -> None:
        self.joined: list[guilds_pb2.GuildJoinedRequest] = []
        self.left: list[guilds_pb2.GuildLeftRequest] = []

    async def GuildJoined(
        self,
        request: guilds_pb2.GuildJoinedRequest,
        context: grpc.aio.ServicerContext[guilds_pb2.GuildJoinedRequest, Awaitable[guilds_pb2.GuildJoinedResponse]],
    ) -> guilds_pb2.GuildJoinedResponse:
        self.joined.append(request)
        settings = guilds_pb2.GuildSettings(guild_id=request.guild_id, locale=request.preferred_locale)
        return guilds_pb2.GuildJoinedResponse(settings=settings)

    async def GuildLeft(
        self,
        request: guilds_pb2.GuildLeftRequest,
        context: grpc.aio.ServicerContext[guilds_pb2.GuildLeftRequest, Awaitable[guilds_pb2.GuildLeftResponse]],
    ) -> guilds_pb2.GuildLeftResponse:
        self.left.append(request)
        return guilds_pb2.GuildLeftResponse()

    async def SyncGuilds(
        self,
        request: guilds_pb2.SyncGuildsRequest,
        context: grpc.aio.ServicerContext[guilds_pb2.SyncGuildsRequest, Awaitable[guilds_pb2.SyncGuildsResponse]],
    ) -> guilds_pb2.SyncGuildsResponse:
        await context.abort(grpc.StatusCode.UNIMPLEMENTED, "the tests do not sync guilds")

    async def GetGuildSettings(
        self,
        request: guilds_pb2.GetGuildSettingsRequest,
        context: grpc.aio.ServicerContext[
            guilds_pb2.GetGuildSettingsRequest, Awaitable[guilds_pb2.GetGuildSettingsResponse]
        ],
    ) -> guilds_pb2.GetGuildSettingsResponse:
        await context.abort(grpc.StatusCode.UNIMPLEMENTED, "the bot has no guild settings yet")

    async def UpdateGuildSettings(
        self,
        request: guilds_pb2.UpdateGuildSettingsRequest,
        context: grpc.aio.ServicerContext[
            guilds_pb2.UpdateGuildSettingsRequest, Awaitable[guilds_pb2.UpdateGuildSettingsResponse]
        ],
    ) -> guilds_pb2.UpdateGuildSettingsResponse:
        await context.abort(grpc.StatusCode.UNIMPLEMENTED, "the bot has no guild settings yet")

    async def WatchGuildSettings(
        self,
        request: guilds_pb2.WatchGuildSettingsRequest,
        context: grpc.aio.ServicerContext[
            guilds_pb2.WatchGuildSettingsRequest, AsyncIterator[guilds_pb2.WatchGuildSettingsResponse]
        ],
    ) -> AsyncIterator[guilds_pb2.WatchGuildSettingsResponse]:
        await context.abort(grpc.StatusCode.UNIMPLEMENTED, "the bot has no guild settings yet")
        yield guilds_pb2.WatchGuildSettingsResponse()


class FakeGitHubService(github_pb2_grpc.GitHubServiceServicer):
    """The hub's GitHubService as the tests script it.

    Connections live in `connections` by id, numbered `connection-1` and on, each with a new secret `secret-<n>` from
    `CreateConnection` and `RotateSecret`. `CreateConnection` refuses a guild in `unregistered` once with
    `REASON_GUILD_NOT_REGISTERED`, as if the bot reported it right after. `CreateConnection` and `UpdateConnection`
    refuse with the reason in `refusal` when it is set; `UpdateConnection` sets only a new webhook, which ends a pause
    as in the hub. `ListConnections` keeps the seconds each call had left in `list_time_left`, fails with `UNAVAILABLE`
    while `unlistable` is set, and forgets the connections in `removed_after_listing` and gives those in
    `moved_after_listing` their new webhook once it has listed them. `CreateConnection`, `UpdateConnection` and
    `DeleteConnection` fail with `UNAVAILABLE` before changing anything while `unavailable` is set, and after the change
    while `answer_lost` is set. Calls for a connection of another guild or none fail with `REASON_CONNECTION_NOT_FOUND`.
    Each `WatchConnectionProblems` stream shows up in `streams` as a queue: the test puts messages into it, a status
    code to end the stream with that error, or `None` to end it normally; `closed_streams` counts the streams that
    ended, also by the bot cancelling them. The next `failing_confirms` confirmations fail with `UNAVAILABLE`.
    """

    def __init__(self) -> None:
        self.connections: dict[str, github_pb2.Connection] = {}
        self.created: list[github_pb2.CreateConnectionRequest] = []
        self.updated: list[github_pb2.UpdateConnectionRequest] = []
        self.deleted: list[github_pb2.DeleteConnectionRequest] = []
        self.rotated: list[github_pb2.RotateSecretRequest] = []
        self.confirmed: list[github_pb2.ConfirmConnectionProblemRequest] = []
        self.watched: list[github_pb2.WatchConnectionProblemsRequest] = []
        self.streams: asyncio.Queue[asyncio.Queue[ProblemItem]] = asyncio.Queue()
        self.unregistered: set[int] = set()
        self.refusal: str | None = None
        self.unlistable = False
        self.list_time_left: list[float | None] = []
        self.unavailable = False
        self.removed_after_listing: set[str] = set()
        self.moved_after_listing: dict[str, github_pb2.Webhook] = {}
        self.answer_lost = False
        self.failing_confirms = 0
        self.closed_streams = 0
        self._changed = asyncio.Event()
        self._secrets = 0

    async def until(self, condition: Callable[[], bool]) -> None:
        """Wait up to two seconds for `condition`, checking it again after each confirmation and each ended stream."""
        async with asyncio.timeout(2):
            while not condition():
                self._changed.clear()
                await self._changed.wait()

    def add(self, connection: github_pb2.Connection) -> github_pb2.Connection:
        self.connections[connection.id] = connection
        return connection

    async def CreateConnection(
        self,
        request: github_pb2.CreateConnectionRequest,
        context: grpc.aio.ServicerContext[
            github_pb2.CreateConnectionRequest, Awaitable[github_pb2.CreateConnectionResponse]
        ],
    ) -> github_pb2.CreateConnectionResponse:
        self.created.append(request)
        if request.guild_id in self.unregistered:
            self.unregistered.discard(request.guild_id)
            await abort_with_reason(context, grpc.StatusCode.NOT_FOUND, "REASON_GUILD_NOT_REGISTERED")
        if self.refusal is not None:
            await abort_with_reason(context, grpc.StatusCode.INVALID_ARGUMENT, self.refusal)
        await self._abort_while_unavailable(context)
        connection_id = f"connection-{len(self.created)}"
        connection = self.add(
            github_pb2.Connection(
                id=connection_id,
                guild_id=request.guild_id,
                channel_id=request.webhook.channel_id,
                webhook_id=request.webhook.webhook_id,
                url=f"{PUBLIC_URL}/github/{connection_id}",
                status=github_pb2.CONNECTION_STATUS_WAITING_FOR_PING,
                created_at=CREATED_AT,
            )
        )
        secret = self._new_secret()
        await self._abort_if_the_answer_is_lost(context)
        return github_pb2.CreateConnectionResponse(connection=connection, secret=secret)

    async def ListConnections(
        self,
        request: github_pb2.ListConnectionsRequest,
        context: grpc.aio.ServicerContext[
            github_pb2.ListConnectionsRequest, Awaitable[github_pb2.ListConnectionsResponse]
        ],
    ) -> github_pb2.ListConnectionsResponse:
        self.list_time_left.append(context.time_remaining())
        if self.unlistable:
            await context.abort(grpc.StatusCode.UNAVAILABLE, "the hub is gone")
        found = [connection for connection in self.connections.values() if connection.guild_id == request.guild_id]
        response = github_pb2.ListConnectionsResponse(connections=found)
        for connection_id in self.removed_after_listing:
            self.connections.pop(connection_id, None)
        for connection_id, webhook in self.moved_after_listing.items():
            self.connections[connection_id].channel_id = webhook.channel_id
            self.connections[connection_id].webhook_id = webhook.webhook_id
        return response

    async def UpdateConnection(
        self,
        request: github_pb2.UpdateConnectionRequest,
        context: grpc.aio.ServicerContext[
            github_pb2.UpdateConnectionRequest, Awaitable[github_pb2.UpdateConnectionResponse]
        ],
    ) -> github_pb2.UpdateConnectionResponse:
        self.updated.append(request)
        if self.refusal is not None:
            await abort_with_reason(context, grpc.StatusCode.INVALID_ARGUMENT, self.refusal)
        if list(request.update_mask.paths) != ["webhook"]:
            await context.abort(grpc.StatusCode.UNIMPLEMENTED, "the bot changes only the webhook")
        await self._abort_while_unavailable(context)
        connection = await self._connection_of(request.guild_id, request.connection_id, context)
        connection.channel_id = request.webhook.channel_id
        connection.webhook_id = request.webhook.webhook_id
        connection.status = (
            github_pb2.CONNECTION_STATUS_ACTIVE if connection.target else github_pb2.CONNECTION_STATUS_WAITING_FOR_PING
        )
        connection.ClearField("pause_reason")
        await self._abort_if_the_answer_is_lost(context)
        return github_pb2.UpdateConnectionResponse(connection=connection)

    async def RotateSecret(
        self,
        request: github_pb2.RotateSecretRequest,
        context: grpc.aio.ServicerContext[github_pb2.RotateSecretRequest, Awaitable[github_pb2.RotateSecretResponse]],
    ) -> github_pb2.RotateSecretResponse:
        self.rotated.append(request)
        connection = await self._connection_of(request.guild_id, request.connection_id, context)
        return github_pb2.RotateSecretResponse(connection=connection, secret=self._new_secret())

    async def DeleteConnection(
        self,
        request: github_pb2.DeleteConnectionRequest,
        context: grpc.aio.ServicerContext[
            github_pb2.DeleteConnectionRequest, Awaitable[github_pb2.DeleteConnectionResponse]
        ],
    ) -> github_pb2.DeleteConnectionResponse:
        self.deleted.append(request)
        await self._abort_while_unavailable(context)
        connection = await self._connection_of(request.guild_id, request.connection_id, context)
        del self.connections[connection.id]
        await self._abort_if_the_answer_is_lost(context)
        return github_pb2.DeleteConnectionResponse(connection=connection)

    async def WatchConnectionProblems(
        self,
        request: github_pb2.WatchConnectionProblemsRequest,
        context: grpc.aio.ServicerContext[
            github_pb2.WatchConnectionProblemsRequest, AsyncIterator[github_pb2.WatchConnectionProblemsResponse]
        ],
    ) -> AsyncIterator[github_pb2.WatchConnectionProblemsResponse]:
        self.watched.append(request)
        stream: asyncio.Queue[ProblemItem] = asyncio.Queue()
        await self.streams.put(stream)
        try:
            while (item := await stream.get()) is not None:
                if isinstance(item, grpc.StatusCode):
                    await context.abort(item, "the watch broke")
                yield item
        finally:
            self.closed_streams += 1
            self._changed.set()

    async def ConfirmConnectionProblem(
        self,
        request: github_pb2.ConfirmConnectionProblemRequest,
        context: grpc.aio.ServicerContext[
            github_pb2.ConfirmConnectionProblemRequest, Awaitable[github_pb2.ConfirmConnectionProblemResponse]
        ],
    ) -> github_pb2.ConfirmConnectionProblemResponse:
        if self.failing_confirms:
            self.failing_confirms -= 1
            await context.abort(grpc.StatusCode.UNAVAILABLE, "the hub is gone")
        self.confirmed.append(request)
        self._changed.set()
        return github_pb2.ConfirmConnectionProblemResponse()

    async def _connection_of[Request, Response](
        self, guild_id: int, connection_id: str, context: grpc.aio.ServicerContext[Request, Response]
    ) -> github_pb2.Connection:
        connection = self.connections.get(connection_id)
        if connection is None or connection.guild_id != guild_id:
            await abort_with_reason(context, grpc.StatusCode.NOT_FOUND, "REASON_CONNECTION_NOT_FOUND")
            raise AssertionError("abort raises")
        return connection

    async def _abort_while_unavailable[Request, Response](
        self, context: grpc.aio.ServicerContext[Request, Response]
    ) -> None:
        if self.unavailable:
            await context.abort(grpc.StatusCode.UNAVAILABLE, "the hub is gone")

    async def _abort_if_the_answer_is_lost[Request, Response](
        self, context: grpc.aio.ServicerContext[Request, Response]
    ) -> None:
        if self.answer_lost:
            await context.abort(grpc.StatusCode.UNAVAILABLE, "the answer got lost")

    def _new_secret(self) -> str:
        self._secrets += 1
        return f"secret-{self._secrets}"


async def abort_with_reason[Request, Response](
    context: grpc.aio.ServicerContext[Request, Response], code: grpc.StatusCode, reason: str
) -> None:
    status = status_pb2.Status(code=code.value[0], message="refused")
    status.details.add().Pack(error_details_pb2.ErrorInfo(reason=reason, domain="hub.libre-bots"))
    await context.abort(code, "refused", trailing_metadata=(("grpc-status-details-bin", status.SerializeToString()),))


@asynccontextmanager
async def serving(
    guilds: FakeGuildService | None = None, github: FakeGitHubService | None = None
) -> AsyncGenerator[Hub]:
    server = grpc.aio.server()
    if guilds is not None:
        guilds_pb2_grpc.add_GuildServiceServicer_to_server(guilds, server)
    if github is not None:
        github_pb2_grpc.add_GitHubServiceServicer_to_server(github, server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
    try:
        yield Hub(
            channel=channel,
            version="test",
            guilds=GuildServiceStub(channel),
            privacy=PrivacyServiceStub(channel),
            stats=StatsServiceStub(channel),
        )
    finally:
        await channel.close()
        await server.stop(0)
