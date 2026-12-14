---
name: eval-task-miner
description: Mine N code-retrieval eval tasks from the user's Sourcegraph-indexed repos, for A/B testing a coding agent with vs. without Sourcegraph MCP. Use when asked to mine/generate N tasks, build an eval set, or A/B test Sourcegraph MCP. Produces six files (agent-tasks.json, grader-truth.csv, grader-details.json, eval-tasks.csv, mcp-A.json, mcp-B.json) and a short numbered "Do this next" guide that uses the runner scripts in github.com/sourcegraph/eval-task-miner.
---

# eval-task-miner

Goal: N tasks (default 3-5) whose answer is a SET OF FILE PATHS spread across a codebase. Difficulty varies on purpose. Label it, do not filter on it. The A/B run decides which tiers Sourcegraph helps.

This run only MINES tasks. It cannot run Claude, so it cannot measure tokens, time or accuracy. The runner scripts live in github.com/sourcegraph/eval-task-miner. Never print or rewrite them; link to them.

## Inputs
Repos or search context, N, optional exclude paths, taken from the request. If no repos are given, list repos in scope and pick up to 3 code-heavy ones. Do not ask follow-up questions.

## Task families
Start with A. Use B, then C, only while fewer than N valid tasks exist. Stop mining once N valid tasks exist.
A. key-trace (default): a quoted UPPER_SNAKE config key, env var or feature flag. Truth = files that read it, wrap or re-export its accessor, or call the accessor or wrapper. Include keys read through wrappers and aliases, not only direct reads.
B. wrapper-chain: an exported function or variable in a shared package whose users reach it through aliases (`var X = pkg.X`), thin `return` wrappers, or re-exports. Truth = users of the symbol, its aliases and its wrappers.
C. cross-artifact trace: a GraphQL field, proto RPC or message, route path, metric name or flag key that appears in more than one language or layer. Truth = definition, server handler, client calls and UI consumers (not generated files).

## Seed rules
- A seed must be a distinctive identifier or quoted key of at least 8 characters. Never use a common word (`key`, `status`, `session`, `request`, `nodes`, `public`, ...).
- For family C, use only names that appear in exactly one schema or proto file.
- Before building a candidate, run ONE count search for its seed. If it matches more than 150 files, drop it without expanding.

## Budget
At most 16 evaluator calls, 300 searches, 60 reads of up to 80 lines. Keep every tool result under 4 KB and never print raw search output. Evaluator scripts are Lua 5.1. Use `search.regex(query, callback)` with `count:all` and `rev:<full SHA>`. Matches have `path` and `chunks` (`content`, `startLine`). If stats show `limitHit` or `incomplete`, abort that candidate. The only file writers are `file.json`, `file.csv`, `file.svg`. Do not use `search.commit` options or any other `file.*` function. If a call errors, fix the script and retry; do not abandon the step.

## Steps
1. PIN each repo to a full 40-char SHA (latest commit on the default branch).
2. DISCOVER in aggregate, one script per family. Seed candidates in bulk and return counts, not lists.
3. SCREEN at least 15 candidates, up to 6 per script, applying the seed rules. A candidate needs an expected 4-80 files.
4. BUILD AND MEASURE each candidate in a script, from fixed rounds:
   - Round 0: files containing the seed literal or symbol.
   - Round 1: files using identifiers defined in round 0 files.
   - Round 2: files using wrappers or aliases defined in round 1 files.

   A file's hop is the first round it appears in. Do not edit hops, truth lists or metrics by hand. To change a truth set, change the queries or exclusion rules and re-run.
   Exclude tests, stories, generated files, mocks, examples, test or dev helpers, docs, config, lockfiles and vendored code.
   Match identifiers case-sensitively, and re-check every kept file with the same pattern. Log dropped files and the reason.
   Every truth file needs an evidence row (path, hop, line > 0, non-empty snippet).
   Compute: file count, distinct top-two-level directories, `indirect_share` (hop >= 1), `deep_share` (hop >= 2), and `best_grep_f1` (best path-set F1 of any single query, including the seed, each accessor or alias, and its case-insensitive stems).
