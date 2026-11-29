#!/bin/sh
# With no arguments: build the demo database on first start, then serve the web app and API.
# With arguments: run that querymind command, e.g. `docker compose run --rm querymind bird download`.
set -e

if [ "$#" -eq 0 ]; then
    if [ ! -f "$QUERYMIND_DATA_DIR/retail.sqlite" ]; then
        querymind demo-db
    fi
    exec querymind serve --host 0.0.0.0 --port 8000 --ui /app/frontend/dist
fi
exec querymind "$@"
