# syntax=docker/dockerfile:1

ARG PLEJE_IMAGE=ghcr.io/bryggers/pleje:0.3.0
ARG BUILD_FROM=ghcr.io/home-assistant/base:3.24

FROM ${PLEJE_IMAGE} AS pleje

FROM ${BUILD_FROM}

ARG BUILD_ARCH=amd64
ARG BUILD_VERSION=0.3.0

ENV NODE_ENV=production \
    TZ=Europe/Berlin

# icu-data-full: Without it, Node only knows English and writes every date the
# American way.
# hadolint ignore=DL3018
RUN apk add --no-cache \
        icu-data-full \
        nodejs-current \
        postgresql18 \
        postgresql18-client \
        su-exec \
        tzdata \
    && addgroup -g 1001 pleje \
    && adduser -D -u 1001 -G pleje pleje \
    && mkdir -p /app /run/postgresql /usr/share/pleje/custom_components \
    && chown pleje:pleje /app \
    && chown postgres:postgres /run/postgresql

WORKDIR /app

COPY --from=pleje --chown=pleje:pleje /app/build ./build
COPY --from=pleje --chown=pleje:pleje /app/node_modules ./node_modules
COPY --from=pleje --chown=pleje:pleje /app/drizzle ./drizzle
COPY --from=pleje --chown=pleje:pleje /app/package.json ./package.json
COPY --from=pleje --chown=pleje:pleje /app/src/lib/server/db/migrate.ts ./src/lib/server/db/migrate.ts

# Bundle the Home Assistant custom integration from this repository for optional installation.
COPY custom_components/pleje /usr/share/pleje/custom_components/pleje

# Install s6-overlay services and helper scripts.
COPY pleje/rootfs /

RUN chmod 0755 \
        /usr/local/bin/pleje-backup-pre \
        /usr/local/bin/pleje-backup-post \
        /usr/local/bin/pleje-install-integration \
        /usr/local/bin/pleje-ensure-api-key.mjs \
        /etc/s6-overlay/scripts/init-pleje.sh \
        /etc/s6-overlay/scripts/init-database.sh \
        /etc/s6-overlay/scripts/discovery.sh \
        /etc/s6-overlay/s6-rc.d/postgres/run \
        /etc/s6-overlay/s6-rc.d/postgres/finish \
        /etc/s6-overlay/s6-rc.d/pleje/run \
        /etc/s6-overlay/s6-rc.d/pleje/finish

EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD ["curl", "--fail", "--silent", "--output", "/dev/null", "http://127.0.0.1:3000/gesundheit"]

LABEL \
    io.hass.name="Pleje" \
    io.hass.description="Keeps track of what in and around your home needs care, and when" \
    io.hass.arch="${BUILD_ARCH}" \
    io.hass.type="addon" \
    io.hass.version="${BUILD_VERSION}" \
    org.opencontainers.image.title="Pleje Home Assistant App" \
    org.opencontainers.image.description="Keeps track of what in and around your home needs care, and when" \
    org.opencontainers.image.source="https://github.com/bryggers/pleje-homeassistant" \
    org.opencontainers.image.licenses="AGPL-3.0-or-later" \
    org.opencontainers.image.version="${BUILD_VERSION}"
