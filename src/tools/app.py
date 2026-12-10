from __future__ import annotations

from pathlib import Path

import hikari
import lightbulb
import risa
from librebots.kit import LOCALES, Catalog, Config

ASSETS = Path(__file__).parent / "assets"
EMOJIS = ASSETS / "emojis"
EXTENSIONS = (
    "librebots.kit.ext.errors",
    "librebots.kit.ext.guilds",
    "librebots.kit.ext.info",
    "librebots.kit.ext.mentions",
    "librebots.kit.ext.presence",
    "librebots.kit.ext.privacy",
    "tools.ext.github",
)
INTENTS = hikari.Intents.GUILDS


def build_bot(config: Config, *, sync_commands: bool) -> tuple[hikari.GatewayBot, lightbulb.Client, Catalog]:
    """Build the bot, its lightbulb and risa clients and its texts, without connecting to anything."""
    catalog = Catalog.load(LOCALES, Path(__file__).parent / "locales")
    bot = hikari.GatewayBot(config.discord_token, intents=INTENTS, logs=config.log_level, rest_url=config.rest_url)
    client = lightbulb.client_from_app(
        bot,
        default_locale=hikari.Locale.EN_US,
        localization_provider=catalog.localization_provider,
        sync_commands=sync_commands,
    )
    risa.client_from_lightbulb(client)
    return bot, client, catalog
