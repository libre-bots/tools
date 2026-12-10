from __future__ import annotations

import logging

import hikari
import lightbulb
from librebots.kit import (
    ApplicationEmojis,
    BotInfo,
    Catalog,
    CommandMentions,
    HubRequestError,
    HubUnavailableError,
    call_hub,
)
from librebots.tools.v1.github_pb2 import DeleteConnectionRequest
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub
from risa import ui

from tools.ext.github.choices import offer_connections
from tools.ext.github.group import HUB_TIMEOUT, github
from tools.ext.github.hub_calls import list_connections
from tools.ext.github.replies import connection_or_refusal, paused_hint, target_text, unknown_connection, with_icon

__all__: list[str] = []

_LOGGER = logging.getLogger(__name__)


@github.register
class _Remove(
    lightbulb.SlashCommand,
    name="tools-cmd-github-remove.name",
    description="tools-cmd-github-remove.description",
    localize=True,
):
    connection = lightbulb.string(
        "tools-cmd-github-connection.name",
        "tools-cmd-github-connection.description",
        localize=True,
        autocomplete=offer_connections,
    )

    @lightbulb.invoke
    async def remove_connection(
        self,
        ctx: lightbulb.Context,
        bot: hikari.GatewayBot = lightbulb.di.INJECTED,
        connections: GitHubServiceStub = lightbulb.di.INJECTED,
        catalog: Catalog = lightbulb.di.INJECTED,
        icons: ApplicationEmojis = lightbulb.di.INJECTED,
        mentions: CommandMentions = lightbulb.di.INJECTED,
        info: BotInfo = lightbulb.di.INJECTED,
    ) -> None:
        guild_id, member = ctx.guild_id, ctx.member
        if guild_id is None or member is None:
            raise RuntimeError("/github remove runs in servers only")
        await ctx.defer(ephemeral=True)
        locale = ctx.interaction.locale

        listed = await list_connections(connections, guild_id)
        hint = paused_hint(bot, member, listed, catalog, icons, mentions, locale)
        connection = await connection_or_refusal(
            bot, member, listed, self.connection, catalog, icons, mentions, locale, repairs=True
        )
        if isinstance(connection, ui.Container):
            await ctx.respond(**ui.render([*hint, connection]), ephemeral=True)
            return

        # From here on the connection is gone, so the hint leaves it out.
        others = [found for found in listed if found.id != connection.id]
        hint = paused_hint(bot, member, others, catalog, icons, mentions, locale)
        request = DeleteConnectionRequest(guild_id=guild_id, connection_id=connection.id)
        answer_lost = False
        try:
            deleted = await call_hub("DeleteConnection", connections.DeleteConnection(request, timeout=HUB_TIMEOUT))
            # A /github channel in between may have given the connection another webhook.
            connection = deleted.connection
        except HubUnavailableError:
            # The hub may have deleted the connection before its answer got lost.
            if any(found.id == connection.id for found in await list_connections(connections, guild_id)):
                raise
            answer_lost = True
        except HubRequestError as exc:
            if exc.reason != "REASON_CONNECTION_NOT_FOUND":
                raise
            layout = unknown_connection(catalog, icons, mentions, locale)
            await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
            return
        _LOGGER.info("Removed a GitHub connection from channel %s of guild %s", connection.channel_id, guild_id)

        webhook_left = False
        try:
            await bot.rest.delete_webhook(connection.webhook_id)
        except hikari.NotFoundError:
            _LOGGER.info("Webhook %s of guild %s was already gone", connection.webhook_id, guild_id)
        except hikari.HTTPError as exc:
            _LOGGER.warning(
                "Could not delete webhook %s in channel %s of a removed connection: %s",
                connection.webhook_id,
                connection.channel_id,
                type(exc).__name__,
            )
            webhook_left = True

        target = target_text(catalog, locale, connection.target, connection.target_kind)
        title = with_icon(icons.markup("success"), catalog.text(locale, "tools-github-removed.title"))
        channel = f"<#{connection.channel_id}>"
        lines = [
            f"### {title}",
            catalog.text(locale, "tools-github-removed", target=target, channel=channel),
            f"-# {catalog.text(locale, 'tools-github-removed.hint')}",
        ]
        if webhook_left:
            left = catalog.text(locale, "tools-github-removed.webhook-left", channel=channel)
            lines.append(f"-# {with_icon(icons.markup('warning'), left)}")
        elif answer_lost:
            # Without the hub's answer the webhook comes from the earlier list, which a move may have outdated.
            unconfirmed = catalog.text(locale, "tools-github-removed.cleanup-unconfirmed", channel=channel)
            lines.append(f"-# {with_icon(icons.markup('warning'), unconfirmed)}")
        layout = ui.Container(*(ui.TextDisplay(line) for line in lines), accent_color=info.accent_color)
        await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
