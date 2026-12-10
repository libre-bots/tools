from __future__ import annotations

import logging

import hikari
import lightbulb
from librebots.kit import ApplicationEmojis, BotInfo, Catalog, CommandMentions, HubRequestError, call_hub
from librebots.tools.v1.github_pb2 import CONNECTION_STATUS_WAITING_FOR_PING, RotateSecretRequest
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub
from risa import ui

from tools.ext.github.checks import Access, connection_access
from tools.ext.github.choices import offer_connections
from tools.ext.github.group import HUB_TIMEOUT, github
from tools.ext.github.hub_calls import list_connections
from tools.ext.github.replies import (
    connection_or_refusal,
    paused_hint,
    refusal,
    secret_block,
    setup_steps,
    target_text,
    unknown_connection,
    url_block,
    with_icon,
)

__all__: list[str] = []

_LOGGER = logging.getLogger(__name__)


@github.register
class _Secret(
    lightbulb.SlashCommand,
    name="tools-cmd-github-secret.name",
    description="tools-cmd-github-secret.description",
    localize=True,
):
    connection = lightbulb.string(
        "tools-cmd-github-connection.name",
        "tools-cmd-github-connection.description",
        localize=True,
        autocomplete=offer_connections,
    )

    @lightbulb.invoke
    async def rotate_secret(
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
            raise RuntimeError("/github secret runs in servers only")
        await ctx.defer(ephemeral=True)
        locale = ctx.interaction.locale
        listed = await list_connections(connections, guild_id)
        hint = paused_hint(bot, member, listed, catalog, icons, mentions, locale)
        chosen = await connection_or_refusal(
            bot, member, listed, self.connection, catalog, icons, mentions, locale, repairs=False
        )
        if isinstance(chosen, ui.Container):
            await ctx.respond(**ui.render([*hint, chosen]), ephemeral=True)
            return

        request = RotateSecretRequest(guild_id=guild_id, connection_id=chosen.id)
        try:
            rotated = await call_hub("RotateSecret", connections.RotateSecret(request, timeout=HUB_TIMEOUT))
        except HubRequestError as exc:
            if exc.reason != "REASON_CONNECTION_NOT_FOUND":
                raise
            layout = unknown_connection(catalog, icons, mentions, locale)
            await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
            return
        connection = rotated.connection
        try:
            access = await connection_access(bot, member, connection.channel_id)
        except Exception:
            _LOGGER.exception(
                "Could not check the member's access to a connection with a new secret in channel %s of guild %s",
                connection.channel_id,
                guild_id,
            )
            layout = refusal(
                catalog,
                icons,
                locale,
                "tools-github-secret-unchecked",
                channel=f"<#{connection.channel_id}>",
                command=mentions.mention("github secret"),
            )
            await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
            return
        # A /github channel in between may have moved the connection to a channel the member may not use.
        if access is not Access.GRANTED:
            _LOGGER.info(
                "Withheld the new secret of a connection that moved to channel %s of guild %s",
                connection.channel_id,
                guild_id,
            )
            layout = unknown_connection(catalog, icons, mentions, locale)
            await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
            return
        _LOGGER.info(
            "Replaced the secret of a GitHub connection in channel %s of guild %s", connection.channel_id, guild_id
        )

        target = target_text(catalog, locale, connection.target, connection.target_kind)
        title = with_icon(icons.markup("success"), catalog.text(locale, "tools-github-secret.title"))
        subtitle = catalog.text(
            locale, "tools-github-secret.subtitle", target=target, channel=f"<#{connection.channel_id}>"
        )
        # A connection still waiting for its ping may have no webhook in GitHub yet.
        if connection.status == CONNECTION_STATUS_WAITING_FOR_PING:
            next_steps = setup_steps(catalog, locale)
        else:
            next_steps = ui.TextDisplay(f"-# {catalog.text(locale, 'tools-github-secret.hint')}")
        layout = ui.Container(
            ui.TextDisplay(f"# {title}\n-# {subtitle}"),
            ui.Separator(),
            url_block(connection.url, catalog, locale),
            secret_block(rotated.secret, catalog, icons, locale),
            next_steps,
            accent_color=info.accent_color,
        )
        await ctx.respond(**ui.render([*hint, layout]), ephemeral=True)
