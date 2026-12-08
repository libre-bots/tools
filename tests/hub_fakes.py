from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator, Awaitable
from contextlib import asynccontextmanager

import grpc
import grpc.aio
from librebots.hub.v1 import guilds_pb2, guilds_pb2_grpc
from librebots.hub.v1.guilds_pb2_grpc import GuildServiceStub
from librebots.hub.v1.privacy_pb2_grpc import PrivacyServiceStub
from librebots.hub.v1.stats_pb2_grpc import StatsServiceStub
from librebots.kit import Hub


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


@asynccontextmanager
async def serving(guilds: FakeGuildService) -> AsyncGenerator[Hub]:
    server = grpc.aio.server()
    guilds_pb2_grpc.add_GuildServiceServicer_to_server(guilds, server)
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
