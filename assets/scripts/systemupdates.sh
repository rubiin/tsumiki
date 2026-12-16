#!/bin/bash

# Word of caution: changing this can break update module, be vigilant

DISTRO=""
DO_UPDATE=0
CHECK_FLATPAK=0
CHECK_SNAP=0
CHECK_BREW=0
CHECK_MISE=0
TERMINAL="kitty"  # Default terminal

check_flatpak_updates() {
    local count=0
    if [[ "$CHECK_FLATPAK" -eq 1 && "$(command -v flatpak)" ]]; then
        count=$(flatpak remote-ls --updates 2>/dev/null | wc -l)
    fi
    echo "$count"
}

check_snap_updates() {
    local count=0
    if [[ "$CHECK_SNAP" -eq 1 && "$(command -v snap)" ]]; then
        count=$(snap refresh --list 2>/dev/null | grep -c "^\S")
    fi
    echo "$count"
}

check_brew_updates() {
    local count=0
    if [[ "$CHECK_BREW" -eq 1 && "$(command -v brew)" ]]; then
        count=$(brew outdated --quiet | wc -l)
    fi
    echo "$count"
}

check_mise_updates() {
    local count=0
    if [[ "$CHECK_MISE" -eq 1 && "$(command -v mise)" ]]; then
        count=$(mise outdated 2>/dev/null | awk 'NF && $1!="Tool" && $1!="Name" && $1!="Requested" {n++} END {print n+0}')
    fi
    echo "$count"
}

check_arch_updates() {
    local official_updates=0
    local aur_updates=0
    local flatpak_updates=0
    local snap_updates=0
    local brew_updates=0
    local mise_updates=0
    local tooltip=""

    if command -v checkupdates &>/dev/null; then
        official_updates=$(checkupdates 2>/dev/null | wc -l)
    fi

    local aur_helper="yay"
    if command -v paru &>/dev/null; then
        aur_helper="paru"
    fi

    if command -v "$aur_helper" &>/dev/null; then
        aur_updates=$($aur_helper -Qum 2>/dev/null | wc -l)
    fi

    tooltip="󰣇 Official $official_updates\n󰮯 AUR $aur_updates"

    if [[ "$CHECK_FLATPAK" -eq 1 ]]; then
        flatpak_updates=$(check_flatpak_updates)
        tooltip="$tooltip\n Flatpak $flatpak_updates"
    fi

    if [[ "$CHECK_SNAP" -eq 1 ]]; then
        snap_updates=$(check_snap_updates)
        tooltip="$tooltip\n Snap $snap_updates"
    fi

    if [[ "$CHECK_BREW" -eq 1 ]]; then
        brew_updates=$(check_brew_updates)
        tooltip="$tooltip\n Brew $brew_updates"
    fi

    if [[ "$CHECK_MISE" -eq 1 ]]; then
        mise_updates=$(check_mise_updates)
        tooltip="$tooltip\n󱌣 Mise $mise_updates"
    fi

    local total_updates=$((official_updates + aur_updates + flatpak_updates + snap_updates + brew_updates + mise_updates))
    echo "{\"total\":\"$total_updates\", \"tooltip\":\"$tooltip\"}"
}

check_ubuntu_updates() {
    local official_updates=0
    local flatpak_updates=0
    local snap_updates=0
    local brew_updates=0
    local mise_updates=0
    if command -v apt-get &>/dev/null; then
        official_updates=$(apt-get -s -o Debug::NoLocking=true upgrade | grep -c ^Inst)
    fi
    flatpak_updates=$(check_flatpak_updates)

    local tooltip="󰕈 Official $official_updates"
    [[ "$CHECK_FLATPAK" -eq 1 ]] && tooltip="$tooltip\n Flatpak $flatpak_updates"

    if [[ "$CHECK_SNAP" -eq 1 ]]; then
        snap_updates=$(check_snap_updates)
        tooltip="$tooltip\n Snap $snap_updates"
    fi

    if [[ "$CHECK_BREW" -eq 1 ]]; then
        brew_updates=$(check_brew_updates)
        tooltip="$tooltip\n Brew $brew_updates"
    fi

    if [[ "$CHECK_MISE" -eq 1 ]]; then
        mise_updates=$(check_mise_updates)
        tooltip="$tooltip\n󱌣 Mise $mise_updates"
    fi

    local total_updates=$((official_updates + flatpak_updates + snap_updates + brew_updates + mise_updates))
    echo "{\"total\":\"$total_updates\", \"tooltip\":\"$tooltip\"}"
}

