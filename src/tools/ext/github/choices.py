from __future__ import annotations

import logging

import hikari
import lightbulb
from librebots.kit import Catalog, HubError
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools.ext.github.checks import invoker_sees
from tools.ext.github.hub_calls import list_connections
from tools.ext.github.replies import choice_value, target_title

__all__ = ["offer_connections"]

_LOGGER = logging.getLogger(__name__)
_MAX_CHOICES = 25
_MAX_NAME = 100
# Discord drops an answer to autocomplete after three seconds.
_HUB_TIMEOUT = 2


async def offer_connections(
    ctx: lightbulb.AutocompleteContext[str],
    bot: hikari.GatewayBot = lightbulb.di.INJECTED,
    connections: GitHubServiceStub = lightbulb.di.INJECTED,
    catalog: Catalog = lightbulb.di.INJECTED,
) -> None:
    """Offer the guild's connections whose target or channel holds what the member typed.

    Leaves out connections in channels the member cannot view, names a channel the cache lacks by its id, and offers
    nothing when the hub fails.
    """
    guild_id = ctx.interaction.guild_id
    member = ctx.interaction.member
    if guild_id is None or member is None:
        await ctx.respond([])
        return
    try:
        listed = await list_connections(connections, guild_id, timeout=_HUB_TIMEOUT)
    except HubError as exc:
        _LOGGER.warning("Offering guild %s no connections, because listing them failed: %s", guild_id, exc)
        await ctx.respond([])
        return
    locale = ctx.interaction.locale
    typed = str(ctx.focused.value).casefold()
    choices: list[tuple[str, str]] = []
    for connection in listed:
        if not invoker_sees(bot, member, connection.channel_id):
            continue
        target = target_title(catalog, locale, connection.target)
        channel = bot.cache.get_guild_channel(connection.channel_id)
        where = f"#{channel.name}" if channel is not None and channel.name else str(connection.channel_id)
        name = catalog.text(locale, "tools-github-choice", target=target, channel=where)
        if typed in name.casefold():
            choices.append((name[:_MAX_NAME], choice_value(connection.id)))
    await ctx.respond(choices[:_MAX_CHOICES])
