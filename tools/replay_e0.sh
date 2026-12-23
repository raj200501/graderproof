#!/usr/bin/env bash
# Replay the frozen E0 audit offline from its provenance commit (`make replay-e0`, NC-07).
#
# 1. Clone this repository into runs/replay-e0/src and check out provenance.git_sha of
#    artifacts/e0/summary.json, the commit that ran the audit.
# 2. Run `uv sync --locked` there, so the frozen code runs with its own locked dependencies.
# 3. Copy the banked E0 model store and usage ledger into runs/replay-e0/. The banked
#    files are only read.
# 4. Run the recorded audit command (provenance.command) with the frozen interpreter
#    through tools/replay_e0_pin.py, with model calls disabled and its output, execution
#    cache, and review queue under runs/replay-e0/. That script serves the banked
#    reference outcome for the one clock-dependent requirements item (tasks:sales-report
#    writes the current time into report.json as generated_at); the frozen code is not
#    edited.
# 5. Check that the store and ledger copies are unchanged (no model call was requested),
#    then compare tasks.jsonl, variants.jsonl, and the summary aggregate with artifacts/e0
#    through tools/replay_compare.py, which also writes runs/replay-e0/replay.json.
#
# Every grader run is re-executed in a fresh cache, so this takes about 8 minutes. It needs
# git, uv, and bubblewrap (the recorded command uses --sandbox bwrap). uv may need the
# network once to install the frozen commit's locked dependencies; no model is called.
# Set REPLAY_DIR to write somewhere other than runs/replay-e0.
set -euo pipefail

repo=$(git rev-parse --show-toplevel)
cd "$repo"
mkdir -p "${REPLAY_DIR:-runs/replay-e0}"
dir=$(cd "${REPLAY_DIR:-runs/replay-e0}" && pwd)
summary="$repo/artifacts/e0/summary.json"
py() { uv run --frozen python "$@"; }

sha=$(py -c 'import json, sys; print(json.load(open(sys.argv[1]))["provenance"]["git_sha"])' \
    "$summary")
if ! git cat-file -e "${sha}^{commit}" 2>/dev/null; then
    echo "replay-e0: commit $sha is not in this clone (try 'git fetch --unshallow')" >&2
    exit 1
fi

src="$dir/src"
if [ -d "$src/.git" ] && [ "$(git -C "$src" rev-parse HEAD)" = "$sha" ] \
    && [ -z "$(git -C "$src" status --porcelain)" ]; then
    echo "replay-e0: reusing the checkout of ${sha:0:12} in $src"
else
    rm -rf "$src"
    git clone --quiet --no-checkout "$repo" "$src"
    git -C "$src" checkout --quiet --detach "$sha"
    echo "replay-e0: checked out ${sha:0:12} in $src"
fi
(cd "$src" && env -u VIRTUAL_ENV -u UV_PROJECT_ENVIRONMENT uv sync --locked --quiet)

rm -rf "$dir/out" "$dir/cache" "$dir/review_queue" "$dir/store" "$dir/replay.json"
cp -R "$repo/artifacts/model_calls/e0" "$dir/store"
cp "$repo/artifacts/usage/ledger.jsonl" "$dir/ledger.jsonl"

start=$(date +%s)
(
    cd "$src"
    env -u VIRTUAL_ENV GRADERPROOF_NO_MODEL_CALLS=1 .venv/bin/python -I \
        "$repo/tools/replay_e0_pin.py" --summary "$summary" --replay-dir "$dir" \
        --store "$dir/store" --ledger "$dir/ledger.jsonl"
) 2>&1 | tee "$dir/audit.log"
echo "replay-e0: the frozen audit finished in $(($(date +%s) - start)) s (log: $dir/audit.log)"

if diff -rq "$repo/artifacts/model_calls/e0" "$dir/store" >/dev/null \
    && cmp -s "$repo/artifacts/usage/ledger.jsonl" "$dir/ledger.jsonl"; then
    echo "replay-e0: store and ledger unchanged, so no model call was requested"
else
    echo "replay-e0: the store or ledger copy changed during the replay" >&2
    exit 1
fi
py tools/replay_compare.py --replay "$dir/out" --banked "$repo/artifacts/e0" \
    --json "$dir/replay.json"
