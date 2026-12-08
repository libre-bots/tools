from __future__ import annotations

import asyncio
import logging
import sys
from typing import cast

import hikari
import lightbulb
from librebots.kit import ApplicationEmojis, Config, ConfigError

from tools.app import ASSETS, EMOJIS, EXTENSIONS, build_bot

_LOGGER = logging.getLogger("tools.setup")


def main() -> int:
    try:
        config = Config.from_env()
    except ConfigError as exc:
        print(f"The configuration is not valid: {exc}", file=sys.stderr)
        return 1
    bot, client, _ = build_bot(config, sync_commands=True)
    asyncio.run(register_commands_sync_emojis_and_set_profile(config, bot, client))
    return 0


async def register_commands_sync_emojis_and_set_profile(
    config: Config, bot: hikari.GatewayBot, client: lightbulb.Client
) -> None:
    # GatewayBot always builds a RESTClientImpl; starting only that keeps the gateway closed.
    rest = cast(hikari.impl.RESTClientImpl, bot.rest)
    rest.start()
    try:
        await client.load_extensions(*EXTENSIONS)
        await client.sync_application_commands()
        _LOGGER.info("Registered the slash commands")
        await ApplicationEmojis(rest).sync(await rest.fetch_application(), EMOJIS)
        if not config.apply_profile:
            _LOGGER.info("APPLY_PROFILE is off, so the avatar and the banner stay as they are")
            return
        try:
            await rest.edit_my_user(avatar=ASSETS / "avatar.png", banner=ASSETS / "banner.gif")
        except hikari.RateLimitTooLongError as exc:
            _LOGGER.warning(
                "Discord allows the next profile change in %.0f seconds, so the avatar and the banner stay as they are",
                exc.retry_after,
            )
            return
        _LOGGER.info("Set the avatar and the banner")
    finally:
        await rest.close()


if __name__ == "__main__":
    sys.exit(main())
