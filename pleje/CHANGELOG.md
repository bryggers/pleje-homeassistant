# Changelog

## 0.2.0

First release of Pleje as a Home Assistant app.

- Runs Pleje together with its own PostgreSQL 18 database, with a page in the sidebar and automatic sign-in.
- Reads meter values, batteries, and the weather from Home Assistant through the Supervisor. There is nothing to connect.
- Installs the Pleje integration, and Home Assistant discovers the app.
- Takes consistent backups while running, and restores them on the next start.
- Optional direct access on port 3000 for the home screen app and Web Push, with local accounts or OpenID Connect.
