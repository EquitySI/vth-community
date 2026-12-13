#!/usr/bin/env bash
# Run `make check` on one exact commit of this repository in a clean checkout and record the
# result as the commit status `local/make-check`.
#
# Usage: scripts/check_head.sh [--no-post] <40-hex sha>
# Exit:  0 success, 1 failure (the code), 2 refused or bad usage, 3 error (could not run).
#
# The repository, the core and its pin are read at run time: the repository from `gh`, the core
# and the pin from the one `git+https://github.com/<owner>/<name>@<sha>` URL in the commit's
# .github/workflows/check.yml. When the commit has a CORE_REVISION file, it must equal the pin.
#
# The only data sent is the status: state, context and a description of the form
# "make check exit <n> at <sha7>, core <pin7>; local run, not Actions" (`-` when not known).
set -euo pipefail

# The result must come from the commit alone: these let the caller's shell make `make` or pytest
# skip or ignore a check, or make Python import code from outside the checkout.
unset MAKEFLAGS GNUMAKEFLAGS MAKEFILES PYTEST_ADDOPTS PYTHONPATH

CONTEXT="local/make-check"
PIN_PATTERN='git\+https://github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+@[0-9a-f]{40}'
# pip and urllib3 messages that mean a download failed, not the package. A 404 from the package
# index (a missing or misspelled dependency) matches none of them: that is the code.
NETWORK_PATTERN='NewConnectionError|ConnectTimeoutError|ReadTimeoutError|ProxyError|SSLError'
NETWORK_PATTERN+='|ConnectionError|ProtocolError|IncompleteRead|Max retries exceeded'
NETWORK_PATTERN+='|Failed to establish a new connection|Connection refused|Connection reset'
NETWORK_PATTERN+='|Network is unreachable|Temporary failure in name resolution'
NETWORK_PATTERN+='|Name or service not known|Read timed out|RemoteDisconnected|NameResolutionError'
NETWORK_PATTERN+='|error: (connection-failed|incomplete-download)|HTTP error [0-9]{3} while getting'
NETWORK_PATTERN+='|(403|429) Client Error|5[0-9]{2} Server Error'

usage() {
    echo "usage: scripts/check_head.sh [--no-post] <40-hex sha>" >&2
    exit 2
}

POST=1
if [[ "${1:-}" == "--no-post" ]]; then
    POST=0
    shift
