# Pleje

Pleje keeps track of what in and around your home needs care, and when: filters, descaling, smoke detectors, batteries, the hedge. This app runs Pleje together with its own PostgreSQL database.

## Getting started

1. Install and start the app.
2. Open **Pleje** in the sidebar. You are signed in with your Home Assistant account.
3. Pick a few devices from the templates, or create your own.

To use Pleje in automations, on dashboards, and with Assist, also set up the integration:

1. Restart Home Assistant once. The app has copied the integration into your configuration folder, and Home Assistant finds it with the next start.
2. Go to **Settings > Devices & services**. **Pleje** is listed as discovered, and you only have to confirm it.

If you manage the integration with the Marketplace, turn off `install_integration` before that.

## What Pleje gets from Home Assistant

The app may use the API of Home Assistant, so there is nothing to connect:

- **Meter values:** Tasks can depend on a sensor, for example after 60 cycles of the dishwasher or when a filter is at 90 %.
- **Calendars:** Tasks can be due some days before every event in a calendar, for example taking out the bins the day before the collection.
- **Batteries:** Install the integration [Battery Notes](https://github.com/andrew-codechimp/HA-Battery-Notes) to see all batteries with their type and level.
- **Weather:** Tasks can wait for a dry day, or come before the first frost.

If you use [Styr](https://github.com/sty-re/styr-homeassistant) as well, connect the two in either app or while setting up the integration. Pleje then knows which batteries are in stock and puts missing ones on the shopping list.

## Direct access

Without an open port, Pleje is only reachable through Home Assistant. That is enough for most people. You need direct access for

- the app on the home screen of an iPhone or iPad,
- the weekly and the evening notification (Web Push),
- the QR stickers for devices,
- invitation links for people without a Home Assistant account.

1. Under **Configuration > Network**, assign a host port to `3000/tcp`.
2. Put a reverse proxy with HTTPS in front of it that sends `X-Forwarded-Proto` and `X-Forwarded-Host`.
3. Enter the public address as `origin`.

The page in the sidebar keeps working.

## Options

| Option | Default | |
|---|---|---|
| `household_name` | | Shown in Home Assistant |
| `ha_ingress_registration` | `all` | `all`: everyone who opens Pleje in the sidebar gets an account. `invited`: only the first person, everyone else needs an invitation |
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
- **Someone sees "Noch kein Zugang":** Set `ha_ingress_registration` to `all`, or invite the person under **Einstellungen > Personen**. If the person was removed there, only an invitation lets them in again.

Pleje itself is in German.
