#!/usr/bin/env bash
# Push to both remotes: forgejo (primary) and github (the HACS mirror).
#
# Usage:
#   scripts/push_all.sh <git-push-args...>
# e.g.:
#   scripts/push_all.sh main
#   scripts/push_all.sh --tags
#
# Requires credentials for both remotes to be configured (credential
# helper, SSH agent, or remote URLs with tokens).
set -euo pipefail
cd "$(dirname "$0")/.."

git push forgejo "$@"
git push github "$@"