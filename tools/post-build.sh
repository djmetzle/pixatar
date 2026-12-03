#!/bin/sh
# Trunk.toml's post_build hook: after a release build, before trunk moves it into dist/, take the
# org's notes out of the staged site (tools/strip_dist.py), then check it (tools/check_dist.py). A
# failure fails `trunk build --release`. Debug builds (`trunk serve`) aren't touched.
set -eu
[ "${TRUNK_PROFILE:-}" = release ] || exit 0
python3 -I "${TRUNK_SOURCE_DIR:?}/tools/strip_dist.py" "${TRUNK_STAGING_DIR:?}"
exec python3 -I "${TRUNK_SOURCE_DIR:?}/tools/check_dist.py" "${TRUNK_STAGING_DIR:?}"
