#!/command/with-contenv bashio
# Waits for PostgreSQL, ensures role/database, restores backup dump if present,
# runs Pleje Drizzle migrations, and ensures the Supervisor discovery API key exists.
set -euo pipefail

# shellcheck source=/dev/null
source /usr/local/lib/pleje/common.sh
pleje_set_log_level

PGDATA="/data/postgres"
BACKUP_DIR="/data/backup"
DUMP_FILE="${BACKUP_DIR}/pleje.dump"
just_restored=0

bashio::log.info "Waiting for PostgreSQL 18 to accept connections..."
ready=0
# After a power failure this takes minutes on a slow SD card
for _ in $(seq 1 600); do
    # The finish script of PostgreSQL leaves this. The container only halts once we are done here
    if [[ -e /run/postgres-exited ]]; then
        bashio::log.fatal "PostgreSQL 18 does not start. The lines above say why."
        exit 1
    fi
    if su-exec postgres pg_isready -q -h /run/postgresql -U postgres; then
        ready=1
        break
    fi
    sleep 1
done

if [[ "${ready}" -ne 1 ]]; then
    bashio::log.fatal "PostgreSQL 18 did not become ready within 10 minutes."
    exit 1
fi

db_password="$(tr -d '\r\n' < /data/secrets/db_password)"

# Ensure the pleje role exists with the password stored in /data/secrets/db_password.
su-exec postgres psql -v ON_ERROR_STOP=1 -h /run/postgresql -U postgres -d postgres \
    --set=pw="${db_password}" <<'SQL'
SELECT CASE
    WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pleje')
    THEN format('ALTER ROLE pleje WITH LOGIN PASSWORD %L', :'pw')
    ELSE format('CREATE ROLE pleje WITH LOGIN PASSWORD %L', :'pw')
END
\gexec
SQL

# Ensure the pleje database exists and is owned by pleje.
su-exec postgres psql -v ON_ERROR_STOP=1 -h /run/postgresql -U postgres -d postgres <<'SQL'
SELECT 'CREATE DATABASE pleje OWNER pleje'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'pleje')
\gexec
ALTER DATABASE pleje OWNER TO pleje;
SQL

# Restore from hot-backup dump if present (placed here by Home Assistant restore).
if [[ -s "${DUMP_FILE}" ]]; then
    bashio::log.notice "Restoring Pleje database from ${DUMP_FILE}..."
    # A dump somebody copied here by hand may belong to root
    chown postgres:postgres "${DUMP_FILE}"
    if ! su-exec postgres pg_restore \
        --single-transaction \
        --clean \
        --if-exists \
        --no-owner \
        --no-privileges \
        --role=pleje \
        -h /run/postgresql \
        -U postgres \
        -d pleje \
        "${DUMP_FILE}"; then
        bashio::log.fatal "The backup could not be loaded. The database that came with it is kept in ${PGDATA}.pre-restore, and the next start tries again. If that keeps failing, restore another backup of this app."
        exit 1
    fi
    # In this order: Should the power fail in between, the next start sees that
    # the database is newer than the dump and leaves it alone.
    mv -f "${BACKUP_DIR}/restoring" "${BACKUP_DIR}/restored"
    rm -f "${DUMP_FILE}" "${DUMP_FILE}.time"
    just_restored=1
    bashio::log.notice "Pleje database restore completed successfully."
fi

DATABASE_URL="$(pleje_database_url)"
export DATABASE_URL

bashio::log.info "Running Pleje database migrations..."
(
    cd /app
    su-exec pleje node --experimental-strip-types /app/src/lib/server/db/migrate.ts
)

bashio::log.info "Ensuring Home Assistant discovery API key..."
node /usr/local/bin/pleje-ensure-api-key.mjs

# The restored database has now survived a restart: The one from before can go.
if [[ -e "${BACKUP_DIR}/restored" ]] && [[ "${just_restored}" -eq 0 ]]; then
    rm -rf "${PGDATA}.pre-restore"
    rm -f "${BACKUP_DIR}/restored"
fi
