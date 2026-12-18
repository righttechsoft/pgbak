# syntax=docker/dockerfile:1

##############################################################################
# base - OS packages needed at runtime. Shared by both stages, so the slow
# apt work (pgdg repo) is done once and cached for both.
#
# Python comes from the official image rather than the deadsnakes PPA: Ubuntu
# 24.04 only ships 3.12, and `add-apt-repository` has to reach api.launchpad.net
# at build time, which is blocked/unroutable on some deploy hosts.
##############################################################################
FROM python:3.13-slim-bookworm AS base

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=Etc/UTC \
    PIPENV_VENV_IN_PROJECT=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl gnupg lsb-release tzdata \
    && install -d -m 0755 /etc/apt/keyrings \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
        | gpg --dearmor -o /etc/apt/keyrings/postgresql.gpg \
    && echo "deb [signed-by=/etc/apt/keyrings/postgresql.gpg] https://apt.postgresql.org/pub/repos/apt $(lsb_release -cs)-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends \
        postgresql-client-17 \
        p7zip-full \
        cron \
        rsyslog \
    && rm -rf /var/lib/apt/lists/*

##############################################################################
# builder - compiles the virtualenv. Compilers and -dev headers live here only,
# so they never ship in the final image.
##############################################################################
FROM base AS builder

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential zlib1g-dev git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# only the dependency manifests, so editing main.py does not rebuild the venv
COPY Pipfile Pipfile.lock ./
RUN python3.13 -m pip install --no-cache-dir pipenv \
    && pipenv --python 3.13 lock \
    && pipenv sync

##############################################################################
# runtime
##############################################################################
FROM base AS runtime

WORKDIR /app

# pipenv itself is kept so `pipenv run ...` keeps working inside the container
RUN python3.13 -m pip install --no-cache-dir pipenv

COPY --from=builder /app/.venv /app/.venv
COPY . .

RUN chmod +x add.sh list.sh

EXPOSE 8000

CMD printenv > /etc/cron.d/cron && cat /app/crontab >> /etc/cron.d/cron && chmod 0644 /etc/cron.d/cron && crontab /etc/cron.d/cron && cron && rsyslogd && sleep 2 && pipenv run uvicorn web:app --host 0.0.0.0 --port 8000
