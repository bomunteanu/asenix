#!/usr/bin/env bash
# Environment for the stage-0 simulation hub and its tests.
#
# Points everything at the dedicated `asenix-stage0-pg` container on port
# 55440 and refuses to run if the database URL would reach port 5432, where the
# owner's real database lives. Every `cargo test` and every hub start for
# stage 0 goes through this script.
#
# Two databases live in that container, so the test suite can never empty
# simulation data:
#   asenix_stage0_test  — `cargo test` (detected), or STAGE0_TARGET=test
#   asenix_stage0       — everything else: the simulation hub, the runner
#
#   scripts/stage0_env.sh cargo test --release --test unit
#   scripts/stage0_env.sh target/release/asenix-server --config config.stage0.toml
#   STAGE0_TARGET=test scripts/stage0_env.sh target/release/asenix-server --config config.stage0.toml
#   source scripts/stage0_env.sh        # export into the current shell instead (simulation DB)
#
# The values below are local test credentials for a disposable container.

_stage0_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

_stage0_target="${STAGE0_TARGET:-}"
if [[ -z "$_stage0_target" ]]; then
    if [[ "${1:-}" == "cargo" && ( "${2:-}" == "test" || "${2:-}" == "nextest" ) ]]; then
        _stage0_target="test"
    else
        _stage0_target="sim"
    fi
fi

case "$_stage0_target" in
    test) export DATABASE_URL="${STAGE0_TEST_DATABASE_URL:-postgres://asenix:asenix_stage0_pw@127.0.0.1:55440/asenix_stage0_test}" ;;
    sim)  export DATABASE_URL="${STAGE0_DATABASE_URL:-postgres://asenix:asenix_stage0_pw@127.0.0.1:55440/asenix_stage0}" ;;
    *)    echo "stage0_env.sh: STAGE0_TARGET must be 'test' or 'sim', got '$_stage0_target'" >&2
          return 1 2>/dev/null || exit 1 ;;
esac
export STAGE0_TARGET="$_stage0_target"

export OWNER_SECRET="${STAGE0_OWNER_SECRET:-stage0-local-owner-secret}"
export CARGO_TARGET_DIR="${_stage0_root}/target"
export CARGO_INCREMENTAL=0
# The release profile strips debuginfo by default, and on this macOS the
# stripped sqlx-macros proc-macro dylib is rejected by dyld ("mis-aligned
# LINKEDIT string pool"), failing the build. Not stripping avoids it.
export CARGO_PROFILE_RELEASE_STRIP=none
export CARGO_PROFILE_RELEASE_BUILD_OVERRIDE_STRIP=none
export ASENIX_HUB_CONFIG="${_stage0_root}/config.stage0.toml"
export ASENIX_HUB_URL="http://127.0.0.1:3100"
# The hub must use the built-in local ONNX model (cached in .fastembed_cache).
unset EMBEDDING_PROVIDER EMBEDDING_API_URL EMBEDDING_API_KEY

_stage0_error=""
case "$DATABASE_URL" in
    *:5432/*|*:5432\?*|*:5432)
        _stage0_error="DATABASE_URL points at port 5432 ($DATABASE_URL)" ;;
esac

_stage0_db="${DATABASE_URL##*/}"
_stage0_db="${_stage0_db%%\?*}"
if [[ "$_stage0_target" == "test" ]]; then
    case "$_stage0_db" in
        *_test) ;;
        *) _stage0_error="test database name '$_stage0_db' does not end in _test" ;;
    esac
else
    case "$_stage0_db" in
        *_stage0) ;;
        *) _stage0_error="simulation database name '$_stage0_db' does not end in _stage0" ;;
    esac
fi

if [[ -n "$_stage0_error" ]]; then
    echo "stage0_env.sh: refusing to continue: $_stage0_error" >&2
    unset DATABASE_URL
    # `return` when sourced, `exit` when executed.
    return 1 2>/dev/null || exit 1
fi

cd "$_stage0_root" || { return 1 2>/dev/null || exit 1; }

# Executed with a command: run it in this environment. Sourced: just export.
if [[ "${BASH_SOURCE[0]}" == "$0" && $# -gt 0 ]]; then
    exec "$@"
fi
