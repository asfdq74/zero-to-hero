#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

usage() {
    cat >&2 <<'EOF'
Usage:
  sudo activate-release.sh --release <id> --image-tag <tag> --apply-migrations --create-backup
  sudo activate-release.sh --release <id> --image-tag <tag> --apply-migrations --backup-file <dump>
  sudo activate-release.sh --release <id> --image-tag <tag> --skip-migrations --confirm-skip-migrations

The release directory must already exist at /opt/textlab/releases/<id> with:
  out/index.html
  backend-image.tar.gz

The image archive is loaded into the local Docker daemon and must contain the
tag passed with --image-tag. The tag is written to <release>/image.env, which
the systemd units pass to the root-owned compose runtime template at
/usr/local/lib/textlab/compose.yaml.

--apply-migrations runs `alembic upgrade head` in an ephemeral hardened
container using root-only /etc/textlab/migrate.env and requires a recent
pg_restore-readable backup file. --create-backup first runs
textlab-backup.service and uses the newest verified dump. --skip-migrations is
for emergency rollback only and requires both explicit confirmation flags.
EOF
}

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    echo "activate-release.sh must run as root" >&2
    exit 1
fi

compose_file="/usr/local/lib/textlab/compose.yaml"

release_id=""
image_tag=""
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
        --image-tag)
            shift
            image_tag="${1:-}"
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

if [[ -z "$image_tag" || ! "$image_tag" =~ ^textlab-backend:[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
    echo "invalid or missing --image-tag (expected textlab-backend:<release-id>)" >&2
    usage
    exit 2
fi

if ! command -v docker >/dev/null 2>&1; then
    echo "docker is required but was not found in PATH" >&2
    exit 2
fi

if [[ ! -f "$compose_file" || -L "$compose_file" ]]; then
    echo "missing root-owned compose runtime template: $compose_file" >&2
    exit 2
fi
if [[ "$(stat -c '%u' "$compose_file")" != "0" ]] || (( 0$(stat -c '%a' "$compose_file") & 0022 )); then
    echo "compose runtime template must be root-owned and not writable by group/others: $compose_file" >&2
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

if [[ ! -d "$new_release/out" || ! -f "$new_release/backend-image.tar.gz" ]]; then
    echo "release directory is incomplete: $new_release" >&2
    exit 2
fi
if [[ ! -f "$new_release/out/index.html" ]]; then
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

previous_image=""
if [[ -n "$previous_release" && -f "$previous_release/image.env" ]]; then
    previous_image="$(
        sed -n 's/^TEXT_LAB_IMAGE=//p' "$previous_release/image.env" | head -n 1
    )"
fi
if [[ -n "$previous_release" && -d "$previous_release" && "$previous_release" != "$new_release" ]]; then
    if [[ -z "$previous_image" ]] \
        || [[ ! "$previous_image" =~ ^textlab-backend:[A-Za-z0-9][A-Za-z0-9._-]*$ ]] \
        || ! docker image inspect "$previous_image" >/dev/null 2>&1; then
        echo "warning: previous release has no loaded container image; automatic rollback is unavailable" >&2
        previous_image=""
    fi
else
    previous_image=""
fi

echo "loading_image tag=$image_tag"
docker load --input "$new_release/backend-image.tar.gz"
if ! docker image inspect "$image_tag" >/dev/null 2>&1; then
    echo "image tag not present after load: $image_tag" >&2
    exit 1
fi

image_env_tmp="$(mktemp "$new_release/.image.env.XXXXXX")"
printf 'TEXT_LAB_IMAGE=%s\n' "$image_tag" > "$image_env_tmp"
chmod 0600 "$image_env_tmp"
mv -f -- "$image_env_tmp" "$new_release/image.env"

if [[ "$migration_action" == "apply" ]]; then
    docker run --rm \
        --network host \
        --env-file /etc/textlab/migrate.env \
        --user 10001:10001 \
        --read-only \
        --tmpfs /tmp:rw,noexec,nosuid,size=16m \
        --cap-drop ALL \
        --security-opt no-new-privileges:true \
        "$image_tag" \
        alembic upgrade head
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
    systemctl restart textlab-api.service && systemctl restart textlab-worker.service
}

container_running() {
    [[ "$(docker inspect --format '{{.State.Running}}' "$1" 2>/dev/null || true)" == "true" ]]
}

wait_until_ready() {
    local attempt
    for attempt in $(seq 1 30); do
        if systemctl is-active --quiet textlab-api.service \
            && systemctl is-active --quiet textlab-worker.service \
            && container_running textlab-api \
            && container_running textlab-worker \
            && curl -fsS --max-time 2 http://127.0.0.1:8000/api/health/ready >/dev/null; then
            return 0
        fi
        sleep 1
    done
    return 1
}

switch_release "$new_release"
if restart_services && wait_until_ready; then
    echo "release_ok release=$release_id image=$image_tag"
    exit 0
fi

echo "release failed readiness checks; attempting rollback" >&2
if [[ -n "$previous_release" && -d "$previous_release" && -n "$previous_image" ]]; then
    switch_release "$previous_release"
    if restart_services && wait_until_ready; then
        echo "rollback_ok release=$(basename "$previous_release") image=$previous_image" >&2
    else
        echo "rollback failed; services require manual intervention" >&2
    fi
else
    systemctl stop textlab-worker.service textlab-api.service || true
    echo "no containerized previous release available; services stopped" >&2
fi
exit 1
