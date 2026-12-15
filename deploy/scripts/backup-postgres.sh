#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

: "${DATABASE_URL:?DATABASE_URL is required in /etc/textlab/backup.env}"
BACKUP_DIR="${TEXT_LAB_BACKUP_DIR:-/var/backups/textlab}"
RETENTION_DAYS="${TEXT_LAB_BACKUP_RETENTION_DAYS:-14}"
OFFSITE_HOOK="${TEXT_LAB_BACKUP_HOOK:-}"

if [[ ! "$RETENTION_DAYS" =~ ^[0-9]+$ ]]; then
    echo "TEXT_LAB_BACKUP_RETENTION_DAYS must be a non-negative integer" >&2
    exit 2
fi

install -d -m 0700 "$BACKUP_DIR"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
final_file="$BACKUP_DIR/textlab-$timestamp.dump"
temp_file="$BACKUP_DIR/.textlab-$timestamp.dump.tmp"
temp_checksum="$BACKUP_DIR/.textlab-$timestamp.dump.sha256.tmp"

cleanup_temp() {
    rm -f -- "$temp_file" "$temp_checksum"
}
trap cleanup_temp EXIT

if [[ -e "$final_file" ]]; then
    echo "backup destination already exists: $final_file" >&2
    exit 1
fi

pg_dump \
    --dbname="$DATABASE_URL" \
    --format=custom \
    --compress=6 \
    --no-owner \
    --no-acl \
    --file="$temp_file"

pg_restore --list "$temp_file" >/dev/null
chmod 0600 "$temp_file"
mv -- "$temp_file" "$final_file"

(
    cd "$BACKUP_DIR"
    sha256sum -- "$(basename "$final_file")" > "$(basename "$final_file").sha256"
)
sync -- "$final_file" 2>/dev/null || true

if [[ -n "$OFFSITE_HOOK" ]]; then
    case "$OFFSITE_HOOK" in
        /*) ;;
        *)
            echo "TEXT_LAB_BACKUP_HOOK must be an absolute path" >&2
            exit 2
            ;;
    esac
    if [[ ! -x "$OFFSITE_HOOK" ]]; then
        echo "backup hook is not executable: $OFFSITE_HOOK" >&2
        exit 2
    fi
    "$OFFSITE_HOOK" "$final_file" "$final_file.sha256"
fi

if (( RETENTION_DAYS > 0 )); then
    find "$BACKUP_DIR" \
        -maxdepth 1 \
        -type f \
        \( -name 'textlab-*.dump' -o -name 'textlab-*.dump.sha256' \) \
        -mtime +"$RETENTION_DAYS" \
        -delete
fi

printf 'backup_ok file=%s bytes=%s checksum=%s\n' \
    "$final_file" \
    "$(stat -c %s "$final_file")" \
    "$(awk 'NR == 1 {print $1}' "$final_file.sha256")"
