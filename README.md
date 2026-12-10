# LibreTools

The tools bot of Libre Bots. It is built with hikari, lightbulb and risa on top of
[kit](https://github.com/libre-bots/kit), and keeps its data in the [hub](https://github.com/libre-bots/hub).

LibreTools holds the tools a server sets up once and then leaves running. The first is a feed of GitHub events: a
server admin connects a GitHub repository or organisation to a channel, and each push, pull request, issue, release
or failed workflow run appears there as one message, posted as "LibreTools" through a Discord webhook. GitHub sends
its webhooks to the hub, which checks them, turns them into messages and posts them; the bot sets connections up and
tells the server when one stops working. Besides that it has the basics every Libre Bot has: `/info`, `/privacy`,
reporting its servers to the hub, and kit's status, which changes every minute between the server count and the
version.

The bot connects with the intent for servers only and needs no privileged intent.

## Commands

`/github` works in servers and needs Manage Server, which a server can change under Integrations. On top of that, the
member needs View Channel and Manage Webhooks in each channel a command sets up or changes, as Discord asks for
webhooks; Administrator always passes. A connection whose channel was deleted can be repaired or removed by members who
may manage webhooks in the whole server through their roles, and only they see it; `/github secret` waits until it is
repaired. `/github list`, the connection option and the paused hint show only the connections a member may see, and none
in the seconds after a start before Discord has sent the server; `/github list` then says it is still starting.

- `/github add <channel>`: creates the webhook "LibreTools" in the channel and answers with the payload URL and the
  secret to enter in GitHub (Settings → Webhooks → Add webhook, content type `application/json`), for a repository or
  a whole organisation. The secret is shown only this once.
- `/github list`: the server's connections with their channel, repository or organisation (once GitHub's first ping
  has arrived), status and last delivery, paused ones first; it shows as many as fit in one Discord message and counts
  the rest.
- `/github channel <connection> <channel>`: gives the connection a new webhook in the channel and deletes the old one.
  The payload URL and the secret stay, so nothing changes in GitHub, and whoever knows the secret can then post in the
  new channel; the reply says so, and `/github secret` replaces it. The same channel repairs a connection whose webhook
  was deleted.
- `/github remove <connection>`: deletes the connection and its webhook. The webhook in GitHub has to be deleted there.
- `/github secret <connection>`: replaces the secret and shows the new one once, with the payload URL; the secret
  then goes into GitHub's webhook settings.

When GitHub's next event cannot be posted because the connection's Discord webhook or its channel was deleted, the hub
pauses the connection and the bot posts a short red notice that says which of the two is gone: in the connection's
channel, or where it cannot post there, in the server's Community Updates channel, or else in its Safety Notifications
channel; a notice in one of those two leaves out the repository or organisation, since their readers may not see the
connection's channel. With none of them, it only logs the problem. It never posts in the system channel and sends no
direct messages. `/github channel` ends the pause. Until then, every `/github` reply except `/github list` starts with a
red hint that names the paused connections (beyond three, it counts them), which only the member who ran the command
sees.

The repository or organisation comes from GitHub's ping, which anyone who knows the secret could send with another name.
The bot shows a name only when it looks like a GitHub login, managed users' with `_` included, or `login/repository`,
and calls any other connection one with an unusual name.

Deleting the server's data with `/privacy` removes its connections from the hub, but the "LibreTools" webhooks stay in
their channels; they post nothing more and can be deleted in each channel's settings under Integrations.

### Permissions

In each channel that receives GitHub's events the bot needs Manage Webhooks, View Channel and Send Messages: the first
two to create and delete its webhook, the last for its notices. `/github add` and `/github channel` say which of them
are missing, and they say so when the channel already has the 15 webhooks Discord allows.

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
| `APPLY_PROFILE` | `false` keeps the bot's avatar and banner as they are; the default is `true` |

- `python -m tools` runs the bot. It does not register commands, upload emojis or change the bot's profile; it reads
  the application's emojis once when it starts.
- `python -m tools.setup` registers the slash commands, uploads the shared Libre Bots emojis from
  `src/tools/assets/emojis` as the application's emojis (removing any others the application has), sets the bot's
  avatar and banner, and exits. `APPLY_PROFILE` only decides about the avatar and banner. Run it once per rollout,
  before the bot starts, since the bot reads its emojis when it starts.
- `python -m tools version` prints the version.

## Development

You need [mise](https://mise.jdx.dev) and Docker.

```sh
mise install
```

- `make lint`: ruff, pyright and actionlint
- `make test`: the tests
- `make assets`: downloads the bot's avatar, banner and the shared emojis from the `.github` repository into
  `src/tools/assets/`, which `python -m tools.setup` needs outside Docker, and the bot too: `/github add` and
  `/github channel` give their webhooks the avatar from there. The image downloads them when it is built, at the
  commit named by `BRAND_COMMIT` in the `Dockerfile`.

To try the bot, put the token of a test bot into `secrets/discord_token` and a hub token into `secrets/hub_token` (the
folder is not part of the repository). `docker run --rm ghcr.io/libre-bots/hub:0.5.0 token` prints a new hub token and
its hash; the hash goes into `HUB_BOT_TOKENS` in `compose.yaml` as `tools=<hash>`. The hub also needs a key that
encrypts the connections' webhook tokens and secrets:

```sh
docker run --rm ghcr.io/libre-bots/hub:0.5.0 key > secrets/encryption_key
```

Then start Postgres, the hub, the set-up step and the bot. `compose.yaml` turns `APPLY_PROFILE` off, so the test bot
keeps its own avatar and banner.

```sh
docker compose up --build
```

### GitHub events without a public address

The hub of the compose file takes GitHub's deliveries on `http://localhost:8080`, reachable from this machine only, so
GitHub itself cannot reach it. `make github-event` stands in for GitHub: it sends one of GitHub's example payloads from
`dev/github-events` (from [octokit/webhooks](https://github.com/octokit/webhooks), MIT) to a connection, signed with
its secret. Run `/github add` in the test server, then paste the secret where `read` waits, so that it stays out of
the shell's history and the process list, and send the events:

```sh
read -rs GITHUB_EVENT_SECRET && export GITHUB_EVENT_SECRET
make github-event CONNECTION=<payload url> EVENT=ping
make github-event CONNECTION=<payload url> EVENT=push
```

Without `GITHUB_EVENT_SECRET`, the script asks for the secret on each run.

`EVENT` is one of `ping`, `ping-organization`, `push`, `pull_request`, `issues`, `release` and `workflow_run` (a
failed run). The ping comes first, as from GitHub: it names the repository, or with `ping-organization` the
organisation, that `/github list` shows.

## Releases

Every pull request adds a changelog fragment to `changes/`, as the
[contributing guide](https://github.com/libre-bots/.github/blob/main/CONTRIBUTING.md#changelog-fragments) describes,
except Renovate's pull requests and the release pull requests; for any other, CI fails without one. A maintainer runs `release` in the Actions tab on `main` and chooses `patch`, `minor` or
`major`, optionally as a release candidate. The run opens a release pull request that turns the fragments into a
section of `CHANGELOG.md`. Merging it publishes the image `ghcr.io/libre-bots/tools` and the GitHub release, and
announces the release on Discord unless it is a release candidate.
