#!/bin/sh
set -eu

stamp=$(date -u '+%Y%m%dT%H%M%SZ')
exec /opt/contestly/.venv/bin/python -m backend.manage backup --scheduled \
    --output "/var/lib/contestly/backups/contestly-$stamp.sqlite"
