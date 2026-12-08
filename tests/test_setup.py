from __future__ import annotations

import logging
from http import HTTPStatus
from unittest.mock import create_autospec

import hikari
import lightbulb
import msgspec
import pytest
from hikari.internal import routes
from librebots.kit import ApplicationEmojis, Config, EmojiFolderError

from tools import setup
from tools.app import ASSETS, EMOJIS, EXTENSIONS
from tools.setup import register_commands_sync_emojis_and_set_profile


class Discord:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.bot = create_autospec(hikari.GatewayBot, instance=True)
        self.rest = create_autospec(hikari.impl.RESTClientImpl, instance=True)
        self.bot.rest = self.rest
        self.client = create_autospec(lightbulb.Client, instance=True)
        self.application = create_autospec(hikari.Application, instance=True)
        self.rest.fetch_application.return_value = self.application
        # The real sync would read src/tools/assets/emojis, which only a checkout with the brand files has.
        self.emojis = create_autospec(ApplicationEmojis)
        monkeypatch.setattr(setup, "ApplicationEmojis", self.emojis)


async def test_the_step_registers_the_commands_syncs_the_emojis_and_sets_the_profile(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    discord = Discord(monkeypatch)

    await register_commands_sync_emojis_and_set_profile(config, discord.bot, discord.client)

    discord.client.load_extensions.assert_awaited_once_with(*EXTENSIONS)
    discord.client.sync_application_commands.assert_awaited_once_with()
    discord.emojis.assert_called_once_with(discord.rest)
    discord.emojis.return_value.sync.assert_awaited_once_with(discord.application, EMOJIS)
    discord.rest.edit_my_user.assert_awaited_once_with(avatar=ASSETS / "avatar.png", banner=ASSETS / "banner.gif")
    discord.rest.start.assert_called_once_with()
    discord.rest.close.assert_awaited_once_with()


async def test_apply_profile_off_leaves_the_profile_alone_and_still_syncs_the_emojis(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    discord = Discord(monkeypatch)
    without_profile = msgspec.structs.replace(config, apply_profile=False)

    await register_commands_sync_emojis_and_set_profile(without_profile, discord.bot, discord.client)

    discord.client.sync_application_commands.assert_awaited_once_with()
    discord.emojis.return_value.sync.assert_awaited_once_with(discord.application, EMOJIS)
    discord.rest.edit_my_user.assert_not_awaited()


@pytest.mark.parametrize(
    "error",
    [
        EmojiFolderError("notes.txt is not a .png or .gif file"),
        hikari.InternalServerError(
            url="https://discord.com/api/v10/applications/300/emojis",
            status=HTTPStatus.INTERNAL_SERVER_ERROR,
            headers={},
            raw_body=b"",
        ),
    ],
    ids=["folder", "discord"],
)
async def test_an_emoji_sync_error_fails_the_step(
    config: Config, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    discord = Discord(monkeypatch)
    discord.emojis.return_value.sync.side_effect = error

    with pytest.raises(type(error)):
        await register_commands_sync_emojis_and_set_profile(config, discord.bot, discord.client)
    discord.rest.edit_my_user.assert_not_awaited()
    discord.rest.close.assert_awaited_once_with()


async def test_a_long_rate_limit_only_warns(
    config: Config, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    discord = Discord(monkeypatch)
    discord.rest.edit_my_user.side_effect = hikari.RateLimitTooLongError(
        route=routes.PATCH_MY_USER.compile(),
        is_global=False,
        retry_after=900,
        max_retry_after=300,
        reset_at=0,
        limit=None,
        period=None,
    )

    with caplog.at_level(logging.WARNING, logger="tools.setup"):
        await register_commands_sync_emojis_and_set_profile(config, discord.bot, discord.client)

    assert "allows the next profile change in 900 seconds" in caplog.text
    discord.rest.close.assert_awaited_once_with()


async def test_any_other_error_fails_the_step(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    discord = Discord(monkeypatch)
    discord.rest.edit_my_user.side_effect = hikari.InternalServerError(
        url="https://discord.com/api/v10/users/@me", status=HTTPStatus.INTERNAL_SERVER_ERROR, headers={}, raw_body=b""
    )

    with pytest.raises(hikari.InternalServerError):
        await register_commands_sync_emojis_and_set_profile(config, discord.bot, discord.client)
    discord.rest.close.assert_awaited_once_with()
