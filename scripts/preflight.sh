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
if gh auth status >/dev/null 2>&1; then echo "OK: gh is signed in"; else echo "FAIL: gh is not signed in, so neither arm can search or clone other repos. Run: gh auth login"; bad=1; fi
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
