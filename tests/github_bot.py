from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from pathlib import Path
from unittest.mock import NonCallableMagicMock, create_autospec

import hikari
import lightbulb
import pytest
import risa
from hub_fakes import FakeGitHubService, serving
from librebots.kit import LOCALES, ApplicationEmojis, BotInfo, Catalog, CommandMentions, GuildReporter
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

import tools
from tools.ext.github.checks import permissions_in
from tools.ext.github.replies import choice_value

GUILD = hikari.Snowflake(100)
CHANNEL = hikari.Snowflake(200)
ME = hikari.Snowflake(300)
CALLER = hikari.Snowflake(400)
ADMINS = hikari.Snowflake(450)
WEBHOOK = hikari.Snowflake(600)
WEBHOOK_TOKEN = "webhook-token-for-tests"
TOOLS = BotInfo(
    name="LibreTools",
    hub_name="tools",
    version="1.0.0",
    accent_color=0xCEDA84,
    source_url="https://github.com/libre-bots/tools",
)
ICON_IDS = {"error": hikari.Snowflake(806), "success": hikari.Snowflake(810), "warning": hikari.Snowflake(813)}
# Discord names each emoji after its file and the start of the file's hash.
ICONS = {stem: f"<:{stem}_1a2b3c4d:{emoji_id}>" for stem, emoji_id in ICON_IDS.items()}
ERROR_ICON = ICONS["error"]
SUCCESS_ICON = ICONS["success"]
WARNING_ICON = ICONS["warning"]
RED = 0xE24B4A
WEBHOOK_PERMISSIONS = (
    hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.SEND_MESSAGES | hikari.Permissions.MANAGE_WEBHOOKS
)


class Answer:
    """What a reply shows: the accent colour and the texts of its last container, and the texts of the red hint above
    it, if there is one."""

    def __init__(self, components: Sequence[hikari.api.ComponentBuilder]) -> None:
        *above, container = components
        self.hint: list[str] | None = None
        if above:
            (hint,) = above
            hint_payload, _ = hint.build()
            assert hint_payload["accent_color"] == RED
            self.hint = [child["content"] for child in hint_payload["components"]]
        payload, _ = container.build()
        self.accent = payload.get("accent_color")
        self.texts = [
            child["content"] for child in payload["components"] if child["type"] == hikari.ComponentType.TEXT_DISPLAY
        ]


def webhook_limit_reached(channel_id: int) -> hikari.BadRequestError:
    return hikari.BadRequestError(
        url=f"https://discord.com/api/v10/channels/{channel_id}/webhooks",
        headers={},
        raw_body=b"",
        message="Maximum number of webhooks reached (15)",
        code=30007,
    )


def webhook_limit_reply(channel_id: int) -> list[str]:
    return [
        f"### {ERROR_ICON} Too many webhooks",
        f"<#{channel_id}> already has as many webhooks as Discord allows.",
        "-# Delete a webhook you no longer need in the channel's settings under Integrations, or choose another "
        "channel.",
    ]


def text_channel(channel_id: hikari.Snowflake, name: str) -> hikari.GuildTextChannel:
    channel = create_autospec(hikari.GuildTextChannel, instance=True)
    channel.id = channel_id
    channel.guild_id = GUILD
    channel.name = name
    channel.permission_overwrites = {}
    return channel


def overwrite(allow: hikari.Permissions, deny: hikari.Permissions) -> hikari.PermissionOverwrite:
    found = create_autospec(hikari.PermissionOverwrite, instance=True)
    found.allow = allow
    found.deny = deny
    return found


def role(role_id: hikari.Snowflake, permissions: hikari.Permissions) -> hikari.Role:
    found = create_autospec(hikari.Role, instance=True)
    found.id = role_id
    found.permissions = permissions
    return found


def mentioned(command: str) -> str:
    return f"</{command}:900>"


def catalog() -> Catalog:
    return Catalog.load(LOCALES, Path(tools.__file__).parent / "locales")


