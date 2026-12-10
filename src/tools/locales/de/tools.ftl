bot-description = Werkzeuge, die dein Server einmal einrichtet und dann laufen lässt, angefangen mit einem Feed von GitHub.

privacy-category-github-connections = { $count ->
    [one] { $count } GitHub-Verbindung
   *[other] { $count } GitHub-Verbindungen
}

tools-cmd-github =
    .name = github
    .description = Poste die Events eines GitHub-Repositorys oder einer Organisation in einem Kanal
tools-cmd-github-add =
    .name = hinzufügen
    .description = Verbinde GitHub mit einem Kanal und erhalte die Adresse und das Secret für GitHub
tools-cmd-github-add-channel =
    .name = kanal
    .description = Der Kanal, in dem die Events von GitHub gepostet werden
tools-cmd-github-list =
    .name = liste
    .description = Zeige die GitHub-Verbindungen dieses Servers
tools-cmd-github-channel =
    .name = kanal
    .description = Poste eine GitHub-Verbindung in einem anderen Kanal oder repariere sie in ihrem eigenen
tools-cmd-github-channel-channel =
    .name = kanal
    .description = Der Kanal, in dem die Verbindung ab jetzt postet
tools-cmd-github-remove =
    .name = entfernen
    .description = Poste die Events einer GitHub-Verbindung nicht mehr
tools-cmd-github-secret =
    .name = secret
    .description = Ersetze das Secret einer GitHub-Verbindung, etwa wenn es bekannt geworden ist
tools-cmd-github-connection =
    .name = verbindung
    .description = Die Verbindung, nach ihrem Repository oder ihrer Organisation und ihrem Kanal

tools-permission-manage-webhooks = Webhooks verwalten
tools-permission-view-channel = Kanäle ansehen
tools-permission-send-messages = Nachrichten senden

tools-github-target = { $kind ->
    [repository] das Repository **{ $target }**
    [organization] die Organisation **{ $target }**
    [named] **{ $target }**
    [unusual] eine Verbindung mit einem ungewöhnlichen Namen
    [hidden] eine GitHub-Verbindung
   *[waiting] die Verbindung, die noch auf GitHub wartet,
}
tools-github-choice = { $target } in { $channel }
tools-github-secret-once = Dieses Secret zeige ich nur jetzt. Kopiere es, bevor du diese Nachricht schließt.

tools-github-added =
    .title = GitHub mit { $channel } verbunden
    .subtitle = Trage die Adresse und das Secret in GitHub ein, dann erscheinen die Events im Kanal.
    .url = Payload URL
    .secret = Secret
    .steps = In GitHub
    .step-open = Öffne im Repository oder in der Organisation **Settings → Webhooks → Add webhook**.
    .step-paste = Füge die Payload URL und das Secret ein und stelle den Content type auf `application/json`.
    .step-events = Wähle die Events: Pushes, Pull Requests, Issues, Releases und Workflow Runs, oder einfach alle. Dann füge den Webhook hinzu.
    .ping = GitHub pingt die Adresse zuerst an; danach zeigt { $list } das Repository oder die Organisation.

tools-github-list =
    .title = GitHub-Verbindungen
    .subtitle = Woher dieser Server die Events von GitHub bekommt.
    .empty = Noch keine Verbindungen. Füge eine mit { $add } hinzu.
    .waiting = Wartet auf GitHub
    .unusual = Ungewöhnlicher Name
    .where = { $kind ->
        [repository] Repository in { $channel }
        [organization] Organisation in { $channel }
       *[other] In { $channel }
    }
    .last-delivery = Letzte Lieferung { $time }
    .no-delivery = Noch keine Lieferung
    .more = { $count ->
        [one] Und { $count } weitere Verbindung.
       *[other] Und { $count } weitere Verbindungen.
    }
    .footer = Füge eine mit { $add } hinzu, verlege oder repariere eine mit { $channel }, entferne eine mit { $remove }.

tools-github-status =
    .waiting = Wartet auf den Ping von GitHub; füge den Webhook in GitHub hinzu, um fertig zu werden.
    .active = Aktiv
    .paused = Pausiert: { $reason }
    .webhook-gone = Der Webhook, mit dem ich poste, wurde gelöscht
    .unknown-reason = ein Grund, den diese Version nicht kennt
    .unknown = Unbekannter Status

tools-github-secret =
    .title = Neues Secret
    .subtitle = Für { $target } in { $channel }.
    .hint = Öffne in GitHub den Webhook unter **Settings → Webhooks**, füge das neue Secret ein und speichere; die Payload URL bleibt gleich. Bis dahin lehne ich die Lieferungen von GitHub ab.

