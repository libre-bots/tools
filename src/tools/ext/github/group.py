from __future__ import annotations

import hikari
import lightbulb

__all__ = ["HUB_TIMEOUT", "github"]

HUB_TIMEOUT = 10

github = lightbulb.Group(
    "tools-cmd-github.name",
    "tools-cmd-github.description",
    localize=True,
    contexts=[hikari.ApplicationContextType.GUILD],
    default_member_permissions=hikari.Permissions.MANAGE_GUILD,
)
