# Changelog

## 0.5.9

Buttons and search are easier to read, especially in dark mode.

- Main buttons stay bold in dark mode and turn grey while waiting.
- ⌘F and Ctrl+F jump to search, also in sheets. A ring shows where you type.
- Swipe buttons stay visible when you reach them with the keyboard.

## 0.5.8

New connections start with read access. Allow changes, names, costs and notes separately in Pleje under **Einstellungen › Schlüssel**. Existing connections keep their permissions.

- See what is due or completed today, the next due date, missing supplies, pending deliveries and devices that need maintenance.
- Ask Assist about today, this week or overdue tasks. Enable individual device and task sensors as needed.
- Use a separate read-only account for measurements and weather in Home Assistant.

## 0.5.7

- If you run Pleje 0.5.7 or later in Docker, enter its address in Home Assistant and leave the API key blank. Open the link, compare the six-digit number in both apps and approve the connection in Pleje. Confirm in Home Assistant within five minutes.

## 0.5.6

- If Styr or Vink was still starting when you opened settings, reopen settings once both apps are running. Pleje looks again right away instead of waiting a minute.
- If you disconnect Pleje in Styr or Vink, **Verbinden** reappears in Pleje even if you leave settings open.
- Pleje rejects requests with a malformed Bearer header even when you are signed in.

## 0.5.5

If you disconnect Pleje in Vink, Pleje stops using the old key. This prevents a false warning in Vink. After you disconnect an app in Pleje, it appears again under **Gefunden** without reloading the page.

On the same Home Assistant, open **Apps** in Vink and select **Verbinden** next to Pleje. If both apps show the same number, select **Erlauben** in Pleje. Existing connections keep working.

## 0.5.4

Pleje and Vink 0.6.5 or later can exchange keys automatically on the same Home Assistant. In Vink, open **Profilbild › Apps** and select **Verbinden** next to Pleje. If both apps show the same number, select **Erlauben** in Pleje.

The Pleje port can stay closed. Existing connections keep working. You do not need to restart Home Assistant to use this feature.

## 0.5.3