check_fedora_updates() {
    local official_updates=0
    local flatpak_updates=0
    local snap_updates=0
    local brew_updates=0
    local mise_updates=0
    if command -v dnf &>/dev/null; then
        # dnf check-update exits 100 when updates are available — suppress that
        official_updates=$(dnf check-update -q 2>/dev/null | grep -v '^Loaded plugins' | grep -v '^No match for' | wc -l || true)
    fi
    flatpak_updates=$(check_flatpak_updates)

    local tooltip="󰣛 Official $official_updates"
    [[ "$CHECK_FLATPAK" -eq 1 ]] && tooltip="$tooltip\n Flatpak $flatpak_updates"

    if [[ "$CHECK_SNAP" -eq 1 ]]; then
        snap_updates=$(check_snap_updates)
        tooltip="$tooltip\n Snap $snap_updates"
    fi

    if [[ "$CHECK_BREW" -eq 1 ]]; then
        brew_updates=$(check_brew_updates)
        tooltip="$tooltip\n Brew $brew_updates"
    fi

    if [[ "$CHECK_MISE" -eq 1 ]]; then
        mise_updates=$(check_mise_updates)
        tooltip="$tooltip\n󱌣 Mise $mise_updates"
    fi

    local total_updates=$((official_updates + flatpak_updates + snap_updates + brew_updates + mise_updates))
    echo "{\"total\":\"$total_updates\", \"tooltip\":\"$tooltip\"}"
}

check_opensuse_updates() {
    local official_updates=0
    local flatpak_updates=0
    local snap_updates=0
    local brew_updates=0
    local mise_updates=0
    if command -v zypper &>/dev/null; then
        official_updates=$(zypper --quiet list-updates 2>/dev/null | grep -c '^v' || true)
    fi
    flatpak_updates=$(check_flatpak_updates)

    local tooltip=" Official $official_updates"
    [[ "$CHECK_FLATPAK" -eq 1 ]] && tooltip="$tooltip\n Flatpak $flatpak_updates"

    if [[ "$CHECK_SNAP" -eq 1 ]]; then
        snap_updates=$(check_snap_updates)
        tooltip="$tooltip\n Snap $snap_updates"
    fi

    if [[ "$CHECK_BREW" -eq 1 ]]; then
        brew_updates=$(check_brew_updates)
        tooltip="$tooltip\n Brew $brew_updates"
    fi

    if [[ "$CHECK_MISE" -eq 1 ]]; then
        mise_updates=$(check_mise_updates)
        tooltip="$tooltip\n󱌣 Mise $mise_updates"
    fi

    local total_updates=$((official_updates + flatpak_updates + snap_updates + brew_updates + mise_updates))
    echo "{\"total\":\"$total_updates\", \"tooltip\":\"$tooltip\"}"
}

# Function to execute command in terminal
execute_in_terminal() {
    local cmd="$1"
    # Only allow safe terminal names (no spaces, no shell metacharacters)
    if [[ ! "$TERMINAL" =~ ^[a-zA-Z0-9._-]+$ ]]; then
        echo "Error: Terminal name contains invalid characters."
        exit 1
    fi
    # Check if terminal exists in PATH
    if ! command -v "$TERMINAL" >/dev/null 2>&1; then
        echo "Error: Terminal '$TERMINAL' not found in PATH."
        exit 1
    fi

    if [[ "$(basename "$TERMINAL")" == "kitty" ]]; then
        "$TERMINAL" --title systemupdate sh -c "${cmd}"
    elif [[ "$(basename "$TERMINAL")" == "alacritty" ]]; then
        "$TERMINAL" --title systemupdate -e sh -c "${cmd}"
    elif [[ "$(basename "$TERMINAL")" == "wezterm" ]]; then
        "$TERMINAL" start --title systemupdate -- sh -c "${cmd}"
    else
        "$TERMINAL" sh -c "${cmd}"
    fi
}

