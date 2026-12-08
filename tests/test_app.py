from __future__ import annotations

from pathlib import Path
from unittest.mock import create_autospec

import hikari
import lightbulb
from fluent.syntax import ast, parse
from hub_fakes import FakeGuildService, serving
from librebots.kit import Config, GuildReporter

import tools
from tools.app import EXTENSIONS, build_bot


async def test_info_and_privacy_are_the_only_commands(config: Config) -> None:
    _, client, _ = build_bot(config, sync_commands=False)

    await client.load_extensions(*EXTENSIONS)

    commands = client.registered_commands
    assert not [command for command in commands if isinstance(command, lightbulb.Group)]
    assert {command.__module__ for command in commands} == {"librebots.kit.ext.info", "librebots.kit.ext.privacy"}


async def test_joins_and_leaves_are_reported_to_the_hub(config: Config) -> None:
    bot, client, _ = build_bot(config, sync_commands=False)
    guilds = FakeGuildService()
    guild = create_autospec(hikari.GatewayGuild, instance=True)
    guild.id = hikari.Snowflake(1234)
    guild.preferred_locale = hikari.Locale.DE
    guild.member_count = 42
    joined = create_autospec(hikari.GuildJoinEvent, instance=True)
    joined.guild = guild
    left = create_autospec(hikari.GuildLeaveEvent, instance=True)
    left.guild_id = hikari.Snowflake(1234)

    async with serving(guilds) as hub:
        client.di.registry_for(lightbulb.di.Contexts.DEFAULT).register_value(GuildReporter, GuildReporter(hub))
        await client.load_extensions(*EXTENSIONS)
        (report_join,) = bot.event_manager.get_listeners(hikari.GuildJoinEvent)
        (report_leave,) = bot.event_manager.get_listeners(hikari.GuildLeaveEvent)
        await report_join(joined)
        await report_leave(left)

    assert [(request.guild_id, request.preferred_locale, request.member_count) for request in guilds.joined] == [
        (1234, "de", 42)
    ]
    assert [request.guild_id for request in guilds.left] == [1234]


async def test_the_bot_asks_for_the_guilds_intent_only(config: Config) -> None:
    bot, client, _ = build_bot(config, sync_commands=False)

    await client.load_extensions(*EXTENSIONS)

    assert bot.intents == hikari.Intents.GUILDS
    assert not bot.intents & hikari.Intents.ALL_PRIVILEGED


def test_the_texts_load_in_english_and_german(config: Config) -> None:
    _, _, catalog = build_bot(config, sync_commands=False)

    assert {str(locale) for locale in catalog.locales} == {"en-US", "de"}
    assert catalog.text("en-US", "bot-description").startswith("Tools your server sets up once")
    assert catalog.text("de", "bot-description").startswith("Werkzeuge, die dein Server einmal einrichtet")


def test_the_english_and_german_texts_have_the_same_keys() -> None:
    locales = Path(tools.__file__).parent / "locales"
    keys = {
        language: {
            key
            for entry in parse((locales / language / "tools.ftl").read_text(encoding="utf-8")).body
            if isinstance(entry, ast.Message)
            for key in (entry.id.name, *(f"{entry.id.name}.{attribute.id.name}" for attribute in entry.attributes))
        }
        for language in ("en-US", "de")
    }

    assert keys["de"] == keys["en-US"]
