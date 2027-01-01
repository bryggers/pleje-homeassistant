<p align="center">
  <img src="https://raw.githubusercontent.com/bryggers/pleje-homeassistant/main/custom_components/pleje/brand/icon.png" width="88" alt="Pleje for Home Assistant">
</p>

<h1 align="center">Pleje for Home Assistant</h1>

[Pleje](https://github.com/bryggers/pleje) is a self-hosted app for the care of a house and everything in it: what has to be serviced when, which batteries are running low, and which consumables are missing. This repository brings it to Home Assistant in two parts that work together or on their own:

| | What it does | Needs |
|---|---|---|
| **App** | Runs Pleje with its own database inside Home Assistant, with a page in the sidebar | Home Assistant OS or Supervised |
| **Integration** | Brings the tasks into Home Assistant: to-do list, calendar, sensors, events, actions, Assist | Pleje, as the app or on any other server |

[Deutsche Kurzfassung](#deutsch)

## The app

[![Add Pleje to Home Assistant](https://my.home-assistant.io/badges/supervisor_addon.svg)](https://my.home-assistant.io/redirect/supervisor_addon/?addon=58ade7f9_pleje&repository_url=https%3A%2F%2Fgithub.com%2Fbryggers%2Fpleje-homeassistant)

Without the button: under **Settings > Apps > App store**, open the menu (⋮), select **Repositories**, and add `https://github.com/bryggers/pleje-homeassistant`. Then install **Pleje**, turn on **Show in sidebar**, and start it.

Pleje reads devices, meter values, calendars, batteries, and the weather through the Supervisor, so there is nothing to connect. The app also installs the integration. Restart Home Assistant once, and it is listed as discovered under **Settings > Devices & services**.

If [Vink](https://github.com/bryggers/vink-homeassistant) runs on the same Home Assistant, [connect it to Pleje](pleje/DOCS.md#connect-vink) to get alerts for overdue tasks. Compare the numbers in the two apps and approve the request in Pleje. The apps exchange keys automatically.

If you see **Update available** without an **Update** button just after installing Pleje, restart Home Assistant once. Then open **Settings > Apps > Pleje** again. Select **Update** and keep a backup of the previous version.

Options, direct access from your phone, and backups are described in the [documentation of the app](pleje/DOCS.md).

## The integration

### What you can do with it

- See due tasks as a to-do list, check them off, and move their dates.
- Get a notification when an important task is overdue, or when a battery is empty.
- Let Home Assistant complete a task on its own, for example when someone scans an NFC tag at the boiler.
- Ask Assist what is due, and check off a task by voice.
- Let Pleje suggest devices from Home Assistant and read meter values, calendars, batteries, and the weather, without creating a token by hand.

Changes in Pleje arrive in Home Assistant right away through a live connection. If that is interrupted, the integration asks Pleje every five minutes instead.

### Requirements

- Home Assistant 2026.12 or newer
- Pleje 0.2 or newer. If you run it as an app, skip the rest and only confirm the discovered integration.

<!-- ha-marketplace:exclude-start -->
### Installation

#### With the Marketplace

[![Open this integration in the Marketplace of your Home Assistant.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=bryggers&repository=pleje-homeassistant&category=integration)

Or without the button:

1. Go to **Settings > Marketplace** and select **Add from link**.
2. Enter `https://github.com/bryggers/pleje-homeassistant` and select **Add**. The Marketplace asks you to connect GitHub first if you haven't done that yet.
3. Open **Pleje** in the list and install it.

#### By hand

Copy `custom_components/pleje` into the folder `custom_components` of your Home Assistant configuration, and restart Home Assistant.

<!-- ha-marketplace:exclude-end -->
### Setup

Go to **Settings > Devices & services > Add integration**, and select **Pleje**. If you run Pleje as a Home Assistant app, it is discovered, and you only have to confirm it.

If you already run Pleje on your own server, for example in Docker, you can connect without copying a key.

1. Enter the address Home Assistant uses to reach Pleje, for example `https://pleje.example.net`. Leave **API key** blank.
2. Open the link in Home Assistant. If you use a different address in your browser, open Pleje there and enter the six-digit number under **Home Assistant**.
3. Compare the numbers. Only if they match, select **Erlauben** (allow) in Pleje. Then continue in Home Assistant. The number expires after five minutes.

If your version of Pleje does not support approval, update it or enter an API key starting with `pleje_` in step 1. Create it in Pleje under **Einstellungen › Schlüssel** (settings, keys). Set **Darf** (may) to **alles** (everything, scope `haushalt`). With **nur lesen** (read only, scope `lesen`), every change ends in an error message.

#### Connections

After that, the setup offers the connections your Pleje server does not have yet. Untick whatever you do not want. You find the same step later under **Configure**, as long as there is something left to connect.

- **Pleje may read from Home Assistant.** The integration creates a user called "Pleje" that is not an administrator, and gives Pleje an access token for it. Pleje needs an address at which it reaches Home Assistant. The suggestion usually fits, but a Pleje server in another network may need a different one. The user is deleted together with the integration, and the token stops working. A user without administrator rights can still see and control all entities, because Home Assistant has no finer rights for tokens.
- **Connect Pleje and Styr with each other.** This is offered if the [Styr integration](https://github.com/sty-re/styr-homeassistant) is set up here as well. Pleje then knows which batteries are in stock, and can put missing ones on the shopping list. Since Pleje 0.2.1, that also works for supplies such as dishwasher tablets.

#### Options

| Option | Default | |
|---|---|---|
| Tasks on the to-do list | Only what is due | Due means overdue or within seven days. You can add what is due within 30 days. |
| Calendar preview | 90 days | How far ahead the calendar entity looks for its next event. The calendar itself always shows every date. |
| Update interval without live connection | 300 seconds | Only counts while the live connection is down. With it, everything is reloaded every 30 minutes to be safe. |

### Entities

Everything belongs to one device per Pleje server.

| Entity | |
|---|---|
| To-do list **Tasks** | Due tasks with their date, device, room, interval, and note. Checking one off completes it, removing the check mark takes that back within seven days, and changing the due date postpones the task. |
| Calendar **Maintenance** | When tasks are due and when they were done (✓). Overdue tasks are listed today. |
| Sensor **Due tasks** | Overdue and due within seven days |
| Sensor **Overdue tasks** | |
| Sensor **Upcoming tasks** | Due within 30 days |
| Sensor **Next task** | Title, with `device`, `room`, `due_date`, and `days_left` as attributes |
| Sensors **Empty batteries**, **Batteries running low** | Unknown while Pleje gets no data from Home Assistant |
| Sensor **Batteries without a sign of life** | Disabled by default |
| Sensor **Material to order** | |
| Binary sensors **Task overdue**, **Important task overdue** | |
| Binary sensor **Live connection** | Diagnostic, disabled by default |
| Events **Task due**, **Task completed**, **Battery replaced** | See below |
| Button **Put missing batteries on the shopping list** | Only available while Pleje is connected to Styr |

The sensors that count something list up to ten names in an attribute (`tasks`, `batteries`, or `material`).

### Events

| Event entity | Event types |
|---|---|
| Task due | `due`, `overdue` |
| Task completed | `manual`, `detected` (Home Assistant values showed that it was done), `skipped` |
| Battery replaced | `manual`, `detected` |

All details from Pleje are attributes of the event entity. The same data is fired on the event bus as `pleje_event`, with `event_type` set to `aufgabe_faellig`, `aufgabe_erledigt`, or `batterie_gewechselt`, and with `entry_id` and `instance_id`.

### Actions

| Action | |
|---|---|
| `pleje.complete_task` | Complete a task by `task_id` or `title`, with `device` if several tasks have the same title. Optional: `date`, `note`, `cost`, `deduct_material` |
| `pleje.undo_completion` | Take back a completed or skipped task by its `completion_id` |
| `pleje.snooze_task` | Postpone a task `until` a date. Without a date, the original one counts again |
| `pleje.skip_task` | Skip a task once |
| `pleje.battery_replaced` | Record a new battery by `battery_id` or `name` |
| `pleje.set_material_stock` | Record the counted `stock` of a material by `material_id` or `name` |
| `pleje.order_material` | Record an order by `material_id` or `name`, optionally with a `quantity` |
| `pleje.order_arrived` | Add an order to the stock by `order_id`. A `material_id` or `name` works as well if only one order of it is on its way |
| `pleje.get_tasks` | Return tasks, optionally filtered by `status` |
| `pleje.get_batteries` | Return batteries and missing cells |
| `pleje.get_material` | Return material with its stock, the device it is for, and open orders |

With more than one Pleje server, also set `entry_id`. The responses contain the fields of the Pleje API, which are in German. If a name is ambiguous, the action fails and lists all matches with their IDs.

[Hus](https://github.com/bryggers/hus) uses `pleje.get_tasks` and `pleje.get_material` to show tasks and supplies on the device page. When you check off a task in Hus, it calls `pleje.complete_task`. If you undo it, Hus calls `pleje.undo_completion`.

### Assist

These sentences work with the assistant built into Home Assistant, in English and German:

- "What maintenance is due?"
- "What's due in Pleje?"
- "Check off *descale* in Pleje"
- "Mark *replace filter boiler* as done in Pleje"

If more than one task fits, Assist asks which one you mean. Adding the device or the room makes it clear.

For your own sentences there are the intents `PlejeWhatIsDue` and `PlejeCompleteTask` (with the slot `task`).

### Examples

Entity IDs depend on your language and on the name of your household in Pleje, so adjust them.

Notify when an important task becomes overdue:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.pleje_important_task_overdue
    from: "off"
    to: "on"
actions:
  - action: notify.notify
    data:
      message: >
        Overdue: {{ state_attr('sensor.pleje_overdue_tasks', 'tasks') | join(', ') }}
```

Complete a task with an NFC tag:

```yaml
triggers:
  - trigger: tag
    tag_id: boiler-filter
actions:
  - action: pleje.complete_task
    data:
      title: Replace filter
      device: Boiler
```

### Troubleshooting

- **"There is no Pleje at this address"**: Something else answers there, or the server is too old and has no `/api/v1/` yet.
- **"Pleje did not reach Home Assistant at this address"**: The address has to work from the Pleje server, not from your browser. If Pleje runs in a container, `localhost` and names ending in `.local` do not work there.
- **Pleje lost its connection to Home Assistant or Styr**: Open **Configure**. You can replace a broken manual connection there. If Pleje runs as an app, the Supervisor manages its connection to Home Assistant. If the integration still offers that step, untick it. Wait for Home Assistant Core to finish starting, then check **Verbindungen** in Pleje. No additional user or token is needed.
- **"The API key for Pleje may only read"**: Create a key in Pleje that may do **alles** (everything, scope `haushalt`), and enter it under **Reconfigure**.
- **Changes arrive late**: Enable the binary sensor **Live connection**. If it is off, a proxy between Home Assistant and Pleje may be holding back the event stream (`/api/v1/ereignisse`).

For a bug report, download the diagnostics from the menu of the integration. They contain numbers and versions, but no keys and no names of tasks, devices, or people.

### Known limitations

- Tasks and devices are created and edited in Pleje. Home Assistant can only complete, postpone, and skip them, because Pleje has no one-off tasks.
- Tasks that depend on a counter, such as every 200 coffees, have no date. They are missing from the calendar.
- Titles, notes, and messages come from Pleje and are not translated.

### Removal

Delete the entry under **Settings > Devices & services > Pleje**. This also deletes the user "Pleje" and tells the server to forget Home Assistant. If Pleje cannot be reached at that moment, disconnect Home Assistant there by hand. Then remove **Pleje** in the Marketplace, or delete the folder `custom_components/pleje`, and restart Home Assistant.

A connection between Pleje and Styr stays, because both talk to each other directly. You can disconnect them in either app. If Home Assistant has set it up, it also ends when you revoke the key "Home Assistant" in Pleje. Then connect the two again in Pleje.

## Development

```shell
python3.14 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
ruff check . && ruff format --check . && mypy
pytest -n auto --cov
```

## Deutsch

Pleje ist eine selbst gehostete App für die Pflege von Haus und Technik: was wann zu warten ist, welche Batterien schwach werden und welches Material fehlt. Hier liegen die App für Home Assistant und die Integration, beide mit deutscher Oberfläche.

**Als App:** Läuft Home Assistant OS, installierst du Pleje über den Knopf oben direkt dort, mit eigener Datenbank und einer Seite in der Seitenleiste. Schalte dort **In Seitenleiste anzeigen** ein und starte die App. Zählerstände, Kalender, Batterien und Wetter sind sofort da, und Pleje schlägt vor, welche Geräte es übernehmen kann. Danach Home Assistant einmal neu starten und die entdeckte Integration bestätigen.

Läuft [Vink](https://github.com/bryggers/vink-homeassistant) auf demselben Home Assistant, tippe in Vink unter **Profilbild › Apps** bei Pleje auf **Verbinden**. Zeigen beide Apps dieselbe Zahl, tippe in Pleje auf **Erlauben**. Die Apps tauschen ihre Schlüssel selbst aus. Der Pleje-Port kann geschlossen bleiben.

Steht gleich nach der Installation **Update verfügbar**, aber **Aktualisieren** fehlt, starte Home Assistant einmal neu. Öffne **Einstellungen › Apps › Pleje** erneut. Tippe auf **Aktualisieren** und schalte **Backup der letzten Version behalten** ein.

**Mit eigenem Server:** Unter **Einstellungen > Marketplace** auf **Über Link hinzufügen** tippen, `https://github.com/bryggers/pleje-homeassistant` eintragen und **Pleje** installieren. Dann unter **Einstellungen > Geräte & Dienste** die Integration **Pleje** hinzufügen. Gib die Adresse deines Pleje-Servers ein und lass das Schlüsselfeld leer.

Öffne den Link in Home Assistant. Nutzt du im Browser eine andere Adresse, öffne Pleje dort und gib unter **Home Assistant** die sechsstellige Zahl ein. Vergleiche die Zahlen. Tippe nur bei gleicher Zahl in Pleje auf **Erlauben** und gehe dann in Home Assistant weiter. Die Zahl gilt fünf Minuten.

Bei älteren Versionen kannst du stattdessen einen Schlüssel eingeben. Den legst du in Pleje unter **Einstellungen › Schlüssel** an, er muss **alles** dürfen.

**Verbinden:** Bei der Einrichtung kannst du Pleje erlauben, Geräte, Zählerstände, Kalender, Batterien und Wetter aus Home Assistant zu lesen. Dafür entsteht ein eigener Benutzer „Pleje“ ohne Administratorrechte, der mit der Integration wieder verschwindet. Ist auch Styr eingerichtet, lassen sich beide im selben Schritt verbinden. Nachholen kannst du beides über **Konfigurieren**. Fehlende Batterien setzt du dann in Pleje per Tipp auf die Einkaufsliste in Styr, seit 0.2.1 auch Material wie Spülmaschinentabs.

**Benutzen:** Fällige Aufgaben stehen auf einer To-do-Liste. Abhaken erledigt sie, ein neues Datum verschiebt sie, und das Entfernen des Häkchens nimmt das Erledigen zurück. Dazu kommen ein Kalender, Sensoren, Ereignisse und Aktionen für Automationen. Dem Sprachassistenten kannst du zum Beispiel sagen:

- „Was steht an der Pflege an?“
- „Welche Wartung ist fällig?“
- „Hake Entkalken in Pleje ab“

Passt mehr als eine Aufgabe, fragt er nach.

## License

AGPL-3.0-or-later, see [LICENSE](LICENSE). Parts of the app and the integration come from [styr-homeassistant](https://github.com/sty-re/styr-homeassistant), under the same license.