- If a connection was broken and you repaired it, Pleje kept showing the error for half a minute. Now it shows the change right away.
- Signing in with OIDC works with Authelia without extra settings on the client. If you fill in the allowed groups, Pleje now asks for them. With Authelia and Pocket ID you had to add `groups` to the scopes before.
- Behind a reverse proxy, 20 wrong passwords from anywhere locked the sign-in for everyone. With `origin` on https, Pleje now counts per device. Your proxy has to send `X-Forwarded-For`.
- A new password also stops the notifications on all other devices. Before, they kept arriving there.
- If you removed someone while one of their requests was still running, they could invite themselves back. That no longer works.
- Without signing in, Pleje accepts at most 100 kB. If it can be reached from the internet, large requests could make it crash before.
- With `log_level: trace`, passwords and keys no longer end up in the log.
- The [full list](https://github.com/bryggers/pleje/blob/main/docs/aenderungsverlauf.md) is in German.

There is nothing to set up. If you use the integration, only one sentence in its setup has changed.

## 0.5.2

- After a restart of Home Assistant, its sensors and the task list are right again within about half a minute. Before, empty batteries could stay "unknown" for up to half an hour, and a task that counts something in Home Assistant could be missing for that long.

There is nothing to set up. The fix is in Pleje itself, the integration has not changed. You don't have to restart Home Assistant for it.

## 0.5.1

- The automation "Notify when an important task becomes overdue" from the README lists the right tasks. Before, the list was empty or one step behind, because the sensors were updated after the binary sensors.
- If you fill in only half of the options for OIDC, Pleje starts without OIDC and says so in the log. The sidebar works, signing in with a password stays off. Before, the whole app stayed down, and the sidebar only showed "502: Bad Gateway".
- With two Styr in one Home Assistant, the setup of the integration shows their addresses if both have the same name.
- Web Push names `https://github.com/bryggers/pleje` as the contact instead of your `origin`. Apple refuses every message if that name only exists at home, for example `https://nas.local:3100`.
- At the direct address, you stay signed in for 90 days without opening Pleje. Before, it could end after 45.
- After a power failure on a slow SD card, Pleje waits up to ten minutes for its database. Before, it gave up after one minute and stayed off.
- If you get a Docker server later, the documentation shows how to move what is in Pleje there. Options and notifications are set up again.

## 0.5.0

Updates Pleje from 0.3.0 to 0.5.0. The database is adjusted on the first start, and there is nothing to set up. Restart Home Assistant once afterward to load the new version of the integration.

- Pleje suggests the devices in your Home Assistant that need care now and then, with their rooms and tasks: the printer, the robot vacuum, the dishwasher. You pick, and one button creates them. If a device says how much is left, such as 187 hours for a brush, the task follows that. You find this under **Geräte › Aus Home Assistant übernehmen**.
- Batteries no longer need the integration Battery Notes. If you do not use it, they show up right after the update, and the sensors for empty and low batteries jump from 0 to the real number. Devices with a rechargeable battery are left out. If you use Battery Notes, you see the same batteries as before, and can add the others.
- If a device reported an empty battery and then went silent, the battery no longer counted as empty after an hour. Now it does until someone replaces it.
- For `origin`, you can paste the address of a page, and for `vapid_subject`, a plain email address is enough. If the app cannot use one of the two values, it ignores it, starts anyway, and says so in the log.
- With `origin` on https and Home Assistant opened over http, signing in to the sidebar with a Pleje account started over again and again. Now it works.
- If the discovered app does not answer yet when you confirm it, it stays listed, and you can try again. If Styr cannot reach Pleje, the setup of the integration says so and why.
- `pleje.get_batteries` returns `meldet` (`leer` or `gut`) for devices that do not report a level.
- The [full list](https://github.com/bryggers/pleje/blob/main/docs/aenderungsverlauf.md) is in German.

## 0.3.0

Updates Pleje from 0.2.1 to 0.3.0. The database stays as it is, and there is nothing to set up. The setup of the integration now also names calendars among the things Pleje may read. Otherwise the integration is unchanged.

- Tasks can follow a calendar from Home Assistant. Taking out the bins is due the day before the collection, with the right bin below the task. If the collection moves, the task moves along. If two people check it off, it counts once.
- On the iPhone, Pleje looks and behaves like an app made for iOS 27. Sheets follow your finger, swiping back only closes the sheet, and each section remembers where you were.
- Without a network connection, Pleje keeps showing what was there last, with the time. Before, an empty error page took its place, without a way back.
- VoiceOver says what happened after you check off a task, and continues with the next one.
- The history goes back to the first entry. Before, it ended after 500, and the totals only counted those.
- On the iPhone, tapping a notification opens the right page even if Pleje is already open. This needs iOS 18.4 or newer, and [direct access](https://github.com/bryggers/pleje-homeassistant/blob/main/pleje/DOCS.md#direct-access).
- The [full list](https://github.com/bryggers/pleje/blob/main/docs/aenderungsverlauf.md) is in German.

## 0.2.1

Updates Pleje from 0.2.0 to 0.2.1. The database is adjusted on the first start, and there is nothing to set up. The integration is unchanged.

- Notifications could not be turned on in 0.2.0. Now they can. They still need [direct access](https://github.com/bryggers/pleje-homeassistant/blob/main/pleje/DOCS.md#direct-access).
- New notification at 7 p.m. if a daily or weekly task is still open. Whoever already gets the weekly notification gets this one too, and can turn it off in the settings of Pleje.
- Supplies such as dishwasher tablets can go down with every run of a machine. Pleje reminds you when they run low, and puts them on the shopping list in Styr if you tap a button.
- Weekly tasks can have a fixed day of the week. Daily ones are simply due again the next day instead of overdue, unless they are marked as important.
- `/metrics` for Prometheus, with a key from Pleje.
- About 90 bugs are fixed. A new battery entered by hand counted as full forever, a double tap also completed the next task, and a mistyped year could take down every page. The [list](https://github.com/bryggers/pleje/blob/main/docs/aenderungsverlauf.md) is in German.

## 0.2.0

First release of Pleje as a Home Assistant app.

- Runs Pleje together with its own PostgreSQL 18 database, with a page in the sidebar and automatic sign-in.
- Reads meter values, batteries, and the weather from Home Assistant through the Supervisor. There is nothing to connect.
- Installs the Pleje integration, and Home Assistant discovers the app.
- Takes consistent backups while running, and restores them on the next start.
- Optional direct access on port 3000 for the home screen app and Web Push, with local accounts or OpenID Connect.