fi
[[ $# -eq 1 && "$1" =~ ^[0-9a-f]{40}$ ]] || usage
SHA="$1"

REPO=""
PIN=""
MAKE_EXIT="-"
STEP="find the repository root"
STARTED=0
DONE=0
T=""

# Print the result line and, after `pending` went out, post the same state.
report() {
    local state="$1"
    local pin7="${PIN:0:7}"
    DONE=1
    echo "${CONTEXT} ${state} at ${SHA} (make check exit ${MAKE_EXIT}, core ${pin7:--})"
    if [[ "$STARTED" -eq 1 ]]; then
        post "$state"
    fi
}

post() {
    local state="$1"
    local pin7="${PIN:0:7}"
    local description="make check exit ${MAKE_EXIT} at ${SHA:0:7}, core ${pin7:--}"
    if [[ "$POST" -eq 0 ]]; then
        return 0
    fi
    if ! gh api --method POST "repos/${REPO}/statuses/${SHA}" -f state="$state" \
        -f context="$CONTEXT" -f description="${description}; local run, not Actions" --silent; then
        echo "check_head: could not post the ${state} status to ${REPO}" >&2
        return 1
    fi
}

finish() {
    local code="$2"
    report "$1" || code=3
    exit "$code"
}

# The EXIT trap runs this; ShellCheck 0.11 misses a trap handler once a script calls exit.
# shellcheck disable=SC2329
cleanup() {
    local code=$?
    if [[ "$DONE" -eq 0 ]]; then
        echo "check_head: error: could not ${STEP}" >&2
        report error || true
        code=3
    fi
    if [[ -n "$T" ]]; then
        git worktree remove --force "$T/src" 2>/dev/null || true
        git worktree prune
        rm -rf "$T"
    fi
    exit "$code"
}
trap 'cleanup' EXIT
trap 'exit 3' INT TERM HUP

cd "$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"
STEP="read the repository name"
# Name origin: left to itself, gh prefers an `upstream` remote, whose branches are not checked.
ORIGIN="$(git remote get-url origin)"
REPO="$(gh repo view "$ORIGIN" --json nameWithOwner --jq .nameWithOwner)"
STEP="fetch the branches of origin"
# Only this script writes these refs, and --prune keeps them equal to the branches origin has
# now. refs/remotes/origin can hold deleted branches, or pull request heads under a local refspec.
BRANCHES="refs/check-head/origin"
git fetch --quiet --prune --no-tags origin "+refs/heads/*:${BRANCHES}/*"

if ! git cat-file -e "${SHA}^{commit}" 2>/dev/null \
    || [[ -z "$(git for-each-ref --contains "$SHA" "$BRANCHES")" ]]; then
    echo "check_head: refused: ${SHA} is on no branch of ${REPO} (a fork pull request head is" \
        "never run with this machine's GitHub login)" >&2
    DONE=1
    exit 2
fi

STEP="post the pending status"
STARTED=1
post pending

STEP="check out ${SHA}"
T="$(mktemp -d)"
git worktree add --quiet --detach "$T/src" "$SHA"

STEP="read the core pin from .github/workflows/check.yml"
mapfile -t URLS < <(grep -oE "$PIN_PATTERN" "$T/src/.github/workflows/check.yml" || true)
if [[ "${#URLS[@]}" -ne 1 ]]; then
    echo "check_head: expected one pinned core URL in .github/workflows/check.yml," \
        "found ${#URLS[@]}" >&2
    finish error 3
fi
URL="${URLS[0]#git+https://github.com/}"
CORE="${URL%@*}"
PIN="${URL##*@}"
REVISION_FILE="$T/src/CORE_REVISION"
if [[ -f "$REVISION_FILE" && "$(tr -d '[:space:]' < "$REVISION_FILE")" != "$PIN" ]]; then
    echo "check_head: CORE_REVISION differs from the pin ${PIN} in .github/workflows/check.yml" >&2
    finish failure 1
fi

STEP="clone ${CORE} at ${PIN}"
gh repo clone "$CORE" "$T/core" -- --quiet
git -C "$T/core" checkout --quiet "$PIN"

STEP="create the virtual environment"
uv venv --quiet --seed --python 3.12 "$T/venv"
export VIRTUAL_ENV="$T/venv"
export CARGO_TARGET_DIR="${CHECK_HEAD_CARGO_TARGET:-$HOME/.cache/contrib-check/cargo-target}"
mkdir -p "$CARGO_TARGET_DIR"
if [[ -d "$HOME/.cargo/bin" ]]; then
    PATH="$HOME/.cargo/bin:$PATH"
fi
export PATH="$VIRTUAL_ENV/bin:$PATH"

if ! VT_CORE_PATH="$T/core" make -C "$T/src" install-core; then
    echo "check_head: make install-core failed: the core did not install" >&2
    finish error 3
fi

if ! PIP_LOG="$T/pip.log" make -C "$T/src" install 2>&1 | tee "$T/install.log"; then
    # pip names some causes only in its debug log, for example an index that answers 503.
    if grep -qsE "$NETWORK_PATTERN" "$T/install.log" "$T/pip.log"; then
        echo "check_head: make install failed on a download or network error" >&2
        finish error 3
    fi
    finish failure 1
fi

MAKE_EXIT=0
env -u VT_HOME -u VT_ALPHAS_DIR -u VT_CONNECTORS make -C "$T/src" check || MAKE_EXIT=$?
if [[ "$MAKE_EXIT" -eq 0 ]]; then
    finish success 0
fi
finish failure 1
