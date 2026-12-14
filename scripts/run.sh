#!/usr/bin/env bash
# Runs every task in eval/agent-tasks.json in arm A (Sourcegraph MCP) and arm B (no MCP).
# usage: BASE=base [ONLY=<task id>] [OUT=results] [TRIALS=3] [MAX_TURNS=40] ./run.sh
set -u
BASE=${BASE:?set BASE to the git clone}; OUT=${OUT:-results}; TRIALS=${TRIALS:-3}; MAX_TURNS=${MAX_TURNS:-40}; ONLY=${ONLY:-}
ROOT=$(pwd); mkdir -p "$ROOT/$OUT"
# Deep Search cannot write an empty JSON object, so arm B's config is created here.
[ -f eval/mcp-B.json ] || echo '{"mcpServers":{}}' > eval/mcp-B.json
jq -c --arg only "$ONLY" '.[] | select($only=="" or .id==$only)' eval/agent-tasks.json | while read -r t; do
  id=$(jq -r .id <<<"$t"); sha=$(jq -r .sha <<<"$t"); prompt=$(jq -r .prompt <<<"$t")
  for arm in A B; do
    for n in $(seq "$TRIALS"); do
      run="$ROOT/$OUT/$arm-$id-$n"
      d=$(mktemp -d)
      git -C "$BASE" worktree add -q --detach "$d" "$sha" || { echo "worktree failed: $run"; continue; }
      start=$(date +%s)
      ( cd "$d" && claude -p "$prompt" \
          --strict-mcp-config --mcp-config "$ROOT/eval/mcp-$arm.json" \
          --permission-mode acceptEdits --max-turns "$MAX_TURNS" \
          --output-format stream-json --verbose \
          < /dev/null > "$run.jsonl" 2> "$run.stderr" )
      rc=$?
      end=$(date +%s)
      echo "$rc $((end-start))" > "$run.meta"
      if [ -f "$d/answer.txt" ]; then cp "$d/answer.txt" "$run.answer.txt"; else echo "NO answer.txt: $run"; fi
      git -C "$BASE" worktree remove --force "$d"
      echo "$arm $id $n rc=$rc $((end-start))s"
    done
  done
done
