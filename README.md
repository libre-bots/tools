# LibreTools

The tools bot of Libre Bots. It is built with hikari, lightbulb and risa on top of
[kit](https://github.com/libre-bots/kit), and keeps its data in the [hub](https://github.com/libre-bots/hub).

LibreTools will hold the tools a server sets up once and then leaves running, starting with a feed of GitHub events.
For now it has the basics every Libre Bot has: `/info`, `/privacy`, reporting its servers to the hub, and kit's
status, which changes every minute between the server count and the version.

The bot connects with the intent for servers only and needs no privileged intent.

## Running it

The bot and its set-up step read the same environment variables:

| Variable | Meaning |
|---|---|
| `DISCORD_TOKEN` or `DISCORD_TOKEN_FILE` | The bot's token, or a file that holds it |
| `HUB_ADDRESS` | Where the hub listens, for example `hub:50051` |
| `HUB_TOKEN` or `HUB_TOKEN_FILE` | The bot's token for the hub, named `tools` in the hub's `HUB_BOT_TOKENS` |
| `HUB_TLS` | `true` when the hub is reached over TLS; `HUB_CA_FILE` names a CA certificate for it |
| `OPERATOR_NAME`, `OPERATOR_CONTACT` | Who runs this instance, shown in `/info` and `/privacy` |
| `PRIVACY_POLICY_URL`, `SUPPORT_URL` | Links shown in `/info` and `/privacy`; the support link is optional |
| `SHARD_IDS`, `SHARD_COUNT` | The shards this process runs; both unset means all of them |
| `REST_URL` | Another base URL for Discord's REST API, such as a proxy, optional. It receives the bot's token, so use `https` unless it is inside your own network |
| `LOG_LEVEL` | `DEBUG`, `INFO` (the default), `WARNING`, `ERROR`, `CRITICAL` or `TRACE_HIKARI` |
| `APPLY_PROFILE` | `false` keeps the bot's avatar as it is; the default is `true` |

- `python -m tools` runs the bot. It does not register commands, upload emojis or change the bot's profile; it reads
  the application's emojis once when it starts.
- `python -m tools.setup` registers the slash commands, uploads the shared Libre Bots emojis from
  `src/tools/assets/emojis` as the application's emojis (removing any others the application has), sets the bot's
  avatar, and exits. LibreTools has no banner yet, so the step leaves the banner as it is. `APPLY_PROFILE` only decides
  about the avatar. Run it once per rollout, before the bot starts, since the bot reads its emojis when it starts.
- `python -m tools version` prints the version.

## Development

You need [mise](https://mise.jdx.dev) and Docker.

```sh
mise install
```

- `make lint`: ruff, pyright and actionlint
- `make test`: the tests
- `make assets`: downloads the bot's avatar and the shared emojis from the `.github` repository into
  `src/tools/assets/`, which `python -m tools.setup` needs outside Docker. The image downloads them when it is built,
  at the commit named by `BRAND_COMMIT` in the `Dockerfile`.

To try the bot, put the token of a test bot into `secrets/discord_token` and a hub token into `secrets/hub_token` (the
folder is not part of the repository). `docker run --rm ghcr.io/libre-bots/hub:0.4.0 token` prints a new hub token and
its hash; the hash goes into `HUB_BOT_TOKENS` in `compose.yaml` as `tools=<hash>`. Then start Postgres, the hub, the
set-up step and the bot. `compose.yaml` turns `APPLY_PROFILE` off, so the test bot keeps its own avatar.

```sh
docker compose up --build
```

## Releases

A maintainer runs `release` in the Actions tab on `main` and chooses `patch`, `minor` or `major`, optionally as a
release candidate. The run publishes the image `ghcr.io/libre-bots/tools`.
