from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import create_autospec

import hikari
import lightbulb
import pytest
from fluent.syntax import ast, parse
from fluent.syntax.visitor import Visitor
from hub_fakes import FakeGuildService, serving
from librebots.kit import Config, GuildReporter

import tools
from tools.app import EXTENSIONS, build_bot


async def test_the_commands_are_info_privacy_and_github(config: Config) -> None:
    _, client, _ = build_bot(config, sync_commands=False)

    await client.load_extensions(*EXTENSIONS)

    commands = client.registered_commands
    (github,) = [command for command in commands if isinstance(command, lightbulb.Group)]
    assert {command.__module__ for command in commands if command is not github} == {
        "librebots.kit.ext.info",
        "librebots.kit.ext.privacy",
    }
    assert github.name == "tools-cmd-github.name"
    assert github.default_member_permissions == hikari.Permissions.MANAGE_GUILD
    assert github.contexts == [hikari.ApplicationContextType.GUILD]
    assert set(github.subcommands) == {
        "tools-cmd-github-add.name",
        "tools-cmd-github-channel.name",
        "tools-cmd-github-list.name",
        "tools-cmd-github-remove.name",
        "tools-cmd-github-secret.name",
    }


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


@pytest.mark.parametrize(
    ("locale", "one", "several"),
    [("en-US", "1 GitHub connection", "3 GitHub connections"), ("de", "1 GitHub-Verbindung", "3 GitHub-Verbindungen")],
)
def test_privacy_names_the_github_connections(config: Config, locale: str, one: str, several: str) -> None:
    _, _, catalog = build_bot(config, sync_commands=False)

    assert catalog.text(locale, "privacy-category-github-connections", count=1) == one
    assert catalog.text(locale, "privacy-category-github-connections", count=3) == several


def test_the_github_commands_have_english_and_german_names(config: Config) -> None:
    _, _, catalog = build_bot(config, sync_commands=False)

    names = {
        key: catalog.localization_provider(f"tools-cmd-github{key}.name")
        for key in ("", "-add", "-channel", "-list", "-remove", "-secret")
    }

    assert {key: (found[hikari.Locale.EN_US], found[hikari.Locale.DE]) for key, found in names.items()} == {
        "": ("github", "github"),
        "-add": ("add", "hinzufügen"),
        "-channel": ("channel", "kanal"),
        "-list": ("list", "liste"),
        "-remove": ("remove", "entfernen"),
        "-secret": ("secret", "secret"),
    }


class VariableNames(Visitor):
    def __init__(self) -> None:
        super().__init__()
        self.names: set[str] = set()

    def visit_VariableReference(self, node: ast.VariableReference) -> None:
        self.names.add(node.id.name)


def catalog_variables(language: str) -> dict[str, set[str]]:
    """Each message and `message.attribute` of the bot's catalog with the variables its text uses."""
    path = Path(tools.__file__).parent / "locales" / language / "tools.ftl"
    found: dict[str, set[str]] = {}
    for entry in parse(path.read_text(encoding="utf-8")).body:
        if not isinstance(entry, ast.Message):
            continue
        texts = [(entry.id.name, entry.value)]
        texts.extend((f"{entry.id.name}.{attribute.id.name}", attribute.value) for attribute in entry.attributes)
        for key, pattern in texts:
            names = VariableNames()
            if pattern is not None:
                names.visit(pattern)
            found[key] = names.names
    return found


def catalog_keys(language: str) -> set[str]:
    return set(catalog_variables(language))


def test_the_english_and_german_texts_have_the_same_keys_and_variables() -> None:
    assert catalog_variables("de") == catalog_variables("en-US")


@pytest.mark.parametrize("locale", ["en-US", "de"])
def test_command_names_and_descriptions_fit_discords_limits(config: Config, locale: str) -> None:
    _, _, catalog = build_bot(config, sync_commands=False)
    commands = {key.partition(".")[0] for key in catalog_keys(locale) if key.startswith("tools-cmd-")}

    for command in commands:
        name = catalog.text(locale, f"{command}.name")
        description = catalog.text(locale, f"{command}.description")
        assert re.fullmatch(r"[-_\w]{1,32}", name) and name == name.lower(), name
        assert 1 <= len(description) <= 100, description


def test_every_text_the_code_names_is_in_the_catalogs() -> None:
    sources = Path(tools.__file__).parent.rglob("*.py")
    named = {key for path in sources for key in re.findall(r"[\"']((?:tools|privacy)-[a-z.-]+)[\"']", path.read_text())}

    assert named
    assert named <= catalog_keys("en-US")