update_arch() {
    if command -v paru &> /dev/null; then
		aur_helper="paru"
	else
		aur_helper="yay"
	fi

update_cmd="
    # Cute Penguin ASCII Art with tsumiki text
    echo '      .--.  '
    echo '     |o_o | '
    echo '     |:_/ | '
    echo '    //   \\ \\ '
    echo '   (|     | )'
    echo '  /\'\\_   _/\'\\'
    echo '  \\___)=(___/ '
    echo ''
    echo '   tsumiki chan'
    echo ''\

    $aur_helper -Syu
    if [[ "$CHECK_FLATPAK" -eq 1 ]]; then
        flatpak update -y || true
    fi
    if [[ "$CHECK_SNAP" -eq 1 ]]; then
        sudo snap refresh || true
    fi
    if [[ "$CHECK_BREW" -eq 1 ]]; then
        brew update && brew upgrade || true
    fi
    if [[ "$CHECK_MISE" -eq 1 ]]; then
        mise upgrade || true
    fi
    read -n 1 -p 'Press any key to continue...'
"

    execute_in_terminal "${update_cmd}"
    # --- dynamic tooltip construction ---
    local tooltip="󰣇 Official 0\n󰮯 AUR 0"
    [[ "$CHECK_FLATPAK" -eq 1 ]] && tooltip="$tooltip\n Flatpak 0"
    [[ "$CHECK_SNAP"   -eq 1 ]] && tooltip="$tooltip\n Snap 0"
    [[ "$CHECK_BREW"   -eq 1 ]] && tooltip="$tooltip\n Brew 0"
    [[ "$CHECK_MISE"   -eq 1 ]] && tooltip="$tooltip\n󱌣 Mise 0"

    echo "{\"total\":\"0\", \"tooltip\":\"$tooltip\"}"
}


update_ubuntu() {
    local update_cmd="
    sudo apt update && sudo apt upgrade -y
    "
    if [[ "$CHECK_FLATPAK" -eq 1 ]]; then
        update_cmd="$update_cmd
    flatpak update -y || true
    "
    fi
    if [[ "$CHECK_SNAP" -eq 1 ]]; then
        update_cmd="$update_cmd
    sudo snap refresh || true
    "
    fi
    if [[ "$CHECK_BREW" -eq 1 ]]; then
        update_cmd="$update_cmd
    brew update && brew upgrade || true
    "
    fi
    if [[ "$CHECK_MISE" -eq 1 ]]; then
        update_cmd="$update_cmd
    mise upgrade || true
    "
    fi
    update_cmd="$update_cmd
    read -n 1 -p 'Press any key to continue...'
    "
    execute_in_terminal "$update_cmd"

    # --- dynamic tooltip construction ---
    local tooltip="󰕈 Official 0"
    [[ "$CHECK_FLATPAK" -eq 1 ]] && tooltip="$tooltip\n Flatpak 0"
    [[ "$CHECK_SNAP"    -eq 1 ]] && tooltip="$tooltip\n Snap 0"
    [[ "$CHECK_BREW"    -eq 1 ]] && tooltip="$tooltip\n Brew 0"
    [[ "$CHECK_MISE"    -eq 1 ]] && tooltip="$tooltip\n󱌣 Mise 0"

    echo "{\"total\":\"0\", \"tooltip\":\"$tooltip\"}"
}

update_fedora() {
    local update_cmd="
    sudo dnf upgrade --assumeyes
    "
    if [[ "$CHECK_FLATPAK" -eq 1 ]]; then
        update_cmd="$update_cmd
    flatpak update -y || true
    "
    fi
    if [[ "$CHECK_SNAP" -eq 1 ]]; then
        update_cmd="$update_cmd
    sudo snap refresh || true
    "
    fi
    if [[ "$CHECK_BREW" -eq 1 ]]; then
        update_cmd="$update_cmd
    brew update && brew upgrade || true
    "
    fi
    if [[ "$CHECK_MISE" -eq 1 ]]; then
        update_cmd="$update_cmd
    mise upgrade || true
    "
    fi
    update_cmd="$update_cmd
    read -n 1 -p 'Press any key to continue...'
    "
    execute_in_terminal "$update_cmd"
    # --- dynamic tooltip construction ---
    local tooltip="󰣛 Official 0"
    [[ "$CHECK_FLATPAK" -eq 1 ]] && tooltip="$tooltip\n Flatpak 0"
    [[ "$CHECK_SNAP"    -eq 1 ]] && tooltip="$tooltip\n Snap 0"
    [[ "$CHECK_BREW"    -eq 1 ]] && tooltip="$tooltip\n Brew 0"
    [[ "$CHECK_MISE"    -eq 1 ]] && tooltip="$tooltip\n󱌣 Mise 0"

    echo "{\"total\":\"0\", \"tooltip\":\"$tooltip\"}"
}

