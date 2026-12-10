from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence

import hikari
from librebots.kit import ApplicationEmojis, Catalog, CommandMentions
from librebots.tools.v1.github_pb2 import (
    CONNECTION_STATUS_PAUSED,
    PROBLEM_KIND_WEBHOOK_GONE,
    TARGET_KIND_ORGANIZATION,
    TARGET_KIND_REPOSITORY,
    TARGET_KIND_UNSPECIFIED,
    Connection,
    TargetKind,
)
from risa import ui

from tools.ext.github.checks import WEBHOOK_PERMISSIONS, Access, connection_access, invoker_sees

__all__ = [
    "TARGET_KINDS",
    "choice_value",
    "connection_or_refusal",
    "escape_markdown",
    "invoker_refusal",
    "is_github_name",
    "paused_hint",
    "permissions_refusal",
    "refusal",
    "secret_block",
    "setup_steps",
    "target_text",
    "target_title",
    "unknown_connection",
    "url_block",
    "webhook_limit_refusal",
    "with_icon",
]

_RED = 0xE24B4A
# GitHub's limits for a user or organisation login (managed users' logins add `_`) and for a repository name.
_GITHUB_NAME = re.compile(r"[A-Za-z0-9_-]{1,39}(/[A-Za-z0-9._-]{1,100})?")
_MARKDOWN = re.compile(r"([\\*_~`|>])")
_PAUSED_LINES = 3
TARGET_KINDS = {TARGET_KIND_REPOSITORY: "repository", TARGET_KIND_ORGANIZATION: "organization"}


def refusal(
    catalog: Catalog, icons: ApplicationEmojis, locale: hikari.Locale | str, key: str, **args: str | int
) -> ui.Container:
    """A red reply from `key`: its title behind the error emoji, its text, and its `hint` in small print."""
    title = with_icon(icons.markup("error"), catalog.text(locale, f"{key}.title"))
    lines = [f"### {title}", catalog.text(locale, key, **args), f"-# {catalog.text(locale, f'{key}.hint', **args)}"]
    return ui.Container(*(ui.TextDisplay(line) for line in lines), accent_color=_RED)


def paused_hint(
    bot: hikari.GatewayBot,
    member: hikari.InteractionMember,
    connections: Sequence[Connection],
    catalog: Catalog,
    icons: ApplicationEmojis,
    mentions: CommandMentions,
    locale: hikari.Locale | str,
) -> list[ui.Container]:
    """A short red hint about the guild's paused connections, to put above a reply; none when no connection is paused.

    Only connections whose channel the member may view count. Up to three connections get a line each that
    says whether their channel or their webhook was deleted; more are only counted.
    """
    paused = [
        connection
        for connection in connections
        if connection.status == CONNECTION_STATUS_PAUSED and invoker_sees(bot, member, connection.channel_id)
    ]
    if not paused:
        return []
    lines: list[str] = []
    if len(paused) > _PAUSED_LINES:
        lines.append(
            catalog.text(locale, "tools-github-paused.many", count=len(paused), list=mentions.mention("github list"))
        )
    else:
        command = mentions.mention("github channel")
        for connection in paused:
            if is_github_name(connection.target):
                target = f"**{escape_markdown(connection.target)}**"
            elif connection.target:
                target = catalog.text(locale, "tools-github-paused.unusual")
            else:
                target = catalog.text(locale, "tools-github-paused.unnamed")
            if connection.pause_reason != PROBLEM_KIND_WEBHOOK_GONE:
                key = "tools-github-paused.other"
            # A channel missing from the cache was deleted, or is hidden from the bot, which cannot tell the two apart.
            elif bot.cache.get_guild_channel(connection.channel_id) is None:
                key = "tools-github-paused.channel"
            else:
                key = "tools-github-paused.webhook"
            lines.append(catalog.text(locale, key, target=target, command=command))
    icon = icons.markup("error")
    return [ui.Container(ui.TextDisplay("\n".join(with_icon(icon, line) for line in lines)), accent_color=_RED)]


def choice_value(connection_id: str) -> str:
    """What the connection option sends for a connection; the id itself is the path of the payload URL."""
    return hashlib.sha256(connection_id.encode()).hexdigest()[:16]


async def connection_or_refusal(
    bot: hikari.GatewayBot,
    member: hikari.InteractionMember,
    connections: Sequence[Connection],
    chosen: str,
    catalog: Catalog,
    icons: ApplicationEmojis,
    mentions: CommandMentions,
    locale: hikari.Locale | str,
    *,
    repairs: bool,
) -> Connection | ui.Container:
    """The connection the member chose, by its `choice_value`, when they may change it, else the red reply that says why
    not.

    A connection the guild does not have and one the member may not see read the same; a member who can view the
    channel also needs Manage Webhooks there. A connection whose channel was deleted is only there to repair or
    remove, so it passes only for a command that `repairs`.
    """
    connection = next((found for found in connections if choice_value(found.id) == chosen), None)
    if connection is None and bot.cache.get_guild(member.guild_id) is None:
        # Until Discord has sent the server, the option offers nothing, so a missing choice says little.
        return refusal(catalog, icons, locale, "tools-github-starting")
    if connection is None:
        return unknown_connection(catalog, icons, mentions, locale)
    match await connection_access(bot, member, connection.channel_id):
        case Access.HIDDEN:
            return unknown_connection(catalog, icons, mentions, locale)
        case Access.NO_WEBHOOKS:
            return invoker_refusal(connection.channel_id, [hikari.Permissions.MANAGE_WEBHOOKS], catalog, icons, locale)
        case Access.CHANNEL_GONE if not repairs:
            target = target_text(catalog, locale, connection.target, connection.target_kind)
            return refusal(
                catalog,
                icons,
                locale,
                "tools-github-secret-gone",
                target=target,
                command=mentions.mention("github channel"),
            )
        case Access.CHANNEL_GONE | Access.GRANTED:
            return connection