def application_emojis(app: hikari.GatewayBot, rest: NonCallableMagicMock) -> ApplicationEmojis:
    rest.fetch_application_emojis.return_value = [
        hikari.KnownCustomEmoji(
            app=app,
            id=emoji_id,
            name=f"{stem}_1a2b3c4d",
            is_animated=False,
            guild_id=None,
            role_ids=[],
            user=None,
            is_colons_required=True,
            is_managed=False,
            is_available=True,
        )
        for stem, emoji_id in ICON_IDS.items()
    ]
    return ApplicationEmojis(rest)


class GitHubBot:
    """The `/github` commands on a bot that may manage webhooks, view and send in `CHANNEL`, named `github`.

    `caller` is the member who runs the commands, with Manage Server and the role `ADMINS`, which may view channels and
    manage webhooks.
    """

    def __init__(self, github: GitHubServiceStub) -> None:
        self.catalog = catalog()
        app = create_autospec(hikari.GatewayBot, instance=True)
        app.rest = self.rest = create_autospec(hikari.api.RESTClient, instance=True)
        app.cache = self.cache = create_autospec(hikari.api.Cache, instance=True)
        entities = hikari.impl.EntityFactoryImpl(app)
        app.event_manager = self.events = hikari.impl.EventManagerImpl(
            entities, hikari.impl.EventFactoryImpl(app), hikari.Intents.NONE
        )
        me = create_autospec(hikari.OwnUser, instance=True)
        me.id = ME
        self.me: hikari.OwnUser | None = me
        app.get_me.side_effect = lambda: self.me
        self.roles = {GUILD: role(GUILD, WEBHOOK_PERMISSIONS)}
        self.cache.get_roles_view_for_guild.return_value = self.roles
        self.channel = text_channel(CHANNEL, "github")
        self.channels: dict[hikari.Snowflake, hikari.PermissibleGuildChannel] = {CHANNEL: self.channel}
        self.cache.get_guild_channel.side_effect = self.channels.get
        self.member = create_autospec(hikari.Member, instance=True)
        self.member.role_ids = [GUILD]
        self.cache.get_member.return_value = self.member
        self.guild = create_autospec(hikari.GatewayGuild, instance=True)
        self.guild.id = GUILD
        self.guild.preferred_locale = hikari.Locale.DE
        self.guild.member_count = 12
        self.cache.get_guild.return_value = self.guild
        self.roles[ADMINS] = role(ADMINS, hikari.Permissions.VIEW_CHANNEL | hikari.Permissions.MANAGE_WEBHOOKS)
        self.caller = create_autospec(hikari.InteractionMember, instance=True)
        self.caller.id = CALLER
        self.caller.guild_id = GUILD
        self.caller.role_ids = [GUILD, ADMINS]
        self.caller.permissions = hikari.Permissions.MANAGE_GUILD
        self.webhook = create_autospec(hikari.IncomingWebhook, instance=True)
        self.webhook.id = WEBHOOK
        self.webhook.token = WEBHOOK_TOKEN
        self.rest.create_webhook.return_value = self.webhook
        self.icons = application_emojis(app, self.rest)
        self.app: hikari.GatewayBot = app

        self.client = lightbulb.client_from_app(
            self.app, localization_provider=self.catalog.localization_provider, sync_commands=False
        )
        risa.client_from_lightbulb(self.client)
        self.reporter = create_autospec(GuildReporter, instance=True)
        mentions = create_autospec(CommandMentions, instance=True)
        mentions.mention.side_effect = mentioned
        registry = self.client.di.registry_for(lightbulb.di.Contexts.DEFAULT)
        registry.register_value(hikari.GatewayBot, self.app)
        registry.register_value(Catalog, self.catalog)
        registry.register_value(BotInfo, TOOLS)
        registry.register_value(GitHubServiceStub, github)
        registry.register_value(GuildReporter, self.reporter)
        registry.register_value(CommandMentions, mentions)
        registry.register_value(ApplicationEmojis, self.icons)

    async def command(
        self, subcommand: str, *options: hikari.CommandInteractionOption, locale: hikari.Locale = hikari.Locale.EN_US
    ) -> Answer:
        interaction = create_autospec(hikari.CommandInteraction, instance=True)
        interaction.command_name = "github"
        interaction.command_type = hikari.CommandType.SLASH
        interaction.options = [
            hikari.CommandInteractionOption(
                name=subcommand, type=hikari.OptionType.SUB_COMMAND, value=None, options=list(options)
            )
        ]
        interaction.registered_guild_id = None
        interaction.guild_id = GUILD
        interaction.member = self.caller
        interaction.locale = locale
        resolved = create_autospec(hikari.ResolvedOptionData, instance=True)
        resolved.channels = {channel_id: self.as_chosen(channel) for channel_id, channel in self.channels.items()}
        interaction.resolved = resolved
        await self.client.handle_interaction_create(interaction)

        deferred = interaction.create_initial_response.await_args
        assert deferred is not None
        assert deferred.args[0] == hikari.ResponseType.DEFERRED_MESSAGE_CREATE
        assert deferred.kwargs["flags"] == hikari.MessageFlag.EPHEMERAL
        answer = interaction.execute.await_args
        assert answer is not None
        assert interaction.execute.await_count == 1
        assert answer.kwargs["flags"] == hikari.MessageFlag.EPHEMERAL
        return Answer(answer.kwargs["components"])

    def as_chosen(self, channel: hikari.PermissibleGuildChannel) -> hikari.InteractionChannel:
        """The channel as Discord resolves it for a command option, with the caller's permissions in it."""
        chosen = create_autospec(hikari.InteractionChannel, instance=True)
        chosen.id = channel.id
        if hikari.Permissions.ADMINISTRATOR in self.caller.permissions:
            chosen.permissions = hikari.Permissions.all_permissions()
        else:
            chosen.permissions = permissions_in(channel, self.roles, GUILD, self.caller.id, self.caller.role_ids)
        return chosen

    async def offered(self, subcommand: str, typed: str) -> list[tuple[str, str | int | float]]:
        focused = hikari.AutocompleteInteractionOption(
            name="connection", type=hikari.OptionType.STRING, value=typed, options=None, is_focused=True
        )
        interaction = create_autospec(hikari.AutocompleteInteraction, instance=True)
        interaction.command_name = "github"
        interaction.command_type = hikari.CommandType.SLASH
        interaction.options = [
            hikari.AutocompleteInteractionOption(
                name=subcommand, type=hikari.OptionType.SUB_COMMAND, value=None, options=[focused]
            )
        ]
        interaction.registered_guild_id = None
        interaction.guild_id = GUILD
        interaction.member = self.caller
        interaction.locale = hikari.Locale.EN_US
        await self.client.handle_interaction_create(interaction)

        call = interaction.create_response.await_args
        assert call is not None
        (choices,) = call.args
        return [(choice.name, choice.value) for choice in choices]


def option(name: str, value: str | hikari.Snowflake, kind: hikari.OptionType) -> hikari.CommandInteractionOption:
    return hikari.CommandInteractionOption(name=name, type=kind, value=value, options=None)


def chosen_connection(connection_id: str) -> hikari.CommandInteractionOption:
    """The connection option as the member's client sends it after choosing the connection."""
    return option("connection", choice_value(connection_id), hikari.OptionType.STRING)


@pytest.fixture
async def github() -> AsyncGenerator[tuple[FakeGitHubService, GitHubServiceStub]]:
    fake = FakeGitHubService()
    async with serving(github=fake) as hub:
        yield fake, GitHubServiceStub(hub.channel)


@pytest.fixture
async def bot(github: tuple[FakeGitHubService, GitHubServiceStub]) -> AsyncGenerator[GitHubBot]:
    github_bot = GitHubBot(github[1])
    await github_bot.icons.load(ME)
    await github_bot.client.load_extensions("librebots.kit.ext.errors", "tools.ext.github")
    await github_bot.client.start()
    await github_bot.events.dispatch(hikari.StartedEvent(app=github_bot.app), return_tasks=True)
    yield github_bot
    await github_bot.client.stop()
