#!/command/with-contenv bashio
# Initializes persistent directories, secrets, PostgreSQL 18 cluster, and optional HA integration.
set -euo pipefail

# shellcheck source=/dev/null
source /usr/local/lib/pleje/common.sh
pleje_set_log_level

SECRETS_DIR="/data/secrets"
PGDATA="/data/postgres"
BACKUP_DIR="/data/backup"
DUMP_FILE="${BACKUP_DIR}/pleje.dump"

rm -f /run/postgres-exited
mkdir -p "${SECRETS_DIR}" "${BACKUP_DIR}" /run/postgresql
chown root:pleje "${SECRETS_DIR}"
chmod 0750 "${SECRETS_DIR}"
chown postgres:postgres "${BACKUP_DIR}" /run/postgresql
chmod 0750 "${BACKUP_DIR}"
chmod 0775 /run/postgresql

# Generate persistent database password on first start.
if [[ ! -s "${SECRETS_DIR}/db_password" ]]; then
    bashio::log.info "Generating database password in ${SECRETS_DIR}/db_password..."
    tmp_pw="${SECRETS_DIR}/db_password.tmp.$$"
    (
        umask 077
        node -e 'process.stdout.write(require("node:crypto").randomBytes(30).toString("base64url"))' > "${tmp_pw}"
    )
    chown root:pleje "${tmp_pw}"
    chmod 0640 "${tmp_pw}"
    mv -f "${tmp_pw}" "${SECRETS_DIR}/db_password"
fi

# Generate persistent VAPID keys for Web Push on first start.
if [[ ! -s "${SECRETS_DIR}/vapid.json" ]]; then
    bashio::log.info "Generating VAPID keys for Web Push in ${SECRETS_DIR}/vapid.json..."
    tmp_vapid="${SECRETS_DIR}/vapid.json.tmp.$$"
    (
        umask 077
        cd /app
        node -e 'process.stdout.write(JSON.stringify(require("web-push").generateVAPIDKeys()))' > "${tmp_vapid}"
    )
    chown root:pleje "${tmp_vapid}"
    chmod 0640 "${tmp_vapid}"
    mv -f "${tmp_vapid}" "${SECRETS_DIR}/vapid.json"
fi

# A dump next to the database means that Home Assistant restored a backup: set the
# copied cluster aside and load the dump into a fresh one (init-database.sh).
# Two markers keep the old data safe on the way:
#   restoring  a restore has begun; whatever is in PGDATA now is a failed attempt
#   restored   it worked; the old cluster stays until the next good start
if [[ ! -s "${DUMP_FILE}" ]]; then
    rm -f "${BACKUP_DIR}/restoring"
elif [[ -e "${BACKUP_DIR}/restoring" ]]; then
    bashio::log.warning "The last start could not load the backup. Trying again; the data from before is kept in ${PGDATA}.pre-restore."
    rm -rf "${PGDATA}"
elif [[ ! -f "${PGDATA}/PG_VERSION" ]]; then
    touch "${BACKUP_DIR}/restoring"
elif pleje_dump_is_from_restore "${DUMP_FILE}" "${PGDATA}"; then
    bashio::log.notice "Found a restored backup; preparing a clean PostgreSQL cluster for it..."
    rm -rf "${PGDATA}.pre-restore"
    mv "${PGDATA}" "${PGDATA}.pre-restore"
    touch "${BACKUP_DIR}/restoring"
else
    bashio::log.warning "Ignoring ${DUMP_FILE}: it is left over from a backup that broke off, and the database is newer. Kept as pleje.dump.unused."
    mv -f "${DUMP_FILE}" "${DUMP_FILE}.unused"
    rm -f "${DUMP_FILE}.time"
fi

mkdir -p "${PGDATA}"
chown -R postgres:postgres "${PGDATA}"
chmod 0700 "${PGDATA}"

# Initialize PostgreSQL 18 cluster if needed.
if [[ ! -f "${PGDATA}/PG_VERSION" ]]; then
    bashio::log.info "Initializing PostgreSQL 18 cluster in ${PGDATA}..."
    su-exec postgres initdb \
        -D "${PGDATA}" \
        --encoding=UTF8 \
        --locale=C.UTF-8 \
        --auth-local=trust \
        --auth-host=scram-sha-256 \
        --username=postgres
fi

# Apply Pleje PostgreSQL configuration override.
cat > "${PGDATA}/pleje.conf" <<'EOF'
listen_addresses = '127.0.0.1'
port = 5432
unix_socket_directories = '/run/postgresql'
logging_collector = off
log_min_messages = warning
shared_buffers = 64MB
max_connections = 50
EOF
chown postgres:postgres "${PGDATA}/pleje.conf"
chmod 0600 "${PGDATA}/pleje.conf"

if ! grep -Fq "include_if_exists = 'pleje.conf'" "${PGDATA}/postgresql.conf"; then
    printf "\ninclude_if_exists = 'pleje.conf'\n" >> "${PGDATA}/postgresql.conf"
    chown postgres:postgres "${PGDATA}/postgresql.conf"
fi

# Optionally install or update the bundled Home Assistant custom integration.
if bashio::config.true 'install_integration'; then
    /usr/local/bin/pleje-install-integration ||
        bashio::log.warning "Could not install the integration. Pleje starts without it."
else
    bashio::log.debug "Automatic custom integration installation is disabled."
fi