update_opensuse() {
    local update_cmd="
    sudo zypper update -y
    "
    if [[ "$CHECK_FLATPAK" -eq 1 ]]; then
        update_cmd="$update_cmd
    flatpak update -y || true
    "
    fi
    if [[ "$CHECK_SNAP" -eq 1 ]]; then
        update_cmd="$update_cmd
    sudo snap refresh || true
    "
    fi
    if [[ "$CHECK_BREW" -eq 1 ]]; then
        update_cmd="$update_cmd
    brew update && brew upgrade || true
    "
    fi
    if [[ "$CHECK_MISE" -eq 1 ]]; then
        update_cmd="$update_cmd
    mise upgrade || true
    "
    fi
    update_cmd="$update_cmd
    read -n 1 -p 'Press any key to continue...'
    "
    execute_in_terminal "$update_cmd"
    # --- dynamic tooltip construction ---
    local tooltip=" Official 0"
    [[ "$CHECK_FLATPAK" -eq 1 ]] && tooltip="$tooltip\n Flatpak 0"
    [[ "$CHECK_SNAP"    -eq 1 ]] && tooltip="$tooltip\n Snap 0"
    [[ "$CHECK_BREW"    -eq 1 ]] && tooltip="$tooltip\n Brew 0"
    [[ "$CHECK_MISE"    -eq 1 ]] && tooltip="$tooltip\n󱌣 Mise 0"

    echo "{\"total\":\"0\", \"tooltip\":\"$tooltip\"}"
}

# New os= style argument parsing
for arg in "$@"; do
    case "$arg" in
        os=arch)   DISTRO="arch" ;;
        os=ubuntu) DISTRO="ubuntu" ;;
        os=fedora) DISTRO="fedora" ;;
        os=suse)   DISTRO="suse" ;;
        --terminal=*)
            # Extract terminal value and validate it contains only safe characters
            terminal_value="${arg#*=}"
            if [[ "$terminal_value" =~ ^[a-zA-Z0-9_-]+$ ]]; then
                TERMINAL="$terminal_value"
            else
                echo "Error: Terminal name contains invalid characters. Only alphanumeric, underscore, and dash allowed."
                exit 1
            fi
            ;;
        --flatpak) CHECK_FLATPAK=1 ;;
        --snap)    CHECK_SNAP=1 ;;
        --brew)    CHECK_BREW=1 ;;
        --mise)    CHECK_MISE=1 ;;
        up)        DO_UPDATE=1 ;;
        *)
            echo "Usage: $0 os=<arch|ubuntu|fedora|suse> [--terminal=<terminal>] [--flatpak] [--snap] [--brew] [--mise] [up]"
            exit 1
            ;;
    esac
done

# Validate that DISTRO was set
if [[ -z "$DISTRO" ]]; then
    echo "Error: Missing required argument 'os=<arch|ubuntu|fedora|suse>'"
    exit 1
fi

# Run appropriate action
case "$DISTRO" in
    arch)
        if (( DO_UPDATE )); then
            update_arch
        else
            check_arch_updates
        fi
        ;;
    ubuntu)
        if (( DO_UPDATE )); then
            update_ubuntu
        else
            check_ubuntu_updates
        fi
        ;;
    fedora)
        if (( DO_UPDATE )); then
            update_fedora
        else
            check_fedora_updates
        fi
        ;;
    suse)
        if (( DO_UPDATE )); then
            update_opensuse
        else
            check_opensuse_updates
        fi
        ;;
esac
