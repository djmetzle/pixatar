#!/bin/sh
# THIRD_PARTY_NOTICES.txt: the licenses of the crates compiled into the release .wasm.
#   sh tools/notices/notices.sh           regenerate it from Cargo.lock
#   sh tools/notices/notices.sh --check   fail (exit 1) if the committed file is stale against Cargo.lock
# Run the check at every dependency change. post-build.sh copies the file into dist/ beside the .wasm.
#
# Needs cargo-about, pinned (the org's pins rule: the newest release at least 14 days old, by checksum):
#   version 0.9.3 (2026-10-26), cargo-about-0.9.3-x86_64-unknown-linux-musl.tar.gz from
#   https://github.com/EmbarkStudios/cargo-about/releases/tag/0.9.3, sha256
#   3ad1e94ea1e63d69d1961f4fb15ccbbe9575d906111f96d2cb4dce6df48f71b4
# Put it on PATH, or name it in CARGO_ABOUT.
set -eu
pin=0.9.3
cd "$(dirname "$0")/../.."
ca=${CARGO_ABOUT:-cargo-about}
mode=${1:-write}
case "$mode" in write | --check) ;; *) echo "usage: notices.sh [--check]" >&2; exit 2 ;; esac
have=$("$ca" --version 2>/dev/null || true)
if [ "$have" != "cargo-about $pin" ]; then
  echo "notices.sh: needs cargo-about $pin (found: ${have:-none}); see this script's header" >&2
  exit 2
fi
tmp=$(mktemp -d)
trap 'rm -rf "${tmp:?}"' EXIT
# The crate sources first (network), then everything else offline and from Cargo.lock.
cargo fetch --locked --target wasm32-unknown-unknown >/dev/null 2>&1
cargo tree --locked --offline --target wasm32-unknown-unknown -e normal,no-proc-macro --prefix none -f '{p}' > "$tmp/tree.txt"
"$ca" generate --frozen -c tools/notices/about.toml --format json -o "$tmp/about.json" 2> "$tmp/about.log" || {
  cat "$tmp/about.log" >&2
  exit 1
}
python3 -I tools/notices/render.py "$tmp/tree.txt" "$tmp/about.json" pixatar > "$tmp/notices.txt"
crates=$(sed -n 's/^Crates (\([0-9]*\))$/\1/p' "$tmp/notices.txt")
if [ "$mode" = --check ]; then
  if cmp -s "$tmp/notices.txt" THIRD_PARTY_NOTICES.txt; then
    echo "NOTICES: OK ($crates crates)"
  else
    diff -u THIRD_PARTY_NOTICES.txt "$tmp/notices.txt" | head -40 || true
    echo "NOTICES: STALE: THIRD_PARTY_NOTICES.txt doesn't match Cargo.lock; run sh tools/notices/notices.sh" >&2
    exit 1
  fi
else
  cp "$tmp/notices.txt" THIRD_PARTY_NOTICES.txt
  echo "NOTICES: written ($crates crates)"
fi
