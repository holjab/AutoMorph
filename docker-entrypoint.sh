#!/bin/sh
# Drops root privileges before starting AutoMorph.
# PUID/PGID select the user that owns the data volumes (Unraid: 99/100).
set -eu

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
APP_ROOT="${AUTOMORPH_ROOT:-/automorph}"

# Already started as non-root (e.g. `docker run --user`): nothing to fix up.
if [ "$(id -u)" != "0" ]; then
    exec "$@"
fi

case "$PUID$PGID" in
    *[!0-9]*) echo "[!] PUID/PGID must be numeric" >&2; exit 1 ;;
esac
if [ "$PUID" = "0" ]; then
    echo "[!] PUID=0 runs AutoMorph as root. This is not recommended." >&2
fi

# Writable paths: data volumes, the Morphe tools dir (self-updating JAR),
# the low-spec temp dir and HOME (Java/goopdl caches).
mkdir -p "$APP_ROOT/apps" "$APP_ROOT/tmp" \
         "$APP_ROOT/tools/morphe-data" "$APP_ROOT/tools/automorph-data" "$HOME"

# Only touch files with the wrong owner, so restarts stay fast and
# volumes created by older root-only images are migrated once.
find "$APP_ROOT/apps" "$APP_ROOT/tmp" "$APP_ROOT/tools" "$HOME" \
    \( ! -user "$PUID" -o ! -group "$PGID" \) \
    -exec chown -h "$PUID:$PGID" {} +

# Keystore and config hold secrets: owner-only access.
chmod 700 "$APP_ROOT/tools/morphe-data"

# su-exec sets HOME to "/" for a numeric UID without a passwd entry, so pass
# it on explicitly (goopdl keeps its token cache in ~/.config/goopdl).
exec su-exec "$PUID:$PGID" env HOME="$HOME" "$@"
