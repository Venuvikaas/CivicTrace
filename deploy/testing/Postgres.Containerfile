# Local synthetic acceptance only. Callers must prepare PGDATA owned by UID 999.
# Keep the upstream PostgreSQL binaries and entrypoint; root startup is unsupported.
ARG POSTGRES_IMAGE=docker.io/library/postgres@sha256:837bed18782820fe967067cb5328b02b0d9992c1be9a37ee0c9c492cfc03af3b
FROM ${POSTGRES_IMAGE}
USER root
RUN rm /usr/local/bin/gosu
USER 999:999
