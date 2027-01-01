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
3. Compare the numbers. If they match, choose what to share and select **Erlauben** (allow). Then continue in Home Assistant. The number expires after five minutes.

#### Permissions

New connections start with read access to tasks, devices, batteries and supplies. This is enough for the dashboard, calendar, to-do list and questions in Assist. In Pleje, open **Einstellungen › Schlüssel › Freigaben für Home Assistant** for the relevant key to change any of these settings later. For the app, select **Home Assistant (App)**.

| Setting in Pleje | What it adds |
|---|---|
| Änderungen in Pleje | Complete, postpone, skip and undo tasks, record battery changes, manage stock and orders, and set up connections |
| Namen bei Erledigungen | Who completed a task, in history and live events |
| Kosten im Verlauf | Costs in the history response |
| Notizen in Aufgaben, Kalender und Verlauf | Notes on tasks, calendar events and completed tasks |

All four are off by default. Existing connections keep their permission to make changes. Each setting applies to every client sharing that key. Task titles, device names, rooms and instructions remain visible. Turning off a setting does not remove data already stored in Home Assistant.

Use the current Pleje server for these controls. If your server does not support approval, create a dedicated key under **Einstellungen › Schlüssel** and enter it in step 1. Choose **nur lesen** for read access or **alles** to allow changes. Older servers may send personal details without asking.

#### Connections

To set up either connection below, enable **Änderungen in Pleje**. Choose each connection separately during setup or later under **Configure**. Both are off by default. The integration only offers connections that are missing or broken.

