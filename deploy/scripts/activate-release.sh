#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

usage() {
    cat >&2 <<'EOF'
Usage:
  sudo activate-release.sh --release <id> --apply-migrations --create-backup
  sudo activate-release.sh --release <id> --apply-migrations --backup-file <dump>
  sudo activate-release.sh --release <id> --skip-migrations --confirm-skip-migrations

The release directory must already exist at /opt/textlab/releases/<id> with:
  backend/.venv/bin/python
  backend/alembic.ini
  out/index.html

--apply-migrations uses root-only /etc/textlab/migrate.env and requires a recent
pg_restore-readable backup file. --create-backup first runs
textlab-backup.service and uses the newest verified dump. --skip-migrations is
for emergency rollback only and requires both explicit confirmation flags.
EOF
}

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    echo "activate-release.sh must run as root" >&2
    exit 1
fi

release_id=""
migration_action=""
backup_file=""
create_backup=0
confirm_skip=0

while (($# > 0)); do
    case "$1" in
        --release)
            shift
            release_id="${1:-}"
            ;;
        --apply-migrations)
            migration_action="apply"
            ;;
        --skip-migrations)
            migration_action="skip"
            ;;
        --confirm-skip-migrations)
            confirm_skip=1
            ;;
        --backup-file)
            shift
            backup_file="${1:-}"
            ;;
        --create-backup)
            create_backup=1
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "unknown option: $1" >&2
            usage
            exit 2
            ;;
    esac
    shift
done

if [[ -z "$release_id" || ! "$release_id" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
    echo "invalid or missing --release id" >&2
    usage
    exit 2
fi

if [[ "$migration_action" == "apply" ]]; then
    if (( create_backup == 1 )) && [[ -n "$backup_file" ]]; then
        echo "use either --create-backup or --backup-file, not both" >&2
        exit 2
    fi
    if (( create_backup == 1 )); then
        systemctl start textlab-backup.service
        backup_file="$(
            find /var/backups/textlab -maxdepth 1 -type f -name 'textlab-*.dump' \
                -printf '%T@ %p\n' \
                | sort -nr \
                | head -n 1 \
                | cut -d' ' -f2-
        )"
    fi
    if [[ -z "$backup_file" || ! -f "$backup_file" ]]; then
        echo "--apply-migrations requires an existing --backup-file" >&2
        exit 2
    fi
    backup_mtime="$(stat -c %Y "$backup_file")"
    now="$(date +%s)"
    if (( now - backup_mtime > 172800 )); then
        echo "backup is older than 48 hours: $backup_file" >&2
        exit 2
    fi
    pg_restore --list "$backup_file" >/dev/null
    if [[ ! -r /etc/textlab/migrate.env ]]; then
        echo "missing root-only migration environment: /etc/textlab/migrate.env" >&2
        exit 2
    fi
elif [[ "$migration_action" == "skip" ]]; then
    if (( confirm_skip != 1 )); then
        echo "--skip-migrations also requires --confirm-skip-migrations" >&2
        exit 2
    fi
else
    echo "specify either --apply-migrations or --skip-migrations" >&2
    exit 2
fi

releases_root="/opt/textlab/releases"
new_release="$releases_root/$release_id"
current_link="/opt/textlab/current"
next_link="/opt/textlab/.current.next"

if [[ ! -d "$new_release/backend" || ! -d "$new_release/out" ]]; then
    echo "release directory is incomplete: $new_release" >&2
    exit 2
fi
if [[ ! -x "$new_release/backend/.venv/bin/python" || ! -f "$new_release/out/index.html" || ! -f "$new_release/backend/alembic.ini" ]]; then
    echo "release entrypoints are incomplete: $new_release" >&2
    exit 2
fi

exec 9>/run/lock/textlab-release.lock
if ! flock -n 9; then
    echo "another TextLab release operation is already running" >&2
    exit 1
fi

previous_release=""
if [[ -L "$current_link" ]]; then
    previous_release="$(readlink -f "$current_link" || true)"
fi

if [[ "$migration_action" == "apply" ]]; then
    set -a
    # shellcheck disable=SC1091
    source /etc/textlab/migrate.env
    set +a
    (
        cd "$new_release/backend"
        "$new_release/backend/.venv/bin/alembic" upgrade head
    )
    echo "migrations_applied release=$release_id"
else
    echo "warning: migration step explicitly skipped for release=$release_id" >&2
fi

switch_release() {
    local target="$1"
    ln -sfn -- "$target" "$next_link"
    mv -Tf -- "$next_link" "$current_link"
}

restart_services() {
    systemctl restart textlab-api.service textlab-worker.service
}

wait_until_ready() {
    local attempt
    for attempt in $(seq 1 30); do
        if systemctl is-active --quiet textlab-api.service \
            && systemctl is-active --quiet textlab-worker.service \
            && curl -fsS --max-time 2 http://127.0.0.1:8000/api/health/ready >/dev/null; then
            return 0
        fi
        sleep 1
    done
    return 1
}

switch_release "$new_release"
if restart_services && wait_until_ready; then
    echo "release_ok release=$release_id"
    exit 0
fi

echo "release failed readiness checks; attempting rollback" >&2
if [[ -n "$previous_release" && -d "$previous_release" ]]; then
    switch_release "$previous_release"
    if restart_services && wait_until_ready; then
        echo "rollback_ok release=$(basename "$previous_release")" >&2
    else
        echo "rollback failed; services require manual intervention" >&2
    fi
else
    systemctl stop textlab-worker.service textlab-api.service || true
    echo "no previous release available; services stopped" >&2
fi
exit 1
