# Pleje

Pleje keeps track of what in and around your home needs care, and when: filters, descaling, smoke detectors, batteries, the hedge. This app runs Pleje together with its own PostgreSQL database.

## Getting started

1. Install the app, turn on **Show in sidebar**, and start it.
2. Open **Pleje** in the sidebar. You are signed in with your Home Assistant account.
3. Pick a few devices from the templates, or create your own.

To use Pleje in automations, on dashboards, and with Assist, also set up the integration:

1. Restart Home Assistant once. The app has copied the integration into your configuration folder, and Home Assistant finds it with the next start.
2. Go to **Settings > Devices & services**. **Pleje** is listed as discovered, and you only have to confirm it.

If you manage the integration with the Marketplace, turn off `install_integration` before that.

An update of the app can bring a new version of the integration. Restart Home Assistant once afterward. Until then it keeps using the old one. The log of the app says whether the integration was replaced.

## What Pleje gets from Home Assistant

The app may use the API of Home Assistant, so there is nothing to connect:

- **Meter values:** Tasks can depend on a sensor, for example after 60 cycles of the dishwasher or when a filter is at 90 %.
- **Calendars:** Tasks can be due some days before every event in a calendar, for example taking out the bins the day before the collection.
- **Batteries:** Install the integration [Battery Notes](https://github.com/andrew-codechimp/HA-Battery-Notes) to see all batteries with their type and level.
- **Weather:** Tasks can wait for a dry day, or come before the first frost.

If you use [Styr](https://github.com/sty-re/styr-homeassistant) as well, connect the two in either app or while setting up the integration. Pleje then knows which batteries are in stock and puts missing ones on the shopping list.

## Direct access

Without an open port, Pleje is only reachable through Home Assistant. That is enough for most people. You need direct access for

- a connection from Styr or Vink running in Docker outside Home Assistant,
- the app on the home screen of an iPhone or iPad,
- the weekly and the evening notification (Web Push),
- the QR stickers for devices,
- invitation links for people without a Home Assistant account.

1. Under **Configuration > Network**, turn on **Show disabled ports** and assign a host port to `3000/tcp`.
2. Put a reverse proxy with HTTPS in front of it that sends `X-Forwarded-Proto` and `X-Forwarded-Host`.
3. Under **Options**, turn on **Show unused optional configuration options** and enter the public address as **Public origin URL (optional)** (`origin`).

The page in the sidebar keeps working. Your account there has no password and
does not work at the direct address. Once `origin` is set, invite yourself under
**Einstellungen > Personen** and open the link to create a second account with a
password. OpenID Connect creates a second account as well. Notifications and
personal settings belong to the account you are signed in with.

For a Docker peer on your trusted LAN, you can also assign host port `3100`
and set `origin` to the LAN address of the Home Assistant host, for example
`http://192.168.1.20:3100`. Restart the app after changing the settings.
Do not expose that port to the internet. Prefer HTTPS whenever possible.
A Docker peer cannot normally resolve the Supervisor hostname or use your
personal sidebar URL. If only one direction works, verify that both servers
can reach each other and retry in the integration or in Pleje.

For `origin`, only the scheme (`http` or `https`), host and port count.
Anything after them is ignored, so you can paste the address from your
browser. A sidebar URL does not work, because it belongs to Home Assistant.
With a wrong address, direct access and invitation links do not work. Newer
versions of the app ignore an address they cannot use, such as a sidebar URL,
and say so in the log.

Home Assistant discovery always uses the internal host and port `3000`.
If discovery fails, the server stays available and the log says so. Check the
Supervisor and restart the app to try again.

If `/config/custom_components/pleje` holds something of your own, back it up
and turn off `install_integration` before you start the app. Depending on its
version, the installer replaces a directory it cannot identify. If the
Marketplace manages the integration, turn off `install_integration` as well.

## Options

Home Assistant hides most options without a value until you turn on **Show unused optional configuration options**.

| Option | Default | |
|---|---|---|
| `household_name` | | Shown in Home Assistant |
| `ha_ingress_registration` | `all` | `all`: everyone who opens Pleje in the sidebar gets an account. `invited`: only the first person. Everyone else needs a separate Pleje account, created from an invitation link at the public address |
| `local_accounts` | `auto` | Sign-in with user name and password for direct access. `auto` turns it on unless OpenID Connect is set up |
| `origin` | | Public address for direct access, for example `https://pleje.example.com` |
| `vapid_subject` | | Contact for Web Push, for example `mailto:admin@example.com` |
| `oidc_issuer`, `oidc_client_id`, `oidc_client_secret` | | OpenID Connect for direct access. Leave the secret empty for a public client with PKCE |
| `oidc_name` | `SSO` | Label of the sign-in button |
| `oidc_scopes` | | Separated by spaces, has to contain `openid` |
| `oidc_registration` | `invited` | Who may create an account through OpenID Connect |
| `oidc_groups`, `oidc_emails` | | Groups, addresses, or domains (`@example.com`) that may create an account without an invitation |
| `install_integration` | `true` | Copies the integration to `/config/custom_components/pleje` if it is missing or older |
| `log_level` | `info` | |

## Backup

The app is part of every Home Assistant backup. Before each one, it writes a consistent copy of its database, and after a restore it loads that copy on the next start. The database it replaces is kept until the app has started once more. If a backup breaks off halfway, the copy stays behind, but the app notices that it is outdated and leaves the database alone.

## Troubleshooting

- **The integration is not discovered:** Restart Home Assistant once after the first start of the app. The log of the app says whether the integration was copied.
- **No batteries:** They come from the integration Battery Notes.
- **The app does not start after a restore:** The log says "The backup could not be loaded". Restore another backup of the app.
- **Someone sees "Noch kein Zugang" or "Nicht mehr im Haushalt":** If the person was removed, anyone still in the household can bring them back under **Einstellungen > Personen**. No option lets removed people in again. Everyone else gets in when `ha_ingress_registration` is set to `all`. An invitation does not open the sidebar for a Home Assistant account. It creates a separate account for signing in at the direct address, and in the sidebar if Home Assistant is opened over https.

Pleje itself is in German.
