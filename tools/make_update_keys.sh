#!/usr/bin/env bash
# Generate the update-signing keys for FlintWave Flash releases.
#
#   tools/make_update_keys.sh /path/to/a/private/folder
#
# Run this yourself, on your own machine, once. It needs minisign
# (https://jedisct1.github.io/minisign/; Fedora: dnf install minisign,
# Debian/Ubuntu: apt install minisign, macOS: brew install minisign).
#
# It creates two Ed25519 key pairs in the folder you name, which must be
# outside this repository:
#
#   main.key / main.pub      signs every release. No password: it is stored
#                            only as the GitHub secret UPDATE_SIGNING_KEY of
#                            the "release" environment.
#   backup.key / backup.pub  for replacing the main key if it is lost or
#                            leaked. minisign asks you for a password. Keep it
#                            offline (USB stick, password manager).
#
# It prints only the public keys and the command that uploads the main key.
# It never prints a secret key and never touches GitHub itself.

set -euo pipefail

REPO_SLUG="FlintWave/flintwave-kdh-flasher"

die() { echo "error: $*" >&2; exit 1; }

[ $# -eq 1 ] || die "usage: $0 <folder outside the repository>"
command -v minisign >/dev/null 2>&1 || die "minisign is not installed (see the comment at the top of this script)"

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"

umask 077
created=0
if [ ! -d "$1" ]; then
    mkdir -p -- "$1"
    created=1
fi
dest="$(cd -- "$1" && pwd -P)"
case "$dest/" in
    "$repo_root/"*)
        [ "$created" = 1 ] && rmdir -- "$dest"
        die "$dest is inside the repository; pick a folder outside it" ;;
esac
chmod 700 -- "$dest"
for f in main.key main.pub backup.key backup.pub; do
    [ -e "$dest/$f" ] && die "$dest/$f already exists; refusing to overwrite keys"
done

# Newer minisign releases default to post-quantum keys and need -E for
# Ed25519. Older ones (0.11, as on Ubuntu 24.04, which the release workflow
# signs with) only make Ed25519 keys and have no -E.
ed_flag=""
help_text="$(minisign -h 2>&1 || true)"
if grep -qE '(^|[[:space:]])-E([[:space:]]|$)' <<<"$help_text"; then
    ed_flag="-E"
fi

echo "Creating the main key (no password; it will live in the GitHub secret)..."
# shellcheck disable=SC2086 # empty or "-E", intentionally unquoted
minisign -G $ed_flag -W -p "$dest/main.pub" -s "$dest/main.key"

echo
echo "Creating the backup key. minisign will ask for a password: choose a strong one and store it safely."
# shellcheck disable=SC2086
minisign -G $ed_flag -p "$dest/backup.pub" -s "$dest/backup.key"

main_pub="$(sed -n 2p "$dest/main.pub")"
backup_pub="$(sed -n 2p "$dest/backup.pub")"
for k in "$main_pub" "$backup_pub"; do
    case "$k" in
        RW*) ;;
        *) die "minisign did not create an Ed25519 key (public key does not start with RW)" ;;
    esac
done

cat <<EOF

Done. Keys are in $dest

1. Paste the two public keys into UPDATE_PUBLIC_KEYS in updater.py
   (main first, backup second), replacing the placeholders:

    "$main_pub",
    "$backup_pub",

2. Create the "release" environment in the repository settings (Settings >
   Environments), add yourself as a required reviewer, then upload the main
   secret key to it:

    gh secret set UPDATE_SIGNING_KEY --env release -R $REPO_SLUG < "$dest/main.key"

3. Move backup.key to offline storage. After the upload you may also delete
   main.key from this computer: GitHub keeps the only copy CI needs, and the
   backup key is how you replace it.
EOF
