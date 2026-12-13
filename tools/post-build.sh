#!/bin/sh
# Trunk.toml's post_build hook: after a release build, before trunk moves it into dist/, add
# THIRD_PARTY_NOTICES.txt, take the org's notes out of the staged site (tools/strip_dist.py), then
# check it (tools/check_dist.py). A
# failure fails `trunk build --release`. Debug builds (`trunk serve`) aren't touched.
set -eu
[ "${TRUNK_PROFILE:-}" = release ] || exit 0
# The licenses of the crates in the .wasm, served beside it (tools/notices/notices.sh writes the file;
# its --check says whether it is current with Cargo.lock).
cp "${TRUNK_SOURCE_DIR:?}/THIRD_PARTY_NOTICES.txt" "${TRUNK_STAGING_DIR:?}/THIRD_PARTY_NOTICES.txt"
python3 -I "${TRUNK_SOURCE_DIR:?}/tools/strip_dist.py" "${TRUNK_STAGING_DIR:?}"
exec python3 -I "${TRUNK_SOURCE_DIR:?}/tools/check_dist.py" "${TRUNK_STAGING_DIR:?}"
