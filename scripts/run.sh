#!/usr/bin/env bash
# Runs every task in eval/agent-tasks.json in arm A (Sourcegraph MCP) and arm B (no MCP).
# usage: BASE=base [ONLY=<task id>] [OUT=results] [TRIALS=3] [MAX_TURNS=40] ./run.sh
# Needs EVAL_GH_TOKEN, a read-only GitHub token (see preflight.sh), because both arms may call the GitHub API.
set -u
EVAL_GH_TOKEN=${EVAL_GH_TOKEN:?set EVAL_GH_TOKEN to a read-only GitHub token; preflight.sh says how}
BASE=${BASE:?set BASE to the git clone}; OUT=${OUT:-results}; TRIALS=${TRIALS:-3}; MAX_TURNS=${MAX_TURNS:-40}; ONLY=${ONLY:-}
ROOT=$(pwd); mkdir -p "$ROOT/$OUT"
# Deep Search cannot write an empty JSON object, so arm B's config is created here.
[ -f eval/mcp-B.json ] || echo '{"mcpServers":{}}' > eval/mcp-B.json
# Claude Code otherwise defers MCP tools: the agent sees only their names, not their descriptions, until it calls
# ToolSearch, so it rarely picks them. alwaysLoad puts the Sourcegraph tools in the prompt like the built-in tools.
jq '.mcpServers |= map_values(. + {alwaysLoad: true})' eval/mcp-A.json > "$ROOT/$OUT/mcp-A.json" || exit 1
# Both arms may search GitHub and clone other repositories, as a developer without Sourcegraph would, so arm A is
# arm B plus Sourcegraph. Agents search with gh search or gh api (the API behind it, also used to read single files);
# allowing only one of them made arm B's result depend on which command the model typed. gh api can also write, so
# the agents get EVAL_GH_TOKEN, which can only read the repositories under test, instead of your own gh login.
search=("Bash(gh search *)" "Bash(gh api *)" "Bash(gh repo clone *)" "Bash(git clone *)")
gh=(GH_TOKEN="$EVAL_GH_TOKEN")
jq -c --arg only "$ONLY" '.[] | select($only=="" or .id==$only)' eval/agent-tasks.json | while read -r t; do
  id=$(jq -r .id <<<"$t"); sha=$(jq -r .sha <<<"$t"); prompt=$(jq -r .prompt <<<"$t")
  for arm in A B; do
    for n in $(seq "$TRIALS"); do
      run="$ROOT/$OUT/$arm-$id-$n"
      d=$(mktemp -d)
      git -C "$BASE" worktree add -q --detach "$d" "$sha" || { echo "worktree failed: $run"; continue; }
      if [ "$arm" = A ]; then
        # acceptEdits approves only file edits, and nobody can approve a tool in -p mode, so allow the Sourcegraph
        # tools explicitly. Deep Search runs on the Sourcegraph side, so its tokens and cost would not show up in
        # arm A's numbers; the deny rules win over the allow rule.
        envcmd=(env -u GITHUB_TOKEN "${gh[@]}"); cfg="$ROOT/$OUT/mcp-A.json"
        extra=(--allowedTools mcp__sourcegraph "${search[@]}"
          --disallowedTools mcp__sourcegraph__deepsearch mcp__sourcegraph__deepsearch_read mcp__sourcegraph__deepsearch_list)
      else
        # Keep arm B off Sourcegraph entirely, including the src CLI that repo skills may suggest.
        envcmd=(env -u SRC_ACCESS_TOKEN -u SRC_ENDPOINT -u GITHUB_TOKEN "${gh[@]}"); cfg="$ROOT/eval/mcp-B.json"; extra=(--allowedTools "${search[@]}")
      fi
      start=$(date +%s)
      ( cd "$d" && "${envcmd[@]}" claude -p "$prompt" \
          --strict-mcp-config --mcp-config "$cfg" ${extra[@]+"${extra[@]}"} \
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
