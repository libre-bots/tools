from __future__ import annotations

import asyncio
import logging
import re
import sys
from importlib.metadata import version

import hikari
import lightbulb
from librebots.kit import (
    ApplicationEmojis,
    BotInfo,
    Catalog,
    CommandMentions,
    Config,
    ConfigError,
    GuildLanguages,
    GuildReporter,
    Hub,
    HubError,
    Presence,
    Privacy,
    connect_hub,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools.app import EMOJIS, EXTENSIONS, build_bot
from tools.connection_problems import ConnectionProblems

HUB_TIMEOUT = 60

_LOGGER = logging.getLogger("tools")


def main(argv: list[str]) -> int:
    # Release candidates are tagged 1.2.3-rc.4, which the package metadata spells 1.2.3rc4.
    release = re.sub(r"rc(\d+)$", r"-rc.\1", version("librebots-tools"))
    if argv == ["version"]:
        print(release)
        return 0
    try:
        config = Config.from_env()
    except ConfigError as exc:
        print(f"The configuration is not valid: {exc}", file=sys.stderr)
        return 1

    bot, client, catalog = build_bot(config, sync_commands=False)
    # hikari only logs what a start-up listener raises, so the hub is connected first, on the loop hikari will run on.
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        hub = loop.run_until_complete(connect_hub(config, shards=bot, timeout=HUB_TIMEOUT))
    except HubError as exc:
        _LOGGER.error("Not starting, because the hub cannot be used: %s", exc)
        loop.close()
        return 1

    privacy = Privacy(hub)
    emojis = ApplicationEmojis(bot.rest)
    mentions = CommandMentions(bot.rest)
    connections = GitHubServiceStub(hub.channel)
    problems = ConnectionProblems(bot, connections, GuildLanguages(hub), catalog, emojis, mentions)
    info = BotInfo(
        name="LibreTools",
        hub_name="tools",
        version=release,
        accent_color=0xCEDA84,
        source_url="https://github.com/libre-bots/tools",
    )
    registry = client.di.registry_for(lightbulb.di.Contexts.DEFAULT)
    registry.register_value(Config, config)
    registry.register_value(Catalog, catalog)
    registry.register_value(Hub, hub)
    registry.register_value(GuildReporter, GuildReporter(hub))
    registry.register_value(Privacy, privacy)
    registry.register_value(CommandMentions, mentions)
    registry.register_value(GitHubServiceStub, connections)
    registry.register_value(ApplicationEmojis, emojis)
    registry.register_value(BotInfo, info)
    registry.register_value(Presence, Presence(lines=()))
    loop.run_until_complete(client.load_extensions(*EXTENSIONS))

    async def load_emojis(_: hikari.StartingEvent) -> None:
        await emojis.load(await bot.rest.fetch_application(), EMOJIS)

    async def follow_connection_problems(_: hikari.StartedEvent) -> None:
        # The notices sent right after the start name /github channel as a mention only once the ids are known.
        try:
            await mentions.load()
        except hikari.HTTPError as exc:
            _LOGGER.warning("The first notices name commands without mentions: %s", type(exc).__name__)
        problems.start(bot.shards.keys(), bot.shard_count)

    async def close_problems_privacy_and_hub(_: hikari.StoppingEvent) -> None:
        await problems.close()
        await privacy.close()
        await hub.close()

    # hikari awaits StartingEvent listeners before the shards connect, so the emojis are there for the first click.
    bot.subscribe(hikari.StartingEvent, load_emojis)
    bot.subscribe(hikari.StartedEvent, client.start)
    bot.subscribe(hikari.StartedEvent, follow_connection_problems)
    bot.subscribe(hikari.ShardPayloadEvent, problems.remember_safety_alerts_channel)
    bot.subscribe(hikari.StoppingEvent, close_problems_privacy_and_hub)
    bot.run(shard_ids=config.shard_ids, shard_count=config.shard_count)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
