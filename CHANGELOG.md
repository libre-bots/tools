# Changelog

<!-- towncrier release notes start -->

## 0.1.0 (2026-12-10)

### Features

- Set the bot's animated banner in `python -m tools.setup` unless `APPLY_PROFILE` is `false` ([#1](https://github.com/libre-bots/tools/pull/1))
- Add `/github` for members who may manage the server, to post GitHub's events in a channel:
  - `/github add` connects a channel to a repository or organisation and shows the payload URL and the secret once
  - `/github list` shows the server's connections with their channel, status and last delivery
  - `/github channel` moves a connection to another channel and repairs a paused one
  - `/github secret` replaces a connection's secret
  - `/github remove` deletes a connection and its webhook
  - A connection whose webhook or channel was deleted pauses, and the bot posts a notice that says which is gone
  - While connections are paused, every `/github` reply except `/github list` starts with a hint that names up to three of them, or counts them when there are more ([#2](https://github.com/libre-bots/tools/pull/2))
- Add the bot, which keeps its data in the hub and offers `/info` and `/privacy`:
  - `python -m tools` runs the bot, whose status changes every minute between the server count and the version
  - `python -m tools.setup` registers the slash commands, uploads the bot's emojis and sets the avatar unless `APPLY_PROFILE` is `false`
  - `python -m tools version` prints the version ([#3](https://github.com/libre-bots/tools/pull/3))

No dependency updates.

---
