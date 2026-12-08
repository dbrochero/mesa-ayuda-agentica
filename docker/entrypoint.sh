#!/bin/sh
# El estado vive en ./var del host (bind mount). Si la carpeta la creó Docker, es de root:
# se la damos al usuario de la app y se corre sin privilegios.
set -e
if [ "$(id -u)" = "0" ]; then
    mkdir -p /app/var
    chown -R app:app /app/var 2>/dev/null || true
    export HOME=/home/app
    exec setpriv --reuid=app --regid=app --init-groups "$@"
fi
exec "$@"
