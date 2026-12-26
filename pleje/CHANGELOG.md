# Changelog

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
