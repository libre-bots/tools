"""Adds `/github` for members who may manage the server: `add`, `list`, `channel`, `remove` and `secret`.

Needs `hikari.GatewayBot`, `GitHubServiceStub`, `GuildReporter`, `CommandMentions`, `BotInfo`, the bot's
`ApplicationEmojis` and a `Catalog` with kit's and the bot's texts in lightbulb's dependency injection.
"""

from __future__ import annotations

import lightbulb

# Importing a command module adds its subcommand to the group.
from tools.ext.github import add as add
from tools.ext.github import channel as channel
from tools.ext.github import listing as listing
from tools.ext.github import remove as remove
from tools.ext.github import secret as secret
from tools.ext.github.group import github

__all__ = ["loader"]

loader = lightbulb.Loader()
loader.command(github)