tools-github-channel-set = Ich poste die Events von GitHub für { $target } jetzt in { $channel }.
    .title = Kanal festgelegt
    .hint = In GitHub ändert sich nichts: Die Payload URL und das Secret bleiben gleich.
    .secret-moves = Wer das Secret der Verbindung kennt, kann darüber jetzt in { $channel } posten; { $command } ersetzt das Secret.
    .old-webhook = Meinen alten Webhook in { $channel } konnte ich nicht löschen; du kannst ihn in den Einstellungen dieses Kanals unter Integrationen löschen.

tools-github-secret-unchecked = Ich habe das Secret ersetzt, konnte aber nicht prüfen, ob du es sehen darfst, und zeige es deshalb nicht.
    .title = Secret ersetzt, nicht gezeigt
    .hint = Wer im Kanal der Verbindung Webhooks verwalten darf, muss { $command } noch einmal ausführen; bis dahin lehne ich die Lieferungen von GitHub ab.

tools-github-secret-gone = Der Kanal für { $target } wurde gelöscht, deshalb nützt ein neues Secret noch nichts.
    .title = Kanal gelöscht
    .hint = Repariere die Verbindung zuerst mit { $command }.

tools-github-removed = Ich poste die Events von GitHub für { $target } in { $channel } nicht mehr.
    .title = Verbindung entfernt
    .hint = Lösche den Webhook auch in GitHub unter Settings → Webhooks, sonst sendet GitHub weiter an eine Adresse, die es nicht mehr gibt.
    .webhook-left = Meinen Webhook in { $channel } konnte ich nicht löschen; du kannst ihn in den Einstellungen dieses Kanals unter Integrationen löschen.
    .cleanup-unconfirmed = Ich konnte nicht bestätigen, dass der Webhook „LibreTools“ dieser Verbindung in { $channel } gelöscht ist. Die Webhooks anderer Verbindungen heißen genauso, lösche deshalb nur diesen, in den Einstellungen des Kanals unter Integrationen.

tools-github-starting = Ich starte gerade noch und kenne die Kanäle dieses Servers noch nicht.
    .title = Einen Moment
    .hint = Versuche es in ein paar Sekunden noch einmal.

tools-github-unknown = Dieser Server hat keine solche Verbindung.
    .title = Unbekannte Verbindung
    .hint = Wähle eine aus der Liste, die die Option anbietet, oder sieh in { $list } nach.

tools-github-permissions = In { $channel } fehlen mir noch diese Rechte: { $permissions }.
    .title = Fehlende Rechte
    .hint = Gib sie mir in den Einstellungen des Kanals oder wähle einen anderen Kanal.

tools-github-your-permission = In { $channel } brauchst du dafür { $count ->
        [one] das Recht
       *[other] die Rechte
    } { $permissions }.
    .title = Fehlendes Recht
    .hint = Das kann jemand tun, der dort Webhooks verwalten darf, oder ein Admin.

tools-github-webhook-limit = { $channel } hat schon so viele Webhooks, wie Discord erlaubt.
    .title = Zu viele Webhooks
    .hint = Lösche einen Webhook, den du nicht mehr brauchst, in den Einstellungen des Kanals unter Integrationen, oder wähle einen anderen Kanal.

tools-github-problem-webhook-gone = Die Events von GitHub für { $target } kommen in { $channel } nicht mehr an, weil der Webhook gelöscht wurde, mit dem ich sie gepostet habe.
    .title = GitHub-Events gestoppt
    .hint = Wer in { $channel } Webhooks verwalten darf, kann das mit { $command } reparieren, im selben oder in einem anderen Kanal. In GitHub ändert sich nichts.
tools-github-problem-channel-gone = Die Events von GitHub für { $target } sind pausiert, weil ihr Kanal gelöscht wurde.
    .title = GitHub-Events gestoppt
    .hint = Wer Webhooks verwalten darf, kann das mit { $command } in einem anderen Kanal reparieren. In GitHub ändert sich nichts.

tools-github-paused =
    .webhook = { $target } ist pausiert: Der Webhook wurde gelöscht. { $command } repariert das.
    .channel = { $target } ist pausiert: Der Kanal wurde gelöscht. { $command } repariert das.
    .other = { $target } ist pausiert, aus einem Grund, den diese Version nicht kennt.
    .many = { $count } Verbindungen sind pausiert. { $list } zeigt sie.
    .unnamed = Eine Verbindung, die noch auf GitHub wartet,
    .unusual = Eine Verbindung mit einem ungewöhnlichen Namen
