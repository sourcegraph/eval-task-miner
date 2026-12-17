#!/usr/bin/env bash
# Checks files, credentials and that only arm A sees Sourcegraph tools.
# usage: ./preflight.sh   (run from the folder that contains eval/)
bad=0
# Deep Search cannot write an empty JSON object, so arm B's config is created here.
[ -f eval/mcp-B.json ] || echo '{"mcpServers":{}}' > eval/mcp-B.json
for f in agent-tasks.json grader-truth.csv eval-tasks.csv mcp-A.json mcp-B.json; do
  [ -f "eval/$f" ] || { echo "FAIL: eval/$f missing"; bad=1; }
done
[ -n "${SRC_ACCESS_TOKEN:-}" ] || { echo "FAIL: SRC_ACCESS_TOKEN is not set"; bad=1; }
# Both arms may run gh api, which can also write, so they get a token that can only read public repositories.
# Create one at https://github.com/settings/personal-access-tokens/new: Repository access "Public repositories",
# no permissions. Then: export EVAL_GH_TOKEN=github_pat_...
if [ -z "${EVAL_GH_TOKEN:-}" ]; then
  echo "FAIL: EVAL_GH_TOKEN is not set. Create a fine-grained token with Repository access \"Public repositories\" and no permissions at https://github.com/settings/personal-access-tokens/new, then export EVAL_GH_TOKEN=<token>"; bad=1
elif ! GH_TOKEN="$EVAL_GH_TOKEN" gh search code "package main" --limit 1 >/dev/null 2>&1; then
  echo "FAIL: EVAL_GH_TOKEN cannot search GitHub code"; bad=1
else
  case "$EVAL_GH_TOKEN" in
    github_pat_*) echo "OK: EVAL_GH_TOKEN can search GitHub (fine-grained token: give it no permissions so it can only read)" ;;
    ghp_*) scopes=$(GH_TOKEN="$EVAL_GH_TOKEN" gh api -i user 2>/dev/null | tr -d '\r' | awk -F': ' 'tolower($1)=="x-oauth-scopes"{print $2}')
       if [ -n "$scopes" ]; then echo "FAIL: EVAL_GH_TOKEN has scopes ($scopes), so agents could write to GitHub. Use a fine-grained token with no permissions"; bad=1
       else echo "OK: EVAL_GH_TOKEN can search GitHub and has no scopes"; fi ;;
    # gh login (gho_) and GitHub App (ghu_) tokens can write, and their permissions cannot be checked here.
    *) echo "FAIL: EVAL_GH_TOKEN is not a fine-grained personal access token (github_pat_...), so agents could write to GitHub"; bad=1 ;;
  esac
fi
gh auth status >/dev/null 2>&1 || echo "WARN: gh is not signed in, so aggregate.py cannot check extra files on GitHub. Run: gh auth login"
[ -z "${ANTHROPIC_API_KEY:-}" ] || echo "WARN: ANTHROPIC_API_KEY is set. On a 401, run: unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN"
hi=$(claude -p "say hi" --output-format json < /dev/null)
if echo "$hi" | jq -e '.is_error == false' >/dev/null; then
  echo "OK: claude -p works"
else
  echo "FAIL: claude -p error: $(echo "$hi" | jq -c '{is_error, api_error_status, result}')"; bad=1
fi
q="List the exact names of your tools that start with mcp__, one per line. If there are none, reply NONE."
a=$(claude -p "$q" --strict-mcp-config --mcp-config eval/mcp-A.json < /dev/null)
if echo "$a" | grep -q "mcp__sourcegraph"; then echo "OK: arm A sees Sourcegraph tools"; else echo "FAIL: arm A has no Sourcegraph tools"; bad=1; fi
b=$(claude -p "$q" --strict-mcp-config --mcp-config eval/mcp-B.json < /dev/null)
if echo "$b" | grep -q "mcp__sourcegraph"; then echo "FAIL: arm B sees Sourcegraph tools"; bad=1; else echo "OK: arm B has no MCP tools"; fi
if [ "$bad" = 0 ]; then echo "PREFLIGHT PASSED"; else echo "PREFLIGHT FAILED"; exit 1; fi
