from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence

import hikari

__all__ = [
    "WEBHOOK_PERMISSIONS",
    "Access",
    "connection_access",
    "invoker_sees",
    "missing_invoker_permissions",
    "missing_webhook_permissions",
    "permissions_in",
]

WEBHOOK_PERMISSIONS = {
    hikari.Permissions.MANAGE_WEBHOOKS: "tools-permission-manage-webhooks",
    hikari.Permissions.VIEW_CHANNEL: "tools-permission-view-channel",
    hikari.Permissions.SEND_MESSAGES: "tools-permission-send-messages",
}


async def missing_webhook_permissions(
    bot: hikari.GatewayBot, guild_id: hikari.Snowflake, channel_id: hikari.Snowflake
) -> list[hikari.Permissions]:
    """The permissions the bot lacks in the channel to post GitHub's events there, from the cache or else from REST."""
    me = bot.get_me()
    if me is None:
        raise RuntimeError("the bot has no user of its own before it connects")
    roles: Mapping[hikari.Snowflake, hikari.Role] = bot.cache.get_roles_view_for_guild(guild_id)
    if guild_id not in roles:
        # Right after the start the guild may not have arrived from the gateway yet.
        roles = {role.id: role for role in await bot.rest.fetch_roles(guild_id)}
    channel = bot.cache.get_guild_channel(channel_id)
    if channel is None:
        try:
            fetched = await bot.rest.fetch_channel(channel_id)
        except hikari.NotFoundError, hikari.ForbiddenError:
            fetched = None
        # A channel Discord does not show the bot was deleted or is hidden from it, so it can set up nothing there.
        if not isinstance(fetched, hikari.PermissibleGuildChannel):
            return list(WEBHOOK_PERMISSIONS)
        channel = fetched
    member = bot.cache.get_member(guild_id, me) or await bot.rest.fetch_member(guild_id, me)
    granted = permissions_in(channel, roles, guild_id, me.id, member.role_ids)
    return [permission for permission in WEBHOOK_PERMISSIONS if permission not in granted]


class Access(enum.Enum):
    """What the member who runs a command may do with a connection, by the connection's channel."""

    HIDDEN = enum.auto()
    """The connection reads as unknown to the member."""
    NO_WEBHOOKS = enum.auto()
    """The member views the channel but may not manage its webhooks."""
    CHANNEL_GONE = enum.auto()
    """The channel was deleted, and the member may manage webhooks in the whole server."""
    GRANTED = enum.auto()
    """The member views the channel and may manage its webhooks."""


async def connection_access(bot: hikari.GatewayBot, member: hikari.InteractionMember, channel_id: int) -> Access:
    """The member's access to a connection posting in the channel, from the cache or else from Discord."""
    channel = bot.cache.get_guild_channel(channel_id)
    roles: Mapping[hikari.Snowflake, hikari.Role] = bot.cache.get_roles_view_for_guild(member.guild_id)
    if channel is None and bot.cache.get_guild(member.guild_id) is None:
        # Right after the start the guild may not have arrived from the gateway, so only Discord knows the channel.
        try:
            fetched = await bot.rest.fetch_channel(channel_id)
        except hikari.NotFoundError:
            fetched = None
        except hikari.ForbiddenError:
            return Access.HIDDEN
        if fetched is not None and not isinstance(fetched, hikari.PermissibleGuildChannel):
            return Access.HIDDEN
        channel = fetched
        roles = {role.id: role for role in await bot.rest.fetch_roles(member.guild_id)}
    return _access_to(channel, roles, member)


def invoker_sees(bot: hikari.GatewayBot, member: hikari.InteractionMember, channel_id: int) -> bool:
    """Whether a connection posting in the channel shows to the member in a list, a choice or a hint.

    Until the guild has arrived from the gateway nothing shows, since a channel missing from the cache only means
    deleted once the guild is there.
    """
    if bot.cache.get_guild(member.guild_id) is None:
        return False
    roles = bot.cache.get_roles_view_for_guild(member.guild_id)
    return _access_to(bot.cache.get_guild_channel(channel_id), roles, member) is not Access.HIDDEN


def missing_invoker_permissions(chosen: hikari.PartialChannel) -> list[hikari.Permissions]:
    """The permissions to set up a webhook that the member lacks in a channel chosen in a command option: View Channel
    and Manage Webhooks, as Discord resolved them; none for an administrator."""
    if not isinstance(chosen, hikari.InteractionChannel):
        return [hikari.Permissions.VIEW_CHANNEL, hikari.Permissions.MANAGE_WEBHOOKS]
    if hikari.Permissions.ADMINISTRATOR in chosen.permissions:
        return []
    needed = [hikari.Permissions.VIEW_CHANNEL, hikari.Permissions.MANAGE_WEBHOOKS]
    return [permission for permission in needed if permission not in chosen.permissions]


def permissions_in(
    channel: hikari.PermissibleGuildChannel | None,
    roles: Mapping[hikari.Snowflake, hikari.Role],
    guild_id: hikari.Snowflake,
    user_id: hikari.Snowflake,
    role_ids: Sequence[hikari.Snowflake],
) -> hikari.Permissions:
    """What a member with these roles may do in the channel, or in the whole guild for `None`, as Discord works it out;
    it does not know the owner."""
    own_roles = [role_id for role_id in role_ids if role_id != guild_id]
    granted = roles[guild_id].permissions if guild_id in roles else hikari.Permissions.NONE
    for role_id in own_roles:
        if role_id in roles:
            granted |= roles[role_id].permissions
    if hikari.Permissions.ADMINISTRATOR in granted:
        return hikari.Permissions.all_permissions()
    if channel is None:
        return granted

    overwrites = channel.permission_overwrites
    if (everyone := overwrites.get(guild_id)) is not None:
        granted = (granted & ~everyone.deny) | everyone.allow
    allow = deny = hikari.Permissions.NONE
    for role_id in own_roles:
        if (overwrite := overwrites.get(role_id)) is not None:
            allow |= overwrite.allow
            deny |= overwrite.deny
    granted = (granted & ~deny) | allow
    if (own := overwrites.get(user_id)) is not None:
        granted = (granted & ~own.deny) | own.allow
    return granted


def _access_to(
    channel: hikari.PermissibleGuildChannel | None,
    roles: Mapping[hikari.Snowflake, hikari.Role],
    member: hikari.InteractionMember,
) -> Access:
    """The member's access to a connection posting in `channel`, `None` for a deleted one.

    Administrator passes everywhere. A deleted channel takes Manage Webhooks from the member's roles, since a repair can
    send its feed anywhere.
    """
    administrator = hikari.Permissions.ADMINISTRATOR in member.permissions
    if channel is None:
        guild_wide = permissions_in(None, roles, member.guild_id, member.id, member.role_ids)
        if administrator or hikari.Permissions.MANAGE_WEBHOOKS in guild_wide:
            return Access.CHANNEL_GONE
        return Access.HIDDEN
    if administrator:
        return Access.GRANTED
    granted = permissions_in(channel, roles, member.guild_id, member.id, member.role_ids)
    if hikari.Permissions.VIEW_CHANNEL not in granted:
        return Access.HIDDEN
    if hikari.Permissions.MANAGE_WEBHOOKS not in granted:
        return Access.NO_WEBHOOKS
    return Access.GRANTED
