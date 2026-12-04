#!/usr/bin/env bash
# Auto-update for the Race Condition server: run by race-condition-update.timer every 5 minutes.
#
# If origin/main has a new commit, run the test suite on it in a separate git worktree. Only if
# the tests pass does the live checkout move to that commit and the server restart. A commit
# that fails is remembered and skipped, so the server stays on the last good one until a newer
# commit arrives. Games survive the restart (they are saved as seed + moves and replayed).
#
# Settings (all optional; put them in ~/.config/race-condition-update.env):
#   RACE_REPO      the live checkout                 (default: ~/echoes)
#   RACE_BRANCH    the branch that goes live         (default: main)
#   RACE_SERVICE   the systemd user service          (default: race-condition)
#   RACE_TEST_CMD  run inside the new commit         (default: python3 -m pytest -q -x -p no:cacheprovider)
#
# Run it by hand to update now:  ~/echoes/deploy/update.sh
# What it did:                   journalctl --user -u race-condition-update -n 20
#
# The whole script is one function, called on the last line: bash reads a script as it runs,
# and this script can replace itself when it updates the checkout.

main() {
    set -uo pipefail
    local repo=${RACE_REPO:-$HOME/echoes}
    local branch=${RACE_BRANCH:-main}
    local service=${RACE_SERVICE:-race-condition}
    local test_cmd=${RACE_TEST_CMD:-python3 -m pytest -q -x -p no:cacheprovider}
    local state=${XDG_CACHE_HOME:-$HOME/.cache}/race-condition
    mkdir -p "$state"

    cd "$repo" || { echo "no checkout at $repo"; return 1; }
    exec 9>"$state/lock"
    flock -n 9 || { echo "another update is running"; return 0; }

    if ! git fetch --quiet origin "$branch"; then
        echo "could not fetch origin/$branch (offline?); trying again next time"
        return 1
    fi
    local new cur
    new=$(git rev-parse FETCH_HEAD) || return 1
    cur=$(git rev-parse HEAD) || return 1
    if [ "$new" = "$cur" ]; then
        return 0                                   # up to date: stay quiet
    fi
    if grep -qx "$new" "$state/failed" 2>/dev/null; then
        return 0                                   # already failed its tests; wait for a newer commit
    fi
    if ! git merge-base --is-ancestor "$cur" "$new"; then
        echo "the checkout ($(git rev-parse --short HEAD)) has commits that are not on origin/$branch; not updating"
        return 1
    fi
    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        echo "the checkout has uncommitted changes; not updating (see: git -C $repo status)"
        return 1
    fi
    if [ -z "${RACE_TEST_CMD:-}" ] && ! python3 -c "import pytest" 2>/dev/null; then
        echo "pytest is not installed, so updates cannot be tested: sudo apt install python3-pytest"
        return 1
    fi

    local short wt ok=1
    short=$(git rev-parse --short "$new")
    wt=$(mktemp -d "${TMPDIR:-/tmp}/race-update.XXXXXX")
    git worktree add --quiet --detach "$wt" "$new" || { rmdir "$wt"; return 1; }
    echo "testing $short: $(git log -1 --format=%s "$new")"
    if (cd "$wt" && $test_cmd) >"$state/last-test.log" 2>&1; then
        ok=0
    fi
    git worktree remove --force "$wt"

    if [ "$ok" -ne 0 ]; then
        echo "$new" >>"$state/failed"
        echo "tests FAILED on $short; still running $(git rev-parse --short "$cur"). Output: $state/last-test.log"
        tail -n 15 "$state/last-test.log"
        return 1
    fi
    git checkout --quiet -B "$branch" "$new" || return 1
    git branch --quiet --set-upstream-to="origin/$branch" "$branch" 2>/dev/null || true
    if systemctl --user restart "$service"; then
        echo "updated $(git rev-parse --short "$cur") -> $short and restarted $service"
    else
        echo "updated to $short but could not restart $service"
        return 1
    fi
}

main "$@"; exit