- **Allow Pleje to read states in Home Assistant.** Enter the address at which Pleje can reach Home Assistant. The integration creates a read-only account named Pleje. It can see all states and attributes, devices and areas. It has no general permission to control entities. Pleje uses the data for batteries, meter readings, selected calendars and the weather. It receives forecasts over WebSocket and keeps battery replacements in Pleje. The integration updates its existing accounts to read-only on startup and keeps their tokens. Manually configured accounts and Supervisor connections keep their own permissions.
- **Connect Pleje and Styr with each other.** This is offered if the [Styr integration](https://github.com/sty-re/styr-homeassistant) is set up here as well. Pleje then knows which batteries are in stock, and can put missing ones on the shopping list. Since Pleje 0.2.1, that also works for supplies such as dishwasher tablets.

Turning off **Änderungen in Pleje** later leaves the connection back to Home Assistant in place. Disconnect it separately under **Verbindungen › Home Assistant** in Pleje. Revoking the key in Pleje also removes the connection set up through that key. Removing the integration deletes the account it created.

#### Options

| Option | Default | |
|---|---|---|
| Tasks on the to-do list | Only what is due | Due means overdue or within seven days. You can add what is due within 30 days. |
| One sensor per task | Off | Status, device, due date, days left, last completion and priority |
| One sensor per device | Off | Status, number and names of tasks needing attention, and next due date. Includes devices without tasks. |
| Calendar preview | 90 days | How far ahead the calendar entity looks for its next event. The calendar itself always shows every date. |
| Update interval without live connection | 300 seconds | Only counts while the live connection is down. With it, everything is reloaded every 30 minutes to be safe. |

### Entities

Each Pleje server has one Home Assistant device with 22 entities enabled and two diagnostics disabled by default. Optional sensors use the task or device ID, so renaming it keeps the same entity.

| Entity | |
|---|---|
| To-do list **Tasks** | Due tasks with their date, device, room, interval, and optional note. With changes enabled, checking one off completes it, removing the check mark takes that back within seven days, and changing the due date postpones the task. |
| Calendar **Maintenance** | When tasks are due and when they were done (✓). Overdue tasks are listed today. |
| Sensor **Due tasks** | Overdue and due within seven days |
| Sensor **Overdue tasks** | |
| Sensor **Upcoming tasks** | Due within 30 days |
| Sensor **Tasks due today** | Tasks dated today in Pleje, excluding earlier dates |
| Sensor **Tasks completed today** | Completed maintenance today, excluding skipped tasks and battery replacements |
| Sensor **Next due date** | Earliest known date from today onward, usable as a date in automations |
| Sensor **Devices needing maintenance** | Devices with tasks due today or overdue. Undated tasks use Pleje’s counter status. Each device counts once. |
| Sensor **Next task** | Title, with `device`, `room`, `due_date`, and `days_left` as attributes |
| Sensors **Empty batteries**, **Batteries running low** | Unknown while Pleje gets no data from Home Assistant |
| Sensor **Batteries without a sign of life** | Disabled by default |
| Sensor **Material to order** | Supplies still to order after counting stock and open orders |
| Sensor **Missing material** | Types of supplies missing from stock, including those already ordered. A restock order alone does not count. |
| Sensor **Pending deliveries** | Number of open orders, even if several are for the same item |
| Binary sensor **Pleje connection to Home Assistant** | Whether Pleje can read states from Home Assistant. Off when disconnected or unreachable. |
| Binary sensors **Task overdue**, **Important task overdue** | |
| Binary sensor **Live connection** | Diagnostic, disabled by default |
| Events **Task due**, **Task completed**, **Battery replaced** | See below |
| Button **Put missing batteries on the shopping list** | Requires permission to make changes and a connection to Styr |

Lists in sensor attributes contain up to ten names. With an older Pleje server, the connection status can be unknown. Missing material is also unknown if an open order could just be replenishing stock.

### Events

| Event entity | Event types |
|---|---|
| Task due | `due`, `overdue` |
| Task completed | `manual`, `detected` (Home Assistant values showed that it was done), `skipped` |
| Battery replaced | `manual`, `detected` |

Event attributes include only the data shared by Pleje. With name sharing off, the completion event has no name in `wer`. The same data is fired on the event bus as `pleje_event`, with `event_type` set to `aufgabe_faellig`, `aufgabe_erledigt`, or `batterie_gewechselt`, and with `entry_id` and `instance_id`.

### Actions

The three lookup actions work with read access. Enable **Änderungen in Pleje** for the other actions, editing the to-do list and completing tasks through Assist or Hus.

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
- "What is due in Pleje today?"
- "What maintenance is due this week?"
- "Which maintenance tasks are overdue?"
- "Check off *descale* in Pleje"
- "Mark *replace filter boiler* as done in Pleje"

If more than one task fits, Assist asks which one you mean. Adding the device or the room makes it clear.

For custom sentences, use `PlejeWhatIsDue` with the optional slot `period`. Choose `today`, `week` (today through Sunday) or `overdue`. Pleje supplies the local date. Without a period, Assist also includes due counter tasks without a date. To complete a task, use `PlejeCompleteTask` with the slot `task`.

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
- **Pleje lost its connection to Home Assistant or Styr**: Open **Configure**. You can replace a broken manual connection there. If Pleje runs as an app, the Supervisor manages its connection to Home Assistant. If the integration still offers that step, leave it off. Wait for Home Assistant Core to finish starting, then check **Verbindungen** in Pleje. No additional user or token is needed.
- **If you can see tasks but cannot complete them**, enable **Änderungen in Pleje** for this connection under **Einstellungen › Schlüssel › Freigaben für Home Assistant**. The integration refreshes its permissions when it reconnects.
- **Changes arrive late**: Enable the binary sensor **Live connection**. If it is off, a proxy between Home Assistant and Pleje may be holding back the event stream (`/api/v1/ereignisse`).

For a bug report, download the diagnostics from the menu of the integration. They contain numbers and versions, but no keys and no names of tasks, devices, or people.

### Known limitations

- Tasks and devices are created and edited in Pleje. Home Assistant can only complete, postpone, and skip them, because Pleje has no one-off tasks.
- Tasks that depend on a counter, such as every 200 coffees, have no date. They are missing from the calendar.
- Titles, notes, and messages come from Pleje and are not translated.

### Removal

Delete the entry under **Settings > Devices & services > Pleje**. This revokes the token of the read-only account created by the integration and removes that account. If Pleje is offline or the key only allows reading, also disconnect the old connection under **Verbindungen › Home Assistant** in Pleje. Then remove **Pleje** in the Marketplace, or delete the folder `custom_components/pleje`, and restart Home Assistant.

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

**Freigaben** wählst du beim Bestätigen und später in Pleje unter **Einstellungen › Schlüssel › Freigaben für Home Assistant**. Neue Verbindungen dürfen zuerst nur lesen. Für das Abhaken von Aufgaben, Bestellungen oder das Verbinden mit anderen Apps schalte **Änderungen in Pleje** ein. Namen bei Erledigungen, Kosten und Notizen gibst du einzeln frei.

**Messwerte** bekommst du in Docker über **Konfigurieren › Pleje mit Home Assistant und Styr verbinden**. Die beiden Verbindungen sind einzeln wählbar. Das Lesekonto „Pleje“ sieht alle Zustände und Attribute sowie Geräte und Räume. Es hat keine allgemeinen Steuerrechte. Beim Entfernen der Integration löscht Home Assistant dieses Konto.

**Sensoren** zeigen unter anderem heute fällige und erledigte Aufgaben, die nächste Fälligkeit, fehlendes Material, ausstehende Lieferungen und Geräte mit Wartungsbedarf. Ein weiterer Sensor meldet, ob Pleje die Zustände in Home Assistant lesen kann. Einzelne Sensoren je Aufgabe und Gerät kannst du unter **Konfigurieren** einschalten.

**Assist** versteht zum Beispiel diese Fragen und Anweisungen.

- „Was ist heute in Pleje fällig?“
- „Welche Wartungen stehen diese Woche an?“
- „Was ist in Pleje überfällig?“
- „Hake Entkalken in Pleje ab“

Passt mehr als eine Aufgabe, fragt er nach.

## License

AGPL-3.0-or-later, see [LICENSE](LICENSE). Parts of the app and the integration come from [styr-homeassistant](https://github.com/sty-re/styr-homeassistant), under the same license.
