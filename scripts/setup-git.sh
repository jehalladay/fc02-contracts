#!/usr/bin/env bash
# setup-git.sh — wire this clone up to the commit convention.
#
# Run via `bash scripts/setup-git.sh`, or automatically by a `prepare`
# lifecycle script. Safe to run repeatedly.
#
# Sets three repository-local git settings:
#
#   commit.template    .gitmessage, so `git commit` opens the seven-section
#                      narrative skeleton already filled in.
#
#   core.hooksPath     .githooks, so the commit-msg hook is version controlled
#                      instead of living untracked in .git/hooks. If another tool
#                      already owns core.hooksPath — `bd init` points it at
#                      .beads/hooks for its sync hooks — that setting is LEFT
#                      ALONE and our commit-msg hook is installed into the
#                      directory it names. Overwriting it would silently disable
#                      the other tool's hooks.
#
#   core.commentChar   ';' instead of '#'. This one is NOT cosmetic. When git
#                      cleans up a message from the editor it deletes every line
#                      that starts with the comment character. The body headings
#                      start with '##', so leaving the comment character as '#'
#                      silently deletes the entire narrative between the editor
#                      and the commit. Verified: with '#', a '## Problem' line
#                      never reaches the commit.
#
# All three are local to this clone. Nothing here touches global git config.
#
# ---------------------------------------------------------------------------
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

cd "$PKG_ROOT"

if ! git rev-parse --git-dir >/dev/null 2>&1; then
  echo "Not a git repository, skipping git setup." >&2
  exit 0
fi

git config commit.template .gitmessage
git config core.commentChar ";"

# Cooperate with whoever already owns core.hooksPath rather than seizing it.
existing_hooks_path="$(git config --get core.hooksPath || true)"
if [ -z "$existing_hooks_path" ]; then
  git config core.hooksPath .githooks
  hooks_dir="$PKG_ROOT/.githooks"
  hooks_owner="ours"
else
  # Resolve relative to the repo root, matching git's own interpretation.
  case "$existing_hooks_path" in
    /*) hooks_dir="$existing_hooks_path" ;;
    *)  hooks_dir="$PKG_ROOT/$existing_hooks_path" ;;
  esac
  hooks_owner="pre-existing ($existing_hooks_path)"
fi

# Mirror our commit-msg hook into the active hooks dir when that is not ours, so
# the convention survives another tool taking over core.hooksPath.
if [ "$hooks_dir" != "$PKG_ROOT/.githooks" ] && [ -d "$hooks_dir" ]; then
  cp "$PKG_ROOT/.githooks/commit-msg" "$hooks_dir/commit-msg"
fi

# core.hooksPath does not make the hooks executable; a checkout that lost the
# bit would silently stop enforcing the convention.
chmod +x "$PKG_ROOT"/.githooks/* 2>/dev/null || true
chmod +x "$hooks_dir"/* 2>/dev/null || true

echo "git configured for this clone:"
echo "  commit.template  = $(git config --get commit.template)"
echo "  core.hooksPath   = $(git config --get core.hooksPath)  [$hooks_owner]"
echo "  core.commentChar = $(git config --get core.commentChar)"
echo "  commit-msg hook  = $hooks_dir/commit-msg"
