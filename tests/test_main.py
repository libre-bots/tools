from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection, Iterator
from http import HTTPStatus
from pathlib import Path
from unittest.mock import create_autospec

import grpc.aio
import hikari
import lightbulb
import pytest
from conftest import ENVIRONMENT
from librebots.kit import (
    ApplicationEmojis,
    BotInfo,
    Catalog,
    CommandMentions,
    Config,
    Hub,
    HubUnavailableError,
    Presence,
    Privacy,
    connect_hub,
)
from librebots.tools.v1.github_pb2_grpc import GitHubServiceStub

from tools import __main__ as bot_main
from tools.app import EMOJIS, build_bot
from tools.connection_problems import ConnectionProblems


@pytest.fixture(autouse=True)
def no_event_loop_left() -> Iterator[None]:
    yield
    asyncio.set_event_loop(None)


@pytest.fixture
def hub(monkeypatch: pytest.MonkeyPatch) -> Hub:
    for name, value in ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    hub = create_autospec(Hub, instance=True)
    hub.channel = create_autospec(grpc.aio.Channel, instance=True)
    monkeypatch.setattr(bot_main, "connect_hub", create_autospec(connect_hub, return_value=hub))
    return hub


def test_version_prints_the_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert bot_main.main(["version"]) == 0
    assert capsys.readouterr().out.strip() == "0.0.0"


