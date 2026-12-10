from __future__ import annotations

from collections.abc import Sequence

import hikari
import lightbulb
from librebots.kit import ApplicationEmojis, BotInfo, Catalog, CommandMentions
from librebots.tools.v1.github_pb2 import (
    CONNECTION_STATUS_ACTIVE,
    CONNECTION_STATUS_PAUSED,
    CONNECTION_STATUS_WAITING_FOR_PING,
    PROBLEM_KIND_WEBHOOK_GONE,
    Connection,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub
from risa import ui

from tools.ext.github.checks import invoker_sees
from tools.ext.github.group import github
from tools.ext.github.hub_calls import list_connections
from tools.ext.github.replies import TARGET_KINDS, escape_markdown, refusal, target_title, with_icon

__all__: list[str] = []

# Discord's limits for a message: characters of text, and components with the nested ones.
_TEXT_LIMIT = 4000
_COMPONENT_LIMIT = 40
# The container, the header, two separators, the line that counts the rest and the footer.
_COMPONENTS_AROUND_ROWS = 6
_STATUSES = {
    CONNECTION_STATUS_WAITING_FOR_PING: ("warning", "tools-github-status.waiting"),
    CONNECTION_STATUS_ACTIVE: ("success", "tools-github-status.active"),
    CONNECTION_STATUS_PAUSED: ("error", "tools-github-status.paused"),
}
_UNKNOWN_STATUS = (None, "tools-github-status.unknown")
_PAUSE_REASONS = {PROBLEM_KIND_WEBHOOK_GONE: "tools-github-status.webhook-gone"}


@github.register
class _List(
    lightbulb.SlashCommand,
    name="tools-cmd-github-list.name",
    description="tools-cmd-github-list.description",
    localize=True,
):
    @lightbulb.invoke
    async def show_connections(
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
            raise RuntimeError("/github list runs in servers only")
        await ctx.defer(ephemeral=True)
        locale = ctx.interaction.locale
        # Until Discord has sent the server, no connection could be shown, and an empty list would read as none.
        if bot.cache.get_guild(guild_id) is None:
            await ctx.respond(**ui.render(refusal(catalog, icons, locale, "tools-github-starting")), ephemeral=True)
            return
        visible = [
            connection
            for connection in await list_connections(connections, guild_id)
            if invoker_sees(bot, member, connection.channel_id)
        ]
        layout = _connections_overview(visible, catalog, icons, mentions, locale, info.accent_color)
        await ctx.respond(**ui.render(layout), ephemeral=True)


def _connections_overview(
    connections: Sequence[Connection],
    catalog: Catalog,
    icons: ApplicationEmojis,
    mentions: CommandMentions,
    locale: hikari.Locale | str,
    accent: int,
) -> ui.Container:
    add, channel, remove = (
        mentions.mention("github add"),
        mentions.mention("github channel"),
        mentions.mention("github remove"),
    )
    header = (
        f"# {catalog.text(locale, 'tools-github-list.title')}\n-# {catalog.text(locale, 'tools-github-list.subtitle')}"
    )
    if not connections:
        empty = catalog.text(locale, "tools-github-list.empty", add=add)
        return ui.Container(ui.TextDisplay(header), ui.Separator(), ui.TextDisplay(empty), accent_color=accent)

    # Paused connections come first, so that the ones to repair are shown before the others.
    ordered = sorted(connections, key=lambda connection: connection.status != CONNECTION_STATUS_PAUSED)
    rows: list[str] = []
    for connection in ordered:
        title = escape_markdown(target_title(catalog, locale, connection.target))
        kind = TARGET_KINDS.get(connection.target_kind, "other")
        where = catalog.text(locale, "tools-github-list.where", kind=kind, channel=f"<#{connection.channel_id}>")
        icon, key = _STATUSES.get(connection.status, _UNKNOWN_STATUS)
        reason = catalog.text(locale, _PAUSE_REASONS.get(connection.pause_reason, "tools-github-status.unknown-reason"))
        status = catalog.text(locale, key, reason=reason)
        if icon is not None:
            status = with_icon(icons.markup(icon), status)
        if connection.HasField("last_delivery_at"):
            time = f"<t:{connection.last_delivery_at.seconds}:R>"
            delivery = catalog.text(locale, "tools-github-list.last-delivery", time=time)
        else:
            delivery = catalog.text(locale, "tools-github-list.no-delivery")
        rows.append(f"### {title}\n{where} · {status}\n-# {delivery}")
    footer = f"-# {catalog.text(locale, 'tools-github-list.footer', add=add, channel=channel, remove=remove)}"

    # The header, the footer and the line that counts the rest, for the most it could count, come first.
    room = (
        _TEXT_LIMIT - len(header) - len(footer) - len(catalog.text(locale, "tools-github-list.more", count=len(rows)))
    )
    shown: list[str] = []
    for row in rows[: _COMPONENT_LIMIT - _COMPONENTS_AROUND_ROWS]:
        if len(row) > room:
            break
        shown.append(row)
        room -= len(row)
    children: list[ui.ContainerChild] = [ui.TextDisplay(header), ui.Separator()]
    children.extend(ui.TextDisplay(row) for row in shown)
    if (hidden := len(rows) - len(shown)) > 0:
        children.append(ui.TextDisplay(catalog.text(locale, "tools-github-list.more", count=hidden)))
    children.append(ui.Separator())
    children.append(ui.TextDisplay(footer))
    return ui.Container(*children, accent_color=accent)
