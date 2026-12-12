#!/bin/sh
set -e
# First start: copy the bundled data into the (empty) volume. Later starts keep whatever is in the volume.
if [ ! -f "$XDB_HOME/users.db" ]; then
  echo "[xdb] first start: copying bundled data into $XDB_HOME"
  cp -a /seed/. "$XDB_HOME"/
fi
exec "$@"
