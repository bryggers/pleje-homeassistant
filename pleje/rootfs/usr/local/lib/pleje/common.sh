#!/usr/bin/env bash
# Shared helper functions for Pleje Home Assistant app scripts.

pleje_set_log_level() {
    local level="info"
    if bashio::config.has_value 'log_level'; then
        level="$(bashio::config 'log_level')"
    fi
    # With trace, bashio itself logs every option it reads, including passwords and keys.
    if [[ "${level}" == "trace" ]]; then
        level="debug"
    fi
    bashio::log.level "${level}"
}

# Prints a field of this app as the Supervisor sees it, for example "slug" or
# "hostname". Prints nothing if there is no Supervisor to ask.
pleje_self_info() {
    [[ -n "${SUPERVISOR_TOKEN:-}" ]] || return 0
    curl --fail --silent --max-time 10 \
        -H "Authorization: Bearer ${SUPERVISOR_TOKEN}" \
        "${SUPERVISOR_API:-http://supervisor}/addons/self/info" 2>/dev/null \
        | jq -r --arg field "$1" '.data[$field] | strings | select(length > 0)' 2>/dev/null || true
}

# Does the dump come with a backup that has just been restored? Home Assistant
# copies the running cluster right after the dump, so its files look like those
# of a running server and are as old as the dump. A dump that stayed behind
# because a backup broke off sits next to a cluster that was shut down properly
# or kept running for longer. Loading that one would undo everything since.
pleje_dump_is_from_restore() {
    local dump="$1" pgdata="$2" control state changed written
    control="$(TZ=UTC LC_ALL=C pg_controldata -D "${pgdata}" 2>/dev/null || true)"
    state="$(sed -n 's/^Database cluster state: *//p' <<< "${control}")"
    if [[ "${state}" == "shut down" ]]; then
        return 1
    fi
    changed="$(sed -n 's/^pg_control last modified: *//p' <<< "${control}")"
    changed="$(TZ=UTC date -D '%a %b %d %H:%M:%S %Y' -d "${changed}" +%s 2>/dev/null || true)"
    # Written by pleje-backup-pre. The dump itself only knows local time without a zone.
    written="$(cat "${dump}.time" 2>/dev/null || true)"
    # Not readable: better load it. The cluster is kept until the app has started once more.
    if [[ -z "${changed}" || ! "${written}" =~ ^[0-9]+$ ]]; then
        return 0
    fi
    (( changed - written <= 1800 ))
}

pleje_database_url() {
    local pw_file="/data/secrets/db_password"
    local encoded
    encoded="$(node -e 'process.stdout.write(encodeURIComponent(require("node:fs").readFileSync(process.argv[1], "utf8").trim()))' "${pw_file}")"
    printf 'postgres://pleje:%s@127.0.0.1:5432/pleje' "${encoded}"
}
