bot-description = Tools your server sets up once and then leaves running, starting with a feed from GitHub.

privacy-category-github-connections = { $count ->
    [one] { $count } GitHub connection
   *[other] { $count } GitHub connections
}

tools-cmd-github =
    .name = github
    .description = Post the events of a GitHub repository or organisation in a channel
tools-cmd-github-add =
    .name = add
    .description = Connect GitHub to a channel and get the address and the secret for GitHub
tools-cmd-github-add-channel =
    .name = channel
    .description = The channel GitHub's events are posted in
tools-cmd-github-list =
    .name = list
    .description = Show this server's GitHub connections
tools-cmd-github-channel =
    .name = channel
    .description = Post a GitHub connection in another channel, or repair it in its own
tools-cmd-github-channel-channel =
    .name = channel
    .description = The channel the connection posts in from now on
tools-cmd-github-remove =
    .name = remove
    .description = Stop posting the events of a GitHub connection
tools-cmd-github-secret =
    .name = secret
    .description = Replace the secret of a GitHub connection, for example when it leaked
tools-cmd-github-connection =
    .name = connection
    .description = The connection, by its repository or organisation and its channel

tools-permission-manage-webhooks = Manage Webhooks
tools-permission-view-channel = View Channel
tools-permission-send-messages = Send Messages

tools-github-target = { $kind ->
    [repository] the repository **{ $target }**
    [organization] the organisation **{ $target }**
    [named] **{ $target }**
    [unusual] a connection with an unusual name
    [hidden] a GitHub connection
   *[waiting] the connection still waiting for GitHub
}
tools-github-choice = { $target } in { $channel }
tools-github-secret-once = I show this secret only now. Copy it before you close this message.

tools-github-added =
    .title = GitHub connected to { $channel }
    .subtitle = Enter the address and the secret in GitHub, and its events show up in the channel.
    .url = Payload URL
    .secret = Secret
    .steps = In GitHub
    .step-open = In the repository or organisation, open **Settings → Webhooks → Add webhook**.
    .step-paste = Paste the payload URL and the secret, and set the content type to `application/json`.
    .step-events = Choose the events: pushes, pull requests, issues, releases and workflow runs, or just everything. Then add the webhook.
    .ping = GitHub pings the address first; { $list } then shows the repository or organisation.

tools-github-list =
    .title = GitHub connections
    .subtitle = Where this server gets GitHub's events.
    .empty = No connections yet. Add one with { $add }.
    .waiting = Waiting for GitHub
    .unusual = Unusual name
    .where = { $kind ->
        [repository] Repository in { $channel }
        [organization] Organisation in { $channel }
       *[other] In { $channel }
    }
    .last-delivery = Last delivery { $time }
    .no-delivery = No delivery yet
    .more = { $count ->
        [one] And { $count } more connection.
       *[other] And { $count } more connections.
    }
    .footer = Add one with { $add }, move or repair one with { $channel }, remove one with { $remove }.

tools-github-status =
    .waiting = Waiting for GitHub's ping; add the webhook in GitHub to finish.
    .active = Active
    .paused = Paused: { $reason }
    .webhook-gone = the webhook I post with was deleted
    .unknown-reason = a reason this version does not know
    .unknown = Unknown status

tools-github-secret =
    .title = New secret
    .subtitle = For { $target } in { $channel }.
    .hint = In GitHub, open the webhook under **Settings → Webhooks**, paste the new secret and save it; the payload URL stays the same. Until then I refuse GitHub's deliveries.

tools-github-channel-set = I now post GitHub's events for { $target } in { $channel }.
    .title = Channel set
    .hint = Nothing changes in GitHub: the payload URL and the secret stay the same.
    .secret-moves = Whoever knows the connection's secret can now post in { $channel } through it; { $command } replaces the secret.
    .old-webhook = I could not delete my old webhook in { $channel }; you can delete it in that channel's settings under Integrations.

tools-github-secret-unchecked = I replaced the secret but could not check that you may see it, so I am not showing it.
    .title = Secret replaced, not shown
    .hint = Someone who may manage webhooks in the connection's channel has to run { $command } again; until then I refuse GitHub's deliveries.

tools-github-secret-gone = The channel for { $target } was deleted, so a new secret is of no use yet.
    .title = Channel deleted
    .hint = Repair the connection with { $command } first.

tools-github-removed = I no longer post GitHub's events for { $target } in { $channel }.
    .title = Connection removed
    .hint = Delete the webhook in GitHub too, under Settings → Webhooks, or GitHub keeps sending to an address that no longer exists.
    .webhook-left = I could not delete my webhook in { $channel }; you can delete it in that channel's settings under Integrations.
    .cleanup-unconfirmed = I could not confirm that this connection's webhook "LibreTools" in { $channel } is gone. Other connections' webhooks have the same name, so delete only this one, in that channel's settings under Integrations.

tools-github-starting = I'm still starting up and don't know this server's channels yet.
    .title = Just a moment
    .hint = Try again in a few seconds.

tools-github-unknown = This server has no such connection.
    .title = Unknown connection
    .hint = Choose one from the list the option offers, or look at { $list }.

tools-github-permissions = In { $channel } I still need these permissions: { $permissions }.
    .title = Missing permissions
    .hint = Give them to me in the channel's settings, or choose another channel.

tools-github-your-permission = In { $channel } you need { $count ->
        [one] the permission
       *[other] the permissions
    } { $permissions } for this.
    .title = Missing permission
    .hint = Someone who may manage webhooks there, or an administrator, can do it.

tools-github-webhook-limit = { $channel } already has as many webhooks as Discord allows.
    .title = Too many webhooks
    .hint = Delete a webhook you no longer need in the channel's settings under Integrations, or choose another channel.

tools-github-problem-webhook-gone = GitHub's events for { $target } no longer arrive in { $channel } because the webhook I posted them with was deleted.
    .title = GitHub events stopped
    .hint = Someone who may manage webhooks in { $channel } can repair this with { $command }, in the same channel or another one. Nothing changes in GitHub.
tools-github-problem-channel-gone = GitHub's events for { $target } are paused because their channel was deleted.
    .title = GitHub events stopped
    .hint = Someone who may manage webhooks can repair this with { $command } in another channel. Nothing changes in GitHub.

tools-github-paused =
    .webhook = { $target } is paused: its webhook was deleted. { $command } repairs it.
    .channel = { $target } is paused: its channel was deleted. { $command } repairs it.
    .other = { $target } is paused for a reason this version does not know.
    .many = { $count } connections are paused. { $list } shows them.
    .unnamed = A connection still waiting for GitHub
    .unusual = A connection with an unusual name
