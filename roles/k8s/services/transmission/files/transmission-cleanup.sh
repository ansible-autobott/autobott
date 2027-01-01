#!/bin/bash
set -euo pipefail

CONFIG_DIR="/etc/transmission-cleanup.d"
CONFIG_EXT="conf"
TRANSMISSION_BIN="/usr/bin/transmission-remote"
DRY_RUN=false

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

cleanup_torrents() {
    local user="$1"
    local pass="$2"
    local port="$3"
    local cutoff="$4"
    local target_dir="$5"

    local remote="${HOST:-localhost}:$port"
    log "Connecting to Transmission at $remote"

    # The login of every call below, set once: only when the config has both. Without them transmission asks for
    # none (single sign-on in front of it), and transmission-remote gets no -n.
    local -a auth=()
    if [[ -n "$user" && -n "$pass" ]]; then
        auth=(-n "$user:$pass")
    fi

    log "Fetching completed torrents..."
    mapfile -t torrents < <("$TRANSMISSION_BIN" "$remote" "${auth[@]}" -l | grep "100%.*Done" || true)
    log "Found ${#torrents[@]} completed torrents."

    for entry in "${torrents[@]}"; do
        local id name target fullpath last_modified abs_fullpath abs_target_dir

        id=$(echo "$entry" | sed -E 's/^ *([0-9]+).*/\1/')
        log "Processing torrent ID: $id"

        target=$("$TRANSMISSION_BIN" "$remote" "${auth[@]}" -t "$id" -i | awk '/Location:/ {print $2}')
        name=$("$TRANSMISSION_BIN" "$remote" "${auth[@]}" -t "$id" -f   | sed -n '1s/ ([0-9]\+ files)://p')

        if [ -z "$name" ]; then
            log "  [SKIP] Torrent name is empty for ID $id"
            continue
        fi

        fullpath="$target/$name"
        log "  Torrent name: $name"
        log "  Full path: $fullpath"

        # Resolve absolute paths
        abs_fullpath=$(readlink -f "$fullpath" 2>/dev/null || echo "")
        abs_target_dir=$(readlink -f "$target_dir" 2>/dev/null || echo "")

        # Check if fullpath is inside target_dir
        if [[ -z "$abs_fullpath" || -z "$abs_target_dir" || "$abs_fullpath" != "$abs_target_dir"* ]]; then
            log "  [SKIP] \"$name\" (ID: $id) is outside target directory \"$target_dir\""
            continue
        fi

        last_modified=0

        if [ -d "$fullpath" ]; then
            log "  Target is a directory. Scanning files for last modified timestamp..."
            while IFS= read -r -d '' file; do
                local mtime
                mtime=$(stat -c %Y "$file" 2>/dev/null || echo 0)
                (( mtime > last_modified )) && last_modified=$mtime
            done < <(find "$fullpath" -type f -print0)
        elif [ -f "$fullpath" ]; then
            last_modified=$(stat -c %Y "$fullpath" 2>/dev/null || echo 0)
        else
            log "  [WARN] File or folder not found: $fullpath — skipping"
            continue
        fi

        local now
        now=$(date +%s)
        local age=$(( now - last_modified ))

        local age_days=$(( age / 86400 ))
        local cutoff_days=$(( cutoff / 86400 ))

        log "  Last modified: $(date -d @$last_modified)"
        log "  Age: $age_days days"
        log "  Cutoff: $cutoff_days days"

        if (( age > cutoff )); then
            if [ "$DRY_RUN" = true ]; then
                log "  [DRY-RUN] Would remove \"$name\" (ID: $id) - completed $age_days days ago"
            else
                log "  Removing \"$name\" (ID: $id) - completed $age_days days ago"
                "$TRANSMISSION_BIN" "$remote" "${auth[@]}" -t "$id" --remove-and-delete
                log "  Deleted."
            fi
        else
            log "  [KEEP] \"$name\" is not old enough for deletion (age: $age_days days)"
        fi
    done
}

main() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --dry-run)
                DRY_RUN=true
                ;;
            *)
                log "Unknown argument: $1"
                exit 1
                ;;
        esac
        shift
    done

    for config in "$CONFIG_DIR"/*."$CONFIG_EXT"; do
        [ -e "$config" ] || continue
        log "Loading config: $config"

        # A config without USER and PASS must not inherit the login of the config sourced before it
        unset USER PASS
        # shellcheck source=/dev/null
        source "$config"

        # USER and PASS are optional: a config without them is for a transmission that asks for no login
        : "${PORT:?PORT not set in config}"
        : "${TARGET_DIR:?TARGET_DIR not set in config}"

        # Convert cutoff from days (config) to seconds for script use
        local cutoff_days="${CUTOFF:-16}"
        local cutoff=$(( cutoff_days * 86400 ))

        cleanup_torrents "${USER:-}" "${PASS:-}" "$PORT" "$cutoff" "$TARGET_DIR"
    done
}

main "$@"
