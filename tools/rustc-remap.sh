#!/bin/sh
# Cargo runs rustc through this (.cargo/config.toml, build.rustc-wrapper): cargo <wrapper> <rustc> <args>.
# It adds --remap-path-prefix, so the build machine's paths never reach a binary: a panic message
# in the .wasm names a crate's file as /cargo/registry/src/..., never the home directory, and the
# checkout as ./src/... The stable compiler has no other way to do it (Cargo's trim-paths is still
# unstable), and rustflags in config.toml can't name $HOME. When several prefixes match, rustc
# applies the last one, so the most specific comes last. tools/check_dist.py fails a release build
# whose .wasm still holds /home/ or /.cargo/registry.
#
# Cargo doesn't count a wrapper's flags in its fingerprints, so a target directory built before
# this wrapper keeps its old objects: `cargo clean` it once.
set -eu
rustc=$1
shift
if [ -n "${HOME:-}" ]; then
  set -- "$@" "--remap-path-prefix=$HOME=/user"
fi
if [ -n "${CARGO_HOME:-}${HOME:-}" ]; then
  set -- "$@" "--remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=/cargo"
fi
set -- "$@" "--remap-path-prefix=$PWD=."
exec "$rustc" "$@"