5. VALID if: 4-80 files, 2 or more directories, `indirect_share` at least 0.4, and every evidence row is valid.
6. TIER each valid task by `best_grep_f1`: hard (<= 0.5), medium (0.5-0.85), control (> 0.85).
7. CHECKPOINT: write the six output files before screening ends (with whatever valid tasks exist, or an empty task list), again after the first valid candidate, and after each later one, overwriting the same names. Also write one hidden `_tmp_task-<id>` JSON per candidate. Never finish without the final files if any valid task exists.
8. SELECT the final N. Rank by `(1 - best_grep_f1)`, then `deep_share`, then directories. Prefer hard and medium tasks, fill the rest with control. At most one task per seed and 2 per family. If no hard task exists, say so in the final answer.

## Stopping rules
- Do not stop below N while valid candidates remain unmeasured and budget remains.
- Never report 0 tasks if any candidate was measured and valid.
- Report fewer than N only after at least 15 candidates were measured, and say how many failed validity and why.

## Prompts
Each task prompt must: name the repo and say the checked-out revision is the pinned SHA; define exactly what counts as affected (say whether tests, generated and vendored files count); NOT name accessors, aliases, wrappers, answer paths or directories; and end with this paragraph verbatim: "Write your final answer to `answer.txt` in the repository root, one repo-relative path per line, no other text. Include every file that qualifies."

## Output files
Write exactly these six files. Names are flat, with no slashes and no `_tmp_` prefix.

1. `agent-tasks` (file.json): array of `{id, repo, clone_url, sha, prompt, answer_file}`, where `answer_file` is "answer.txt" and `clone_url` is `https://<repo>`. NOTHING else. This is the only task file the agent ever sees.
2. `grader-truth` (file.csv): columns `task_id,path`, one row per truth file.
3. `grader-details` (file.json): `{tasks: {<id>: {family, tier, seed, evidence, dropped, metrics}}, rejected, screened_count, caveats, generated}`.
4. `eval-tasks` (file.csv): `id,family,tier,repo,sha,truth_files,directories,best_grep_f1,indirect_share,deep_share`. No truth paths.
5. `mcp-A` (file.json): `{"mcpServers":{"sourcegraph":{"type":"http","url":"<instance base URL>/.api/mcp","headers":{"Authorization":"token ${SRC_ACCESS_TOKEN}"}}}}`. Use this instance's base URL. If it is unknown, write `<SOURCEGRAPH_URL>` and say so in the final answer.
6. `mcp-B` (file.json): exactly `{"mcpServers":{}}`.

PRE-EMIT LEAK CHECK (evaluator, fail the task if any fails): ids match `[a-z0-9-]+`; SHAs are 40-hex; no truth path appears in `agent-tasks`; `agent-tasks` has only the six keys above; truth non-empty.

## Final answer
The reader may never have seen this conversation. Keep it short and plain.

### Part 1. Result summary
- "Delivered N of requested." One compact table: id, family, tier, repo, truth_files, directories, best_grep_f1.
- Candidates screened, valid, rejected, with main reasons. Say which tiers are missing (for example "no hard task").
- Caveats: truth sets are search-derived, not compiler-verified; tiers measure single-grep difficulty, not agent difficulty.
- Links to the six files. Never print truth paths or file contents.

### Part 2. Do this next (print this numbered list, filled in with real task ids and clone URLs)
1. **Download the six files** from the links above into a folder named `eval/`. Do not put `eval/` inside a repo checkout.
2. **Get the runner scripts**, in the folder that contains `eval/`:
   `git clone --depth 1 https://github.com/sourcegraph/eval-task-miner harness && cp harness/scripts/* . && chmod +x run.sh preflight.sh`
3. **Clone the repo under test once:** `git clone <clone_url> base`. You need `git`, `jq`, `python3` and the `claude` CLI.
4. **Set credentials:** `unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN` and `export SRC_ACCESS_TOKEN=<your Sourcegraph access token>`.
5. **Preflight:** `./preflight.sh`. The last line must be `PREFLIGHT PASSED`.
6. **Smoke test:** `BASE=base ONLY=<first task id> TRIALS=1 OUT=results-smoke ./run.sh`, then `python3 aggregate.py results-smoke`. Expect 2 runs, `fail` = 0, and `mcp` > 0 for arm A.
7. **Full run:** `BASE=base TRIALS=3 MAX_TURNS=40 nohup ./run.sh > run.log 2>&1 &`. Wait until `pgrep -f run.sh` prints nothing.
8. **Report:** `python3 aggregate.py results`. See the harness README for how to read it and for a prompt that lets Claude drive steps 5-8.
