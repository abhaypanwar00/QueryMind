#!/bin/sh
# With no arguments: copy the demo database on first start, then serve the web app and API.
# With arguments: run that querymind command, e.g. `docker compose run --rm querymind bird download`.
set -e

if [ "$#" -eq 0 ]; then
    # The demo database is built into the image; copying it is much faster than building it again
    # whenever a host starts the container on an empty disk.
    if [ ! -f "$QUERYMIND_DATA_DIR/retail.sqlite" ]; then
        cp /app/demo/retail.sqlite /app/demo/retail.docs.toml "$QUERYMIND_DATA_DIR/"
    fi
    # Hosting platforms such as Google Cloud Run say which port to listen on in $PORT.
    exec querymind serve --host 0.0.0.0 --port "${PORT:-8000}" --ui /app/frontend/dist
fi
exec querymind "$@"