def invoker_refusal(
    channel_id: int,
    missing: Sequence[hikari.Permissions],
    catalog: Catalog,
    icons: ApplicationEmojis,
    locale: hikari.Locale | str,
) -> ui.Container:
    """The red reply for a member who lacks the `missing` permissions in the channel."""
    names = ", ".join(catalog.text(locale, WEBHOOK_PERMISSIONS[permission]) for permission in missing)
    return refusal(
        catalog,
        icons,
        locale,
        "tools-github-your-permission",
        channel=f"<#{channel_id}>",
        count=len(missing),
        permissions=names,
    )


def permissions_refusal(
    channel_id: int,
    missing: Sequence[hikari.Permissions],
    catalog: Catalog,
    icons: ApplicationEmojis,
    locale: hikari.Locale | str,
) -> ui.Container:
    names = ", ".join(catalog.text(locale, WEBHOOK_PERMISSIONS[permission]) for permission in missing)
    return refusal(catalog, icons, locale, "tools-github-permissions", channel=f"<#{channel_id}>", permissions=names)


def unknown_connection(
    catalog: Catalog, icons: ApplicationEmojis, mentions: CommandMentions, locale: hikari.Locale | str
) -> ui.Container:
    return refusal(catalog, icons, locale, "tools-github-unknown", list=mentions.mention("github list"))


def webhook_limit_refusal(
    channel_id: int, catalog: Catalog, icons: ApplicationEmojis, locale: hikari.Locale | str
) -> ui.Container:
    return refusal(catalog, icons, locale, "tools-github-webhook-limit", channel=f"<#{channel_id}>")


def target_text(
    catalog: Catalog,
    locale: hikari.Locale | str,
    target: str,
    kind: TargetKind.ValueType = TARGET_KIND_UNSPECIFIED,
) -> str:
    """What a connection relays, for a sentence: the repository or organisation when its name looks like GitHub's,
    else that the connection waits or has an unusual name."""
    if not target:
        named = "waiting"
    elif not is_github_name(target):
        named = "unusual"
    else:
        named = TARGET_KINDS.get(kind, "named")
    return catalog.text(locale, "tools-github-target", kind=named, target=escape_markdown(target))


def target_title(catalog: Catalog, locale: hikari.Locale | str, target: str) -> str:
    """A connection's name on its own: the repository or organisation when its name looks like GitHub's, else a label.

    The name is not escaped, since autocomplete shows plain text; escape it with `escape_markdown` for a message.
    """
    if is_github_name(target):
        return target
    return catalog.text(locale, "tools-github-list.unusual" if target else "tools-github-list.waiting")


def is_github_name(target: str) -> bool:
    """Whether the target looks like a GitHub login or `login/repository`; GitHub's ping can be forged with any name."""
    return _GITHUB_NAME.fullmatch(target) is not None


def escape_markdown(text: str) -> str:
    return _MARKDOWN.sub(r"\\\1", text)


def setup_steps(catalog: Catalog, locale: hikari.Locale | str) -> ui.TextDisplay:
    """The three steps that add the webhook in GitHub, with its content type."""
    steps = [
        catalog.text(locale, "tools-github-added.step-open"),
        catalog.text(locale, "tools-github-added.step-paste"),
        catalog.text(locale, "tools-github-added.step-events"),
    ]
    return ui.TextDisplay(
        f"### {catalog.text(locale, 'tools-github-added.steps')}\n"
        + "\n".join(f"{number}. {step}" for number, step in enumerate(steps, start=1))
    )


def url_block(url: str, catalog: Catalog, locale: hikari.Locale | str) -> ui.TextDisplay:
    return ui.TextDisplay(f"### {catalog.text(locale, 'tools-github-added.url')}\n```\n{url}\n```")


def secret_block(
    secret: str, catalog: Catalog, icons: ApplicationEmojis, locale: hikari.Locale | str
) -> ui.TextDisplay:
    label = catalog.text(locale, "tools-github-added.secret")
    once = with_icon(icons.markup("warning"), f"**{catalog.text(locale, 'tools-github-secret-once')}**")
    return ui.TextDisplay(f"### {label}\n```\n{secret}\n```\n{once}")


def with_icon(icon: str, text: str) -> str:
    """`text` behind the emoji markup `icon`, or `text` alone when the bot has no such emoji."""
    return f"{icon} {text}" if icon else text
