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
# The folder must not be in a git work tree or a cloud-synced folder. The
# script checks that the keys are Ed25519 and that a test signature is the
# prehashed Ed25519 kind the app accepts, whatever minisign version is
# installed. It prints only the public keys and the command that uploads the
# main key. It never prints a secret key and never touches GitHub itself.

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
refuse() {
    [ "$created" = 1 ] && rmdir -- "$dest" 2>/dev/null
    die "$*"
}
case "$dest/" in
    "$repo_root/"*) refuse "$dest is inside the repository; pick a folder outside it" ;;
esac
# No git work tree: a stray "git add -A" must never be able to pick up a key.
if command -v git >/dev/null 2>&1 \
        && [ "$(git -C "$dest" rev-parse --is-inside-work-tree 2>/dev/null || true)" = "true" ]; then
    refuse "$dest is inside a git work tree; pick a folder outside any repository"
fi
# No synced folder: the main key must not end up in someone else's cloud.
lc_dest="$(printf '%s/' "$dest" | tr '[:upper:]' '[:lower:]')"
case "$lc_dest" in
    */dropbox/*|*/dropbox\ \(*|*/onedrive*/*|*/google\ drive/*|*/googledrive/*|\
    */my\ drive/*|*/icloud*/*|*/mobile\ documents/*|*/library/cloudstorage/*|\
    */nextcloud/*|*/owncloud/*|*/pcloud*/*|*/mega/*|*/megasync/*|*/sync.com/*|\
    */box/*|*/box\ sync/*|*/synologydrive/*|*/seafile/*|*/syncthing/*|*/resilio*/*)
        refuse "$dest looks like a cloud-synced folder; pick a local, unsynced folder" ;;
esac
d="$dest"
while :; do
    for marker in .stfolder .dropbox .dropbox.cache .sync .nextcloudsync.log .owncloudsync.log; do
        [ -e "$d/$marker" ] && refuse "$d contains $marker (a sync tool's folder); pick a local, unsynced folder"
    done
    [ "$d" = "/" ] && break
    d="$(dirname -- "$d")"
done
# $dest is absolute (pwd -P), so it cannot look like an option; BSD chmod rejects "--" after the mode.
chmod 700 "$dest"
for f in main.key main.pub backup.key backup.pub; do
    [ -e "$dest/$f" ] && refuse "$dest/$f already exists; refusing to overwrite keys"
done

# The app accepts only Ed25519 keys and prehashed Ed25519 ("ED")
# signatures. minisign 0.11 and 0.12 make nothing else. Minisign 2 makes
# post-quantum (SLH-DSA) keys by default and needs -E for Ed25519. Detect
# which one is installed, and check the result below either way.
version_text="$(minisign -v 2>&1 || true)"
major="$(printf '%s\n' "$version_text" | sed -n '1s/^[^0-9]*\([0-9][0-9]*\)\..*/\1/p')"
help_text="$(minisign -h 2>&1 || true)"
ed_flag=""
if grep -qE '(^|[[:space:]]|\[)-E([[:space:]]|\]|$)' <<<"$help_text"; then
    ed_flag="-E"
elif [ -n "$major" ] && [ "$major" -ge 2 ]; then
    die "$version_text has no -E option for Ed25519 keys; install a version that has it (or 0.11/0.12)"
fi
echo "Using ${version_text:-minisign}${ed_flag:+ with $ed_flag}"

# decode_line <file> <n>: base64-decode line n of file into $dest/.decoded.
decode_line() {
    sed -n "${2}p" "$1" | base64 --decode > "$dest/.decoded" 2>/dev/null || return 1
}
check_public_key() {
    decode_line "$1" 2 || die "$1: public key is not base64"
    [ "$(head -c 2 "$dest/.decoded")" = "Ed" ] && [ "$(wc -c < "$dest/.decoded" | tr -d ' ')" = 42 ] \
        || die "$1 is not an Ed25519 minisign key; this minisign cannot make the keys the app needs"
}

# If anything below fails, remove what was made so a re-run starts clean
# (the keys would be unusable anyway).
on_exit() {
    status=$?
    rm -f -- "$dest/.decoded" "$dest/.selftest" "$dest/.selftest.minisig"
    if [ "$status" -ne 0 ]; then
        rm -f -- "$dest/main.key" "$dest/main.pub" "$dest/backup.key" "$dest/backup.pub"
    fi
}
trap on_exit EXIT

echo "Creating the main key (no password; it will live in the GitHub secret)..."
# shellcheck disable=SC2086 # empty or "-E", intentionally unquoted
minisign -G $ed_flag -W -p "$dest/main.pub" -s "$dest/main.key"

echo
echo "Creating the backup key. minisign will ask for a password: choose a strong one and store it safely."
# shellcheck disable=SC2086
minisign -G $ed_flag -p "$dest/backup.pub" -s "$dest/backup.key"

check_public_key "$dest/main.pub"
check_public_key "$dest/backup.pub"

# Sign a test file the way the release workflow does and check that the
# signature is prehashed Ed25519 and verifies.
selftest="$dest/.selftest"
printf 'flintwave update key self-test\n' > "$selftest"
minisign -S -s "$dest/main.key" -m "$selftest" -x "$selftest.minisig" -t "self-test" < /dev/null >/dev/null
decode_line "$selftest.minisig" 2 || die "self-test signature is not base64"
[ "$(head -c 2 "$dest/.decoded")" = "ED" ] && [ "$(wc -c < "$dest/.decoded" | tr -d ' ')" = 74 ] \
    || die "minisign did not make a prehashed Ed25519 (ED) signature; the app would reject it"
minisign -V -p "$dest/main.pub" -m "$selftest" -x "$selftest.minisig" >/dev/null \
    || die "self-test signature did not verify"

main_pub="$(sed -n 2p "$dest/main.pub")"
backup_pub="$(sed -n 2p "$dest/backup.pub")"

cat <<EOF

Done. Keys are in $dest

1. Paste the two public keys into UPDATE_PUBLIC_KEYS in updater.py
   (main first, backup second), replacing the placeholders:

    "$main_pub",
    "$backup_pub",

2. In the repository settings (all three are required):
   * Settings > Environments > New environment "release": add yourself as
     the required reviewer, and under "Deployment branches and tags" choose
     "Selected branches and tags" with the single tag rule v*.
   * Settings > Rules > Rulesets > New tag ruleset: target v*, restrict
     creations, updates and deletions, with only yourself in the bypass
     list.
   * Upload the main secret key as an ENVIRONMENT secret of "release" (never
     as a repository secret, which every workflow could read):

    gh secret set UPDATE_SIGNING_KEY --env release -R $REPO_SLUG < "$dest/main.key"

3. Move backup.key to offline storage. After the upload you may also delete
   main.key from this computer: GitHub keeps the only copy CI needs, and the
   backup key is how you replace it.
EOF
