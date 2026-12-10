from __future__ import annotations

import logging

import hikari
from librebots.kit import HubError, HubUnavailableError
from librebots.tools.v1.github_pb2 import Connection, Webhook
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools.app import ASSETS
from tools.ext.github.hub_calls import list_connections

__all__ = ["MAXIMUM_WEBHOOKS_REACHED", "create_webhook", "delete_new_webhook_unless_the_hub_holds_it"]

_WEBHOOK_NAME = "LibreTools"
MAXIMUM_WEBHOOKS_REACHED = 30007

_LOGGER = logging.getLogger(__name__)


async def create_webhook(rest: hikari.api.RESTClient, channel_id: hikari.Snowflake) -> Webhook:
    """Create the webhook the hub posts through in the channel, named after the bot and with its logo.

    Raises `hikari.BadRequestError` with the code `MAXIMUM_WEBHOOKS_REACHED` when the channel has no room for another.
    """
    created = await rest.create_webhook(channel_id, _WEBHOOK_NAME, avatar=ASSETS / "avatar.png")
    if created.token is None:
        raise RuntimeError(f"Discord created webhook {created.id} without a token")
    return Webhook(channel_id=channel_id, webhook_id=created.id, token=created.token)


async def delete_new_webhook_unless_the_hub_holds_it(
    rest: hikari.api.RESTClient, connections: GitHubServiceStub, guild_id: int, webhook: Webhook, error: Exception
) -> Connection | None:
    """After a hub call with a new webhook failed with `error`, delete the webhook, or return the connection holding it.

    A hub that timed out or went away may have taken the webhook all the same, so the guild's connections are asked
    first; when that fails too, the webhook stays, since a connection pointing at a deleted webhook would be worse. A
    failed deletion is only logged.
    """
    if isinstance(error, HubUnavailableError):
        try:
            listed = await list_connections(connections, guild_id)
        except HubError:
            _LOGGER.warning(
                "Keeping webhook %s in channel %s of guild %s, since the hub cannot say whether it holds it",
                webhook.webhook_id,
                webhook.channel_id,
                guild_id,
            )
            return None
        holder = next((connection for connection in listed if connection.webhook_id == webhook.webhook_id), None)
        if holder is not None:
            return holder
    try:
        await rest.delete_webhook(webhook.webhook_id)
    except hikari.HTTPError as exc:
        _LOGGER.warning(
            "Could not delete webhook %s in channel %s again: %s",
            webhook.webhook_id,
            webhook.channel_id,
            type(exc).__name__,
        )
    return None
