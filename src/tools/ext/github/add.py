from __future__ import annotations

import logging

import hikari
import lightbulb
from librebots.kit import (
    ApplicationEmojis,
    BotInfo,
    Catalog,
    CommandMentions,
    GuildReporter,
    HubRequestError,
    call_hub,
)
from librebots.tools.v1.github_pb2 import CreateConnectionRequest, RotateSecretRequest
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub
from risa import ui

from tools.ext.github.checks import missing_invoker_permissions, missing_webhook_permissions
from tools.ext.github.group import HUB_TIMEOUT, github
from tools.ext.github.hub_calls import list_connections
from tools.ext.github.replies import (
    invoker_refusal,
    paused_hint,
    permissions_refusal,
    secret_block,
    setup_steps,
    url_block,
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
class _Add(
    lightbulb.SlashCommand,
    name="tools-cmd-github-add.name",
    description="tools-cmd-github-add.description",
    localize=True,
):
    channel = lightbulb.channel(
        "tools-cmd-github-add-channel.name",
        "tools-cmd-github-add-channel.description",
        localize=True,
        channel_types=[hikari.ChannelType.GUILD_TEXT, hikari.ChannelType.GUILD_NEWS],
    )

    @lightbulb.invoke
    async def connect_github(
        self,
        ctx: lightbulb.Context,
        bot: hikari.GatewayBot = lightbulb.di.INJECTED,
        connections: GitHubServiceStub = lightbulb.di.INJECTED,
        reporter: GuildReporter = lightbulb.di.INJECTED,
        catalog: Catalog = lightbulb.di.INJECTED,
        icons: ApplicationEmojis = lightbulb.di.INJECTED,
        mentions: CommandMentions = lightbulb.di.INJECTED,
        info: BotInfo = lightbulb.di.INJECTED,
    ) -> None:
        guild_id, member = ctx.guild_id, ctx.member
        if guild_id is None or member is None:
            raise RuntimeError("/github add runs in servers only")
        # Discord fails a command that gets no answer within three seconds, and the hub may take longer.
        await ctx.defer(ephemeral=True)
        locale = ctx.interaction.locale
        channel_id = self.channel.id
        # An unreachable hub ends the command here, before there is a webhook to clean up.
        listed = await list_connections(connections, guild_id)
        hint = paused_hint(bot, member, listed, catalog, icons, mentions, locale)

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
        request = CreateConnectionRequest(guild_id=guild_id, webhook=webhook)
        try:
            try:
                created = await call_hub("CreateConnection", connections.CreateConnection(request, timeout=HUB_TIMEOUT))
            except HubRequestError as exc:
                # A guild the bot joined while the hub was down stays unknown to the hub until the next sync.
                guild = bot.cache.get_guild(guild_id)
                if exc.reason != "REASON_GUILD_NOT_REGISTERED" or guild is None:
                    raise
                _LOGGER.info("Reporting guild %s to the hub again, because the hub did not know it", guild_id)
                await reporter.joined(
                    guild_id, preferred_locale=str(guild.preferred_locale), member_count=guild.member_count
                )
                created = await call_hub("CreateConnection", connections.CreateConnection(request, timeout=HUB_TIMEOUT))
            connection, secret = created.connection, created.secret
        except Exception as exc:
            holder = await delete_new_webhook_unless_the_hub_holds_it(bot.rest, connections, guild_id, webhook, exc)
            if holder is None:
                raise
            # The hub created the connection but its answer with the secret got lost, so it needs a new one.
            rotation = RotateSecretRequest(guild_id=guild_id, connection_id=holder.id)
            rotated = await call_hub("RotateSecret", connections.RotateSecret(rotation, timeout=HUB_TIMEOUT))
            connection, secret = rotated.connection, rotated.secret
        _LOGGER.info("Connected GitHub to channel %s of guild %s", channel_id, guild_id)

        title = catalog.text(locale, "tools-github-added.title", channel=f"<#{channel_id}>")
        layout = ui.Container(
            ui.TextDisplay(
                f"# {with_icon(icons.markup('success'), title)}\n"
                f"-# {catalog.text(locale, 'tools-github-added.subtitle')}"
            ),
            ui.Separator(),
            url_block(connection.url, catalog, locale),
            secret_block(secret, catalog, icons, locale),
            ui.Separator(),
            setup_steps(catalog, locale),
            ui.TextDisplay(
                f"-# {catalog.text(locale, 'tools-github-added.ping', list=mentions.mention('github list'))}"
            ),
            accent_color=info.accent_color,
        )
        await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
