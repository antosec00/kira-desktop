#!/bin/sh
# The caller supplies the downloaded bytes on stdin. Only the administratively
# staged copy named here is passed to APT after checking its release checksum.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
unset APT_CONFIG DPKG_ROOT DPKG_ADMINDIR BASH_ENV ENV

invalid() { printf '%s\n' 'Invalid verified package arguments.' >&2; exit 2; }
[ "$(/usr/bin/id -u)" = 0 ] || invalid
[ "$#" = 3 ] || { [ "$#" = 4 ] && [ "$4" = "--notify" ]; } || invalid
mode=$1 name=$2 expected=$3 notify=${4:-}
case $name in [a-zA-Z0-9]*.deb) ;; *) invalid ;; esac
case $name in *[!a-zA-Z0-9_.+~-]*) invalid ;; esac
[ "${#name}" -le 185 ] && [ "${#expected}" = 64 ] || invalid
case $expected in *[!0-9a-f]*) invalid ;; esac
case $mode in
    terminal) set -- /usr/bin/apt install --no-remove ;;
    gui) set -- /usr/bin/apt-get install -y --no-remove ;;
    install) set -- /usr/bin/apt install -y --no-remove ;;
    replace) set -- /usr/bin/apt install -y ;;
    confirm-replace) set -- /usr/bin/apt install ;;
    *) invalid ;;
esac
if [ "$notify" = "--notify" ]; then printf '%s\n' 'Kira: administrator authorized installation'; fi

umask 077
for parent in /var /var/cache /var/cache/apt /var/cache/apt/archives; do
    if [ -L "$parent" ] || [ ! -d "$parent" ] || [ "$(/usr/bin/stat -c %u -- "$parent")" != 0 ]; then
        printf '%s\n' 'APT staging requires an administrative cache directory.' >&2
        exit 1
    fi
    permissions=$(/usr/bin/stat -c %a -- "$parent")
    if [ "$((0$permissions & 022))" != 0 ]; then
        printf '%s\n' 'APT staging requires an administrative cache directory.' >&2
        exit 1
    fi
done
stage=$(/usr/bin/mktemp -d -- /var/cache/apt/archives/kira-XXXXXXXX)
trap '/usr/bin/rm -rf -- "$stage"' EXIT
trap ':' INT HUP TERM
package=$stage/$name
# Read at most one byte more than the supported 512 MiB package limit.
/usr/bin/head -c 536870913 > "$package"
size=$(/usr/bin/wc -c < "$package")
actual=$(/usr/bin/sha256sum < "$package")
if [ "$size" -eq 0 ] || [ "$size" -gt 536870912 ] || [ "${actual%% *}" != "$expected" ]; then
    printf '%s\n' 'The staged package does not match the verified release.' >&2
    exit 1
fi
# _apt can read the verified package; its directory and contents are root-owned.
/usr/bin/chmod 0644 "$package"
/usr/bin/chmod 0755 "$stage"
umask 022
case $mode in
    terminal|confirm-replace)
        if (: </dev/tty) 2>/dev/null; then
            # Give APT the foreground terminal group. With sudo-rs, APT 3 can
            # otherwise stop on SIGTTOU while flushing input before its prompt.
            set -m
            "$@" "$package" </dev/tty
        else
            "$@" "$package" </dev/null
        fi ;;
    *) DEBIAN_FRONTEND=noninteractive "$@" "$package" </dev/null ;;
esac
