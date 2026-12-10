from __future__ import annotations

import logging

import hikari
import lightbulb
from google.protobuf.field_mask_pb2 import FieldMask
from librebots.kit import ApplicationEmojis, BotInfo, Catalog, CommandMentions, HubRequestError, call_hub
from librebots.tools.v1.github_pb2 import UpdateConnectionRequest
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub
from risa import ui

from tools.ext.github.checks import missing_invoker_permissions, missing_webhook_permissions
from tools.ext.github.choices import offer_connections
from tools.ext.github.group import HUB_TIMEOUT, github
from tools.ext.github.hub_calls import list_connections
from tools.ext.github.replies import (
    connection_or_refusal,
    invoker_refusal,
    paused_hint,
    permissions_refusal,
    target_text,
    unknown_connection,
    webhook_limit_refusal,
    with_icon,
)
from tools.ext.github.webhooks import (
    MAXIMUM_WEBHOOKS_REACHED,
    create_webhook,
    delete_new_webhook_unless_the_hub_holds_it,
)

__all__: list[str] = []

_LOGGER = logging.getLogger(__name__)


@github.register
class _Channel(
    lightbulb.SlashCommand,
    name="tools-cmd-github-channel.name",
    description="tools-cmd-github-channel.description",
    localize=True,
):
    connection = lightbulb.string(
        "tools-cmd-github-connection.name",
        "tools-cmd-github-connection.description",
        localize=True,
        autocomplete=offer_connections,
    )
    channel = lightbulb.channel(
        "tools-cmd-github-channel-channel.name",
        "tools-cmd-github-channel-channel.description",
        localize=True,
        channel_types=[hikari.ChannelType.GUILD_TEXT, hikari.ChannelType.GUILD_NEWS],
    )

    @lightbulb.invoke
    async def set_channel(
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
            raise RuntimeError("/github channel runs in servers only")
        await ctx.defer(ephemeral=True)
        locale = ctx.interaction.locale
        channel_id = self.channel.id

        listed = await list_connections(connections, guild_id)
        hint = paused_hint(bot, member, listed, catalog, icons, mentions, locale)
        connection = await connection_or_refusal(
            bot, member, listed, self.connection, catalog, icons, mentions, locale, repairs=True
        )
        if isinstance(connection, ui.Container):
            await ctx.respond(**ui.render([*hint, connection]), ephemeral=True)
            return
        if lacking := missing_invoker_permissions(self.channel):
            layout = invoker_refusal(channel_id, lacking, catalog, icons, locale)
            await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
            return
        missing = await missing_webhook_permissions(bot, guild_id, channel_id)
        if missing:
            layout = permissions_refusal(channel_id, missing, catalog, icons, locale)
            await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
            return

        try:
            webhook = await create_webhook(bot.rest, channel_id)
        except hikari.BadRequestError as exc:
            if exc.code != MAXIMUM_WEBHOOKS_REACHED:
                raise
            _LOGGER.info("Channel %s of guild %s has no room for another webhook", channel_id, guild_id)
            layout = webhook_limit_refusal(channel_id, catalog, icons, locale)
            await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
            return
        request = UpdateConnectionRequest(
            guild_id=guild_id, connection_id=connection.id, webhook=webhook, update_mask=FieldMask(paths=["webhook"])
        )
        # From here on the connection is repaired or gone, so the hint leaves it out.
        others = [found for found in listed if found.id != connection.id]
        hint = paused_hint(bot, member, others, catalog, icons, mentions, locale)
        try:
            moved = (
                await call_hub("UpdateConnection", connections.UpdateConnection(request, timeout=HUB_TIMEOUT))
            ).connection
        except Exception as exc:
            holder = await delete_new_webhook_unless_the_hub_holds_it(bot.rest, connections, guild_id, webhook, exc)
            if holder is not None:
                moved = holder
            elif isinstance(exc, HubRequestError) and exc.reason == "REASON_CONNECTION_NOT_FOUND":
                layout = unknown_connection(catalog, icons, mentions, locale)
                await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
                return
            else:
                raise
        _LOGGER.info(
            "Gave a GitHub connection of guild %s webhook %s in channel %s; it had webhook %s in channel %s",
            guild_id,
            webhook.webhook_id,
            channel_id,
            connection.webhook_id,
            connection.channel_id,
        )

        old_webhook_left = False
        try:
            await bot.rest.delete_webhook(connection.webhook_id)
        except hikari.NotFoundError:
            _LOGGER.info("Webhook %s of guild %s was already gone", connection.webhook_id, guild_id)
        except hikari.HTTPError as exc:
            _LOGGER.warning(
                "Could not delete the old webhook %s in channel %s: %s",
                connection.webhook_id,
                connection.channel_id,
                type(exc).__name__,
            )
            old_webhook_left = True

        target = target_text(catalog, locale, moved.target, moved.target_kind)
        title = with_icon(icons.markup("success"), catalog.text(locale, "tools-github-channel-set.title"))
        lines = [
            f"### {title}",
            catalog.text(locale, "tools-github-channel-set", target=target, channel=f"<#{channel_id}>"),
            f"-# {catalog.text(locale, 'tools-github-channel-set.hint')}",
        ]
        if channel_id != connection.channel_id:
            moved_secret = catalog.text(
                locale,
                "tools-github-channel-set.secret-moves",
                channel=f"<#{channel_id}>",
                command=mentions.mention("github secret"),
            )
            lines.append(f"-# {with_icon(icons.markup('warning'), moved_secret)}")
        if old_webhook_left:
            left = catalog.text(locale, "tools-github-channel-set.old-webhook", channel=f"<#{connection.channel_id}>")
            lines.append(f"-# {with_icon(icons.markup('warning'), left)}")
        layout = ui.Container(*(ui.TextDisplay(line) for line in lines), accent_color=info.accent_color)
        await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
