#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

usage() {
    cat >&2 <<'EOF'
Usage:
  sudo prune-releases.sh [--keep-previous N] [--apply]

Dry-run by default: lists release directories and textlab-backend images that
would be removed. With --apply, removes them.

Retention policy:
  - always keep the release targeted by /opt/textlab/current;
  - keep the N most recent other containerized releases (default 1) so an
    immediate manual rollback remains possible;
  - keep any release/image referenced by a running container;
  - remove all other directories under /opt/textlab/releases, including
    legacy venv releases from the pre-container runtime;
  - remove textlab-backend:* images not referenced by a kept release or
    running container. Other images and database backups are never touched.

Run inside the maintenance window after confirming the dry-run list.
EOF
}

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    echo "prune-releases.sh must run as root" >&2
    exit 1
fi

keep_previous=1
apply=0

while (($# > 0)); do
    case "$1" in
        --keep-previous)
            shift
            keep_previous="${1:-}"
            ;;
        --apply)
            apply=1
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

if [[ ! "$keep_previous" =~ ^[0-9]+$ ]]; then
    echo "--keep-previous must be a non-negative integer" >&2
    exit 2
fi
if ! command -v docker >/dev/null 2>&1; then
    echo "docker is required but was not found in PATH" >&2
    exit 2
fi

releases_root="/opt/textlab/releases"
current_link="/opt/textlab/current"
if [[ ! -d "$releases_root" ]]; then
    echo "missing releases directory: $releases_root" >&2
    exit 2
fi

current_release="$(readlink -f "$current_link" 2>/dev/null || true)"
if [[ -z "$current_release" || ! -d "$current_release" ]]; then
    echo "current release link is missing or broken: $current_link" >&2
    exit 2
fi

declare -A keep_reason=()
declare -A containerized=()
declare -A release_tag=()
declare -A release_mtime=()

while IFS= read -r name; do
    [[ -z "$name" ]] && continue
    dir="$releases_root/$name"
    if [[ "$dir" == "$current_release" ]]; then
        keep_reason["$name"]="current"
    fi
    if [[ -f "$dir/image.env" ]]; then
        tag="$(sed -n 's/^TEXT_LAB_IMAGE=//p' "$dir/image.env" | head -n 1)"
        if [[ "$tag" =~ ^textlab-backend:[A-Za-z0-9][A-Za-z0-9._-]*$ ]]; then
            containerized["$name"]=1
            release_tag["$name"]="$tag"
            release_mtime["$name"]="$(stat -c %Y "$dir/image.env")"
        fi
    fi
done < <(find "$releases_root" -mindepth 1 -maxdepth 1 -type d -printf '%f\n')

declare -A running_images=()
while IFS= read -r image; do
    [[ -n "$image" ]] && running_images["$image"]=1
done < <(docker ps --format '{{.Image}}' 2>/dev/null || true)

for name in "${!containerized[@]}"; do
    tag="${release_tag[$name]}"
    if [[ -n "${running_images[$tag]:-}" ]]; then
        keep_reason["$name"]="running-image"
    fi
done

mapfile -t other_containerized < <(
    for name in "${!containerized[@]}"; do
        [[ -n "${keep_reason[$name]:-}" ]] && continue
        printf '%s %s\n' "${release_mtime[$name]}" "$name"
    done | sort -rn | cut -d' ' -f2-
)

kept_previous=0
for name in "${other_containerized[@]:-}"; do
    [[ -z "$name" ]] && continue
    if (( kept_previous < keep_previous )); then
        keep_reason["$name"]="previous"
        kept_previous=$((kept_previous + 1))
    fi
done

mapfile -t all_releases < <(find "$releases_root" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort)

declare -A kept_tags=()
remove_releases=()
remove_images=()

echo "== kept releases"
for name in "${!keep_reason[@]}"; do
    printf '  %s (%s)\n' "$name" "${keep_reason[$name]}"
    if [[ -n "${release_tag[$name]:-}" ]]; then
        kept_tags["${release_tag[$name]}"]=1
    fi
done

echo "== releases to remove"
for name in "${all_releases[@]}"; do
    if [[ -z "${keep_reason[$name]:-}" ]]; then
        dir="$releases_root/$name"
        size="$(du -sh "$dir" 2>/dev/null | cut -f1 || echo '?')"
        printf '  %s (%s)\n' "$name" "$size"
        remove_releases+=("$dir")
    fi
done

echo "== images to remove"
while IFS= read -r tag; do
    [[ -z "$tag" ]] && continue
    if [[ -z "${kept_tags[$tag]:-}" && -z "${running_images[$tag]:-}" ]]; then
        printf '  %s\n' "$tag"
        remove_images+=("$tag")
    fi
done < <(docker image ls --format '{{.Repository}}:{{.Tag}}' | grep '^textlab-backend:' | sort || true)

echo "== summary"
echo "releases_to_remove=${#remove_releases[@]} images_to_remove=${#remove_images[@]}"
if (( apply == 0 )); then
    echo "dry-run only; re-run with --apply to remove"
    exit 0
fi

for dir in "${remove_releases[@]:-}"; do
    [[ -z "$dir" ]] && continue
    case "$dir" in
        "$releases_root"/*) ;;
        *) echo "refusing unexpected path: $dir" >&2; exit 1 ;;
    esac
    if [[ "$dir" == "$current_release" ]]; then
        echo "refusing to remove current release: $dir" >&2
        exit 1
    fi
    rm -rf -- "$dir"
    echo "removed_release=$dir"
done

failed=0
for tag in "${remove_images[@]:-}"; do
    [[ -z "$tag" ]] && continue
    if docker image rm "$tag" >/dev/null; then
        echo "removed_image=$tag"
    else
        echo "failed_image_remove=$tag" >&2
        failed=1
    fi
done

if (( failed != 0 )); then
    exit 1
fi
echo "prune_ok"
