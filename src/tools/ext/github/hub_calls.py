from __future__ import annotations

from collections.abc import Sequence

from librebots.kit import call_hub
from librebots.tools.v1.github_pb2 import Connection, ListConnectionsRequest
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools.ext.github.group import HUB_TIMEOUT

__all__ = ["list_connections"]


async def list_connections(
    connections: GitHubServiceStub, guild_id: int, *, timeout: float = HUB_TIMEOUT
) -> Sequence[Connection]:
    """The guild's connections, oldest first. Raises `HubError` when the hub fails or takes longer than `timeout`."""
    request = ListConnectionsRequest(guild_id=guild_id)
    listed = await call_hub("ListConnections", connections.ListConnections(request, timeout=timeout))
    return listed.connections