def test_version_prints_a_release_candidate_as_tagged(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(bot_main, "version", {"librebots-tools": "1.2.3rc4"}.__getitem__)

    assert bot_main.main(["version"]) == 0
    assert capsys.readouterr().out.strip() == "1.2.3-rc.4"


def test_an_invalid_configuration_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("DISCORD_TOKEN_FILE", raising=False)

    assert bot_main.main([]) == 1
    assert "The configuration is not valid" in capsys.readouterr().err


def test_a_hub_that_cannot_be_reached_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    for name, value in ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    connect = create_autospec(connect_hub, side_effect=HubUnavailableError("the hub did not answer"))
    monkeypatch.setattr(bot_main, "connect_hub", connect)

    with caplog.at_level(logging.ERROR, logger="tools"):
        assert bot_main.main([]) == 1
    assert "Not starting, because the hub cannot be used" in caplog.text


def test_the_start_loads_the_emojis_before_the_shards_connect(monkeypatch: pytest.MonkeyPatch, hub: Hub) -> None:
    application = create_autospec(hikari.Application, instance=True)
    loaded: list[tuple[hikari.SnowflakeishOr[hikari.PartialApplication], Path | None]] = []

    async def fetch_application(_: hikari.impl.RESTClientImpl) -> hikari.Application:
        return application

    async def load(
        _: ApplicationEmojis, owner: hikari.SnowflakeishOr[hikari.PartialApplication], folder: Path | None = None
    ) -> None:
        loaded.append((owner, folder))

    async def start_until_the_shards_connect(bot: hikari.GatewayBot) -> None:
        await bot.event_manager.dispatch(hikari.StartingEvent(app=bot), return_tasks=True)

    def run(bot: hikari.GatewayBot, **_: object) -> None:
        loop = asyncio.get_event_loop()
        loop.run_until_complete(start_until_the_shards_connect(bot))
        loop.close()

    monkeypatch.setattr(hikari.impl.RESTClientImpl, "fetch_application", fetch_application)
    # The real load would read src/tools/assets/emojis, which only a checkout with the brand files has.
    monkeypatch.setattr(ApplicationEmojis, "load", load)
    monkeypatch.setattr(hikari.GatewayBot, "run", run)

    assert bot_main.main([]) == 0
    assert loaded == [(application, EMOJIS)]


def test_stopping_closes_the_problems_and_the_privacy_deletions_before_the_hub(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    order: list[str] = []
    hub = create_autospec(Hub, instance=True)
    hub.channel = create_autospec(grpc.aio.Channel, instance=True)
    hub.close.side_effect = lambda: order.append("hub closed")
    monkeypatch.setattr(bot_main, "connect_hub", create_autospec(connect_hub, return_value=hub))

    async def close(_: Privacy) -> None:
        order.append("privacy closed")

    async def stop(bot: hikari.GatewayBot) -> None:
        await bot.event_manager.dispatch(hikari.StoppingEvent(app=bot), return_tasks=True)

    def run(bot: hikari.GatewayBot, **_: object) -> None:
        loop = asyncio.get_event_loop()
        loop.run_until_complete(stop(bot))
        loop.close()

    async def close_problems(_: ConnectionProblems) -> None:
        order.append("problems closed")

    monkeypatch.setattr(Privacy, "close", close)
    monkeypatch.setattr(ConnectionProblems, "close", close_problems)
    monkeypatch.setattr(hikari.GatewayBot, "run", run)

    assert bot_main.main([]) == 0
    assert order == ["problems closed", "privacy closed", "hub closed"]


def test_the_start_registers_the_bot_info_and_no_status_lines_of_its_own(
    monkeypatch: pytest.MonkeyPatch, hub: Hub
) -> None:
    clients: list[lightbulb.Client] = []
    registered: list[BotInfo | Presence] = []

    def build_and_keep_the_client(
        config: Config, *, sync_commands: bool
    ) -> tuple[hikari.GatewayBot, lightbulb.Client, Catalog]:
        built = build_bot(config, sync_commands=sync_commands)
        clients.append(built[1])
        return built

    async def read_the_bot_info_and_presence() -> None:
        async with clients[0].di.enter_context(lightbulb.di.Contexts.DEFAULT) as container:
            registered.append(await container.get(BotInfo))
            registered.append(await container.get(Presence))

    def run(_: hikari.GatewayBot, **__: object) -> None:
        loop = asyncio.get_event_loop()
        loop.run_until_complete(read_the_bot_info_and_presence())
        loop.close()

    monkeypatch.setattr(bot_main, "build_bot", build_and_keep_the_client)
    monkeypatch.setattr(hikari.GatewayBot, "run", run)

    assert bot_main.main([]) == 0
    assert registered == [
        BotInfo(
            name="LibreTools",
            hub_name="tools",
            version="0.0.0",
            accent_color=0xCEDA84,
            source_url="https://github.com/libre-bots/tools",
        ),
        Presence(lines=()),
    ]


def test_the_start_follows_the_connection_problems_of_the_process_shards(
    monkeypatch: pytest.MonkeyPatch, hub: Hub
) -> None:
    started: list[tuple[list[int], int]] = []
    mentions_loaded_before: list[int] = []
    clients: list[lightbulb.Client] = []
    registered: list[GitHubServiceStub] = []

    def start(_: ConnectionProblems, shard_ids: Collection[int], shard_count: int) -> None:
        started.append((sorted(shard_ids), shard_count))

    def build_and_keep_the_client(
        config: Config, *, sync_commands: bool
    ) -> tuple[hikari.GatewayBot, lightbulb.Client, Catalog]:
        built = build_bot(config, sync_commands=sync_commands)
        clients.append(built[1])
        return built

    async def start_and_read_the_stub(bot: hikari.GatewayBot) -> None:
        await bot.event_manager.dispatch(hikari.StartedEvent(app=bot), return_tasks=True)
        async with clients[0].di.enter_context(lightbulb.di.Contexts.DEFAULT) as container:
            registered.append(await container.get(GitHubServiceStub))

    def run(bot: hikari.GatewayBot, **_: object) -> None:
        shard = create_autospec(hikari.impl.GatewayShardImpl, instance=True)
        monkeypatch.setattr(bot, "shards", {0: shard, 2: shard})
        loop = asyncio.get_event_loop()
        loop.run_until_complete(start_and_read_the_stub(bot))
        loop.close()

    async def load(_: CommandMentions) -> None:
        mentions_loaded_before.append(len(started))

    monkeypatch.setattr(bot_main, "build_bot", build_and_keep_the_client)
    monkeypatch.setattr(CommandMentions, "load", load)
    monkeypatch.setattr(ConnectionProblems, "start", start)
    monkeypatch.setattr(lightbulb.Client, "start", create_autospec(lightbulb.Client.start))
    monkeypatch.setattr(hikari.GatewayBot, "run", run)
    monkeypatch.setattr(hikari.GatewayBot, "shard_count", property(lambda _: 4))

    assert bot_main.main([]) == 0
    assert started == [([0, 2], 4)]
    assert mentions_loaded_before == [0]
    assert len(registered) == 1


def test_the_problems_are_followed_when_the_command_mentions_cannot_load(
    monkeypatch: pytest.MonkeyPatch, hub: Hub
) -> None:
    started: list[int] = []

    def start(_: ConnectionProblems, shard_ids: Collection[int], shard_count: int) -> None:
        started.append(shard_count)

    async def load(_: CommandMentions) -> None:
        raise hikari.InternalServerError(
            url="https://discord.com/api/v10/applications/1/commands",
            status=HTTPStatus.INTERNAL_SERVER_ERROR,
            headers={},
            raw_body=b"",
        )

    async def start_the_bot(bot: hikari.GatewayBot) -> None:
        await bot.event_manager.dispatch(hikari.StartedEvent(app=bot), return_tasks=True)

    def run(bot: hikari.GatewayBot, **_: object) -> None:
        loop = asyncio.get_event_loop()
        loop.run_until_complete(start_the_bot(bot))
        loop.close()

    monkeypatch.setattr(CommandMentions, "load", load)
    monkeypatch.setattr(ConnectionProblems, "start", start)
    monkeypatch.setattr(lightbulb.Client, "start", create_autospec(lightbulb.Client.start))
    monkeypatch.setattr(hikari.GatewayBot, "run", run)

    assert bot_main.main([]) == 0
    assert started == [0]


def test_the_start_passes_the_guild_payloads_to_the_connection_problems(
    monkeypatch: pytest.MonkeyPatch, hub: Hub
) -> None:
    remembered: list[str] = []

    async def remember(_: ConnectionProblems, event: hikari.ShardPayloadEvent) -> None:
        remembered.append(event.name)

    async def receive_a_guild(bot: hikari.GatewayBot) -> None:
        shard = create_autospec(hikari.impl.GatewayShardImpl, instance=True)
        event = hikari.ShardPayloadEvent(app=bot, shard=shard, name="GUILD_CREATE", payload={"id": "1234"})
        await bot.event_manager.dispatch(event, return_tasks=True)

    def run(bot: hikari.GatewayBot, **_: object) -> None:
        loop = asyncio.get_event_loop()
        loop.run_until_complete(receive_a_guild(bot))
        loop.close()

    monkeypatch.setattr(ConnectionProblems, "remember_safety_alerts_channel", remember)
    monkeypatch.setattr(hikari.GatewayBot, "run", run)

    assert bot_main.main([]) == 0
    assert remembered == ["GUILD_CREATE"]
