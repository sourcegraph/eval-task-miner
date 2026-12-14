---
name: eval-task-miner
description: Mine N code-retrieval eval tasks from the user's Sourcegraph-indexed repos, for A/B testing a coding agent with vs. without Sourcegraph MCP. Use when asked to mine/generate N tasks, build an eval set, or A/B test Sourcegraph MCP. Produces five files (agent-tasks.json, grader-truth.csv, grader-details.json, eval-tasks.csv, mcp-A.json) and a short numbered "Do this next" guide that uses the runner scripts in github.com/sourcegraph/eval-task-miner.
---

# eval-task-miner

Goal: N tasks (default 3-5) whose answer is a SET OF FILE PATHS spread across a codebase. Difficulty varies on purpose. Label it, do not filter on it. The A/B run decides which tiers Sourcegraph helps.

This run only MINES tasks. It cannot run Claude, so it cannot measure tokens, time or accuracy. The runner scripts live in github.com/sourcegraph/eval-task-miner. Never print or rewrite them; link to them.

## How to work (read first)
- All measurement is done by the evaluator templates at the end of this skill. Copy a template exactly and change only its `CONFIG` block (or `MCP_URL`). Never edit below the "Do not edit below this line" marker, and never write your own build, measure or emit script.
- Keep your reasoning between calls short. Each turn has a small output budget, and long planning before a tool call makes Deep Search fail with "The response could not be generated". Decide the next call, fill in CONFIG, make the call.
- Never print raw search output. Keep every tool result short.

## Inputs
Repos or search context, N, optional exclude paths, taken from the request. If no repos are given, list repos in scope and pick up to 3 code-heavy ones. Do not ask follow-up questions.

## Steps
1. PIN each repo to a full 40-char SHA (latest commit on the default branch, from `commit_search` with count 1).
2. CHECKPOINT: run the CHECKPOINT template once, with `MCP_URL` set to this instance's base URL plus `/.api/mcp`. It writes `mcp-A` and empty versions of the other output files, so a failed run still leaves files behind.
3. DISCOVER: run the DISCOVER template once per repo. It lists config and env keys read in code, which become key-trace candidates (family A).
4. BUILD: run the BUILD template with up to 3 candidates per call, top of the discovery list first. Each candidate needs a unique `id` (`<family>-<repo-short>-<NNN>`, lowercase `[a-z0-9-]`), the `seed` (the key or identifier, at least 8 characters, letters, digits and `_` only) and a `subject` that names it for the task prompt, such as "the environment variable `SRC_LOG_LEVEL`". The template returns one line per candidate with VALID or invalid, its tier, metrics and the path of its `_tmp_task-<id>` file. Keep every returned path.
5. Repeat BUILD until N candidates are VALID, or 15 candidates are built, or 12 evaluator calls are used. A candidate reported as "not built" or "ran out of time" goes into the next call.
6. FALLBACK, only if fewer than N are valid after the discovery list is used up: pick seeds from family B or C below with one short search script of your own, then build them with the same BUILD template. Seeds must still be distinctive identifiers of at least 8 characters, never common words.
   - B. wrapper-chain: an exported function or variable in a shared package that others reach through aliases or thin wrappers. Subject example: "the function `ResolveRepoRevision`".
   - C. cross-artifact: a GraphQL field, proto RPC or message, or metric name that appears in more than one language or layer, in exactly one schema or proto file. Subject example: "the GraphQL field `viewerCanAdminister`".
7. EMIT: run the EMIT template with N, the number of candidates screened (keys considered from discovery plus fallback seeds), and every `_tmp_task` path from the BUILD calls, valid or not. It picks the best N valid tasks (lowest grep F1 first, one per seed), writes the task prompts, runs the leak check and writes the four final files.

## Stopping rules
- Do not stop below N while discovered candidates remain unbuilt and budget remains.
- Never report 0 tasks if any built candidate was VALID.
- Report fewer than N only after at least 15 candidates were built, and say how many were invalid and why.

## What the BUILD template measures
Round 0 is every file containing the seed. Round 1 adds files that reference the function or variable defined around each seed use. Round 2 does the same for round 1 files. A file's hop is the round it first appears in. Tests, mocks, fixtures, examples, stories, generated and vendored code, docs, dev tooling and config or data files are excluded. Identifiers matching more than 60 files are skipped as too broad. A candidate is VALID with 4-80 files, 2 or more top-two-level directories, at least 40% of files at hop 1 or 2, and an evidence line for every file. Its tier comes from the best F1 any single search achieves against the answer: hard (<= 0.5), medium (0.5-0.85), control (> 0.85).

## Output files
Exactly five, written by the templates: `agent-tasks.json` (the only file the agent under test sees), `grader-truth.csv`, `grader-details.json`, `eval-tasks.csv`, `mcp-A.json`. The runner scripts create `mcp-B.json` themselves.

## Final answer
The reader may never have seen this conversation. Keep it short and plain.

### Part 1. Result summary
- Paste the table EMIT returned, starting with "Delivered N of requested."
- Candidates screened, built, valid, and the main reasons for invalid ones. Say which tiers are missing (for example "no hard task").
- Caveats: truth sets are search-derived, not compiler-verified; tiers measure single-grep difficulty, not agent difficulty.
- Links to the five files. Never print truth paths or file contents.

### Part 2. Do this next (print this numbered list, filled in with real task ids and clone URLs)
1. **Download the five files** from the links above into a folder named `eval/`. Do not put `eval/` inside a repo checkout.
2. **Get the runner scripts**, in the folder that contains `eval/`:
   `git clone --depth 1 https://github.com/sourcegraph/eval-task-miner harness && cp harness/scripts/* . && chmod +x run.sh preflight.sh`
3. **Clone the repo under test once:** `git clone <clone_url> base`. You need `git`, `jq`, `python3` and the `claude` CLI.
4. **Set credentials:** `unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN` and `export SRC_ACCESS_TOKEN=<your Sourcegraph access token>`.
5. **Preflight:** `./preflight.sh`. The last line must be `PREFLIGHT PASSED`.
6. **Smoke test:** `BASE=base ONLY=<first task id> TRIALS=1 OUT=results-smoke ./run.sh`, then `python3 aggregate.py results-smoke`. Expect 2 runs, `fail` = 0, and `mcp` > 0 for arm A.
7. **Full run:** `BASE=base TRIALS=3 MAX_TURNS=40 nohup ./run.sh > run.log 2>&1 &`. Wait until `pgrep -f run.sh` prints nothing.
8. **Report:** `python3 aggregate.py results`. See the harness README for how to read it and for a prompt that lets Claude drive steps 5-8.

## Templates

### CHECKPOINT

```lua
local file = require("file")
local MCP_URL = "https://INSTANCE/.api/mcp" -- this Sourcegraph instance's base URL + /.api/mcp
-- ===== Do not edit below this line. =====
local out = {}
local function keep(f) out[#out + 1] = f.path end
keep(file.json("mcp-A", {mcpServers = {sourcegraph = {type = "http", url = MCP_URL,
  headers = {Authorization = "token ${SRC_ACCESS_TOKEN}"}}}}))
keep(file.json("agent-tasks", {}))
keep(file.csv("grader-truth", {"task_id", "path"}, function() end))
keep(file.csv("eval-tasks", {"id", "family", "tier", "repo", "sha", "truth_files", "directories", "best_grep_f1",
  "indirect_share", "deep_share"}, function() end))
keep(file.json("grader-details", {tasks = {}, rejected = {}, note = "checkpoint: mining has not finished"}))
return "checkpoint written: " .. table.concat(out, ", ")
```

### DISCOVER

```lua
local search = require("search")
local CONFIG = {repo = "github.com/OWNER/REPO", sha = "FULL_40_CHAR_SHA"}
-- ===== Do not edit below this line. =====
local READS = [[(Getenv|getenv|LookupEnv|environ\.get|environ\[|process\.env\.|env\.(Get|MustGet)\w*\()\W{0,3}[A-Z][A-Z0-9_]{7,}]]
local q = READS .. " repo:^" .. (CONFIG.repo:gsub("%.", "\\.")) .. "$ rev:" .. CONFIG.sha .. " count:all case:yes"
local files, keys = {}, {}
local st = search.regex(q, function(m)
  if ("/" .. m.path):find("/tests?/") or m.path:find("_test%.") or m.path:find("%.test%.") then return end
  for _, c in ipairs(m.chunks or {}) do
    for k in c.content:gmatch("[^%w_]([%u][%u%d_]+)") do
      if #k >= 8 then
        if not files[k] then files[k] = {}; keys[#keys + 1] = k end
        files[k][m.path] = true
      end
    end
  end
end)
local n = {}
for _, k in ipairs(keys) do local c = 0 for _ in pairs(files[k]) do c = c + 1 end n[k] = c end
table.sort(keys, function(a, b) if n[a] ~= n[b] then return n[a] > n[b] end return a < b end)
local out = {}
for i = 1, math.min(#keys, 30) do out[i] = keys[i] .. " (" .. n[keys[i]] .. " reading files)" end
return #keys .. " keys found" .. ((st.limitHit or st.incomplete) and " (search hit a limit; list is partial)" or "") ..
  ". Build candidates from this list, top first:\n" .. table.concat(out, "\n")
```

### BUILD

```lua
local search, source, file = require("search"), require("source"), require("file")
local CONFIG = {
  repo = "github.com/OWNER/REPO",
  sha = "FULL_40_CHAR_SHA",
  exclude = {}, -- extra Lua path patterns to leave out, such as "/internal/legacy/"
  candidates = { -- at most 3 per call
    {id = "key-trace-repo-001", family = "key-trace", seed = "SOME_ENV_KEY", subject = "the environment variable `SOME_ENV_KEY`"},
  },
}
-- ===== Do not edit below this line. =====
local T0, NSEARCH = os.time(), 0
local EXCLUDE = {"_test%.go$", "%.test%.[jt]sx?$", "%.spec%.[jt]sx?$", "_test%.py$", "/test_[^/]*%.py$", "Tests?%.java$",
  "%.stories%.", "/tests?/", "/testdata/", "/testutil/", "/__tests__/", "/__mocks__/", "/mocks?/", "/mock_", "_mock%.",
  "/fixtures?/", "/examples?/", "/vendor/", "/node_modules/", "/third_party/", "/generated/", "%.pb%.go$", "_gen%.go$",
  "%.gen%.", "%.generated%.", "/docs?/", "/dev/", "%.md$", "%.ya?ml$", "%.json$", "%.toml$", "%.lock$", "%.txt$"}
local STOP = {}
for w in ([[String Return return switch typeof function default export import public private static module exports
  render constructor handler Handler config Config options Options context Context logger Logger client Client server
  Server values Values result params settings Settings ServeHTTP Handle Validate Execute Process Create Delete Update
  Marshal Unmarshal MarshalJSON UnmarshalJSON Register Default Reset]]):gmatch("%S+") do STOP[w] = true end
local DEF = {
  go = {"^func%s*%b()%s*([%a_][%w_]*)", "^func%s+([%a_][%w_]*)", "^var%s+([%a_][%w_]*)", "^const%s+([%a_][%w_]*)"},
  py = {"^%s*def%s+([%a_][%w_]*)", "^class%s+([%a_][%w_]*)", "^([%a_][%w_]*)%s*[:=]"},
  js = {"function%s*%*?%s*([%a_$][%w_$]*)%s*[<(]", "^%s*export%s+const%s+([%a_$][%w_$]*)", "^const%s+([%a_$][%w_$]*)",
    "^%s+async%s+([%a_$][%w_$]*)%s*%(", "^%s+([%a_$][%w_$]*)%s*%(.-%)%s*[:{]"},
  java = {"^%s+[%w_<>%[%], ]-[%w_>%]]%s+([%a_][%w_]*)%s*%(.-%)%s*[%w%s,]*{%s*$"},
}
local LANG = {go = "go", py = "py", ts = "js", tsx = "js", js = "js", jsx = "js", mjs = "js", svelte = "js",
  java = "java", kt = "java", scala = "java", cs = "java"}
local REPO_RE = "^" .. (CONFIG.repo:gsub("%.", "\\.")) .. "$"
local function excluded(p)
  local s = "/" .. p
  for _, list in ipairs({EXCLUDE, CONFIG.exclude}) do
    for _, pat in ipairs(list) do if s:find(pat) then return true end end
  end
  return false
end
local function size(t) local n = 0 for _ in pairs(t) do n = n + 1 end return n end
local function files_for(word, cs)
  NSEARCH = NSEARCH + 1
  local hits, raw = {}, 0
  local st = search.regex("\\b" .. word .. "\\b repo:" .. REPO_RE .. " rev:" .. CONFIG.sha .. " count:all" ..
    (cs and " case:yes" or ""), function(m)
    raw = raw + 1
    if not excluded(m.path) then hits[m.path] = m end
  end)
  return hits, raw, (st.limitHit or st.incomplete)
end
-- First line mentioning word (evidence), or the last one (where it is used, past any imports).
local function hitline(m, word, last)
  local fn, fl
  for _, c in ipairs(m.chunks or {}) do
    local n = c.startLine
    for l in (c.content .. "\n"):gmatch("([^\n]*)\n") do
      if l:find(word, 1, true) then
        if not last then return n, l end
        fn, fl = n, l
      end
      n = n + 1
    end
  end
  return fn, fl
end
local function enclosing(m, word)
  local lg = LANG[m.path:match("%.(%w+)$") or ""]
  local ln = hitline(m, word, true)
  if not lg or not ln then return nil end
  local ok, f = pcall(source.read_file, {repo = m.repo, path = m.path, revision = CONFIG.sha,
    startLine = math.max(1, ln - 80), endLine = ln})
  if not ok or not f or not f.content then return nil end
  local lines = {}
  for l in (f.content .. "\n"):gmatch("([^\n]*)\n") do lines[#lines + 1] = l end
  for i = #lines, 1, -1 do
    for _, pat in ipairs(DEF[lg]) do
      local name = lines[i]:match(pat)
      if name and #name >= 6 and not STOP[name] and not name:find("^[Tt]est") and not name:find("^Benchmark") then
        return name
      end
    end
  end
end
-- Names defined around the lines that brought the frontier files in, most common first.
local function learn(frontier, seen)
  local count, names, paths = {}, {}, {}
  for p in pairs(frontier) do paths[#paths + 1] = p end
  table.sort(paths)
  for i = 1, math.min(#paths, 40) do
    local e = frontier[paths[i]]
    local name = enclosing(e.m, e.via)
    if name and not seen[name] then
      if not count[name] then count[name] = 0; names[#names + 1] = name end
      count[name] = count[name] + 1
    end
  end
  table.sort(names, function(a, b) if count[a] ~= count[b] then return count[a] > count[b] end return a < b end)
  local out = {}
  for i = 1, math.min(#names, 6) do out[i] = names[i] end
  return out
end
local function build(c)
  local rec = {id = c.id, family = c.family, seed = c.seed, subject = c.subject, repo = CONFIG.repo, sha = CONFIG.sha,
    valid = false, reasons = {}, learned = {}, skipped = {}}
  local truth, qsets = {}, {}
  local function add(hits, hop, via)
    local s, new = {}, {}
    for p, m in pairs(hits) do
      s[p] = true
      if not truth[p] then
        local ln, l = hitline(m, via)
        truth[p] = {path = p, hop = hop, line = ln or 0, snippet = (l or ""):gsub("^%s+", ""):sub(1, 200), via = via, m = m}
        new[p] = truth[p]
      end
    end
    return s, new
  end
  local h0, _, bad = files_for(c.seed, true)
  if bad then rec.reasons[1] = "seed search hit a limit"; return rec end
  if size(h0) == 0 or size(h0) > 80 then rec.reasons[1] = "seed matches " .. size(h0) .. " files (need 1-80)"; return rec end
  local frontier
  qsets["seed"], frontier = add(h0, 0, c.seed)
  local seen = {[c.seed] = true}
  for hop = 1, 2 do
    local words, nextf = learn(frontier, seen), {}
    rec.learned[hop] = words
    for _, w in ipairs(words) do
      seen[w] = true
      if os.time() - T0 > 100 then rec.incomplete = true; return rec end
      local h, raw, wbad = files_for(w, true)
      if wbad or raw > 150 or size(h) > 60 then
        rec.skipped[#rec.skipped + 1] = w .. " (" .. raw .. " files)"
      else
        local s, new = add(h, hop, w)
        qsets[w] = s
        for p, e in pairs(new) do nextf[p] = e end
      end
    end
    frontier = nextf
  end
  local hci, _, cibad = files_for(c.seed, false)
  if not cibad then
    local s = {}
    for p in pairs(hci) do s[p] = true end
    qsets["seed, any case"] = s
  end
  local nt, dirs, ind, deep = size(truth), {}, 0, 0
  for p, e in pairs(truth) do
    dirs[p:match("^([^/]+/[^/]+)/") or p:match("^([^/]+)/") or "."] = true
    if e.hop >= 1 then ind = ind + 1 end
    if e.hop >= 2 then deep = deep + 1 end
    if e.line <= 0 or e.snippet == "" then rec.reasons[#rec.reasons + 1] = "no evidence line for " .. p end
  end
  local best, bestq = 0, ""
  for q, s in pairs(qsets) do
    local tp, ns = 0, size(s)
    for p in pairs(s) do if truth[p] then tp = tp + 1 end end
    if tp > 0 then
      local pr, rc = tp / ns, tp / nt
      local f = 2 * pr * rc / (pr + rc)
      if f > best then best, bestq = f, q end
    end
  end
  rec.metrics = {truth_files = nt, directories = size(dirs), indirect_share = ind / nt, deep_share = deep / nt,
    best_grep_f1 = best, best_query = bestq}
  if nt < 4 or nt > 80 then rec.reasons[#rec.reasons + 1] = nt .. " truth files (need 4-80)" end
  if size(dirs) < 2 then rec.reasons[#rec.reasons + 1] = "only 1 directory" end
  if ind / nt < 0.4 then rec.reasons[#rec.reasons + 1] = string.format("indirect_share %.2f (need 0.4)", ind / nt) end
  rec.valid = #rec.reasons == 0
  rec.tier = best <= 0.5 and "hard" or (best <= 0.85 and "medium" or "control")
  local paths = {}
  for p in pairs(truth) do paths[#paths + 1] = p end
  table.sort(paths)
  rec.truth = {}
  for i, p in ipairs(paths) do
    local e = truth[p]
    rec.truth[i] = {path = p, hop = e.hop, line = e.line, snippet = e.snippet, via = e.via}
  end
  return rec
end
local out = {}
for i, c in ipairs(CONFIG.candidates) do
  if i > 3 then
    out[#out + 1] = c.id .. ": not built, max 3 per call. Put it in the next call."
  elseif os.time() - T0 > 70 then
    out[#out + 1] = c.id .. ": not built, out of time. Put it in the next call."
  else
    local ok, rec = pcall(build, c)
    if not ok then
      out[#out + 1] = c.id .. ": script error: " .. tostring(rec):sub(1, 200)
    elseif rec.incomplete then
      out[#out + 1] = c.id .. ": ran out of time. Put it alone in the next call."
    else
      local f = file.json("_tmp_task-" .. c.id, rec)
      local m = rec.metrics or {}
      out[#out + 1] = string.format("%s: %s tier=%s files=%s dirs=%s grep_f1=%.2f indirect=%.2f deep=%.2f %s path=%s",
        c.id, rec.valid and "VALID" or "invalid", rec.tier or "-", m.truth_files or 0, m.directories or 0,
        m.best_grep_f1 or 0, m.indirect_share or 0, m.deep_share or 0, table.concat(rec.reasons, "; "), f.path)
    end
  end
end
return table.concat(out, "\n") .. "\nsearches used: " .. NSEARCH .. " of 100"
```

### EMIT

```lua
local file = require("file")
local CONFIG = {
  n = 3,          -- tasks requested
  screened = 0,   -- candidates screened in step 3
  tasks = {       -- every path the build calls returned, valid or not
    "files/_tmp_task-key-trace-repo-001.json",
  },
}
-- ===== Do not edit below this line. =====
local valid, rejected, chosen, seeds = {}, {}, {}, {}
for _, p in ipairs(CONFIG.tasks) do
  local r = file.read_json(p)
  if r.valid then valid[#valid + 1] = r
  else rejected[#rejected + 1] = {id = r.id, seed = r.seed, reasons = r.reasons, metrics = r.metrics} end
end
table.sort(valid, function(a, b)
  local x, y = a.metrics, b.metrics
  if x.best_grep_f1 ~= y.best_grep_f1 then return x.best_grep_f1 < y.best_grep_f1 end
  if x.deep_share ~= y.deep_share then return x.deep_share > y.deep_share end
  if x.directories ~= y.directories then return x.directories > y.directories end
  return a.id < b.id
end)
for _, r in ipairs(valid) do
  if #chosen < CONFIG.n and not seeds[r.seed] then seeds[r.seed] = true; chosen[#chosen + 1] = r end
end
local function prompt(r)
  return "Repository: " .. r.repo .. ", checked out at commit " .. r.sha .. ".\n\n" ..
    "Find every source file that uses " .. r.subject .. ", directly or indirectly. A file counts if it " ..
    "(1) references " .. r.subject .. " itself, (2) references a function, method, variable or constant whose " ..
    "definition uses " .. r.subject .. ", or (3) references a function, method, variable or constant whose " ..
    "definition uses one of those from (2). Do not count tests, test helpers, mocks, fixtures, examples, " ..
    "stories, generated or vendored code, docs, dev tooling, or config and data files (YAML, JSON, TOML, " ..
    "Markdown, text, lockfiles).\n\n" ..
    "Write your final answer to `answer.txt` in the repository root, one repo-relative path per line, " ..
    "no other text. Include every file that qualifies."
end
local agent, details = {}, {}
for i, r in ipairs(chosen) do
  assert(r.id:match("^[a-z0-9-]+$"), "bad task id " .. r.id)
  assert(#r.sha == 40 and r.sha:match("^%x+$"), "sha is not 40 hex: " .. r.sha)
  assert(#r.truth > 0, "empty truth for " .. r.id)
  local p = prompt(r)
  for _, t in ipairs(r.truth) do assert(not p:find(t.path, 1, true), "prompt leaks " .. t.path) end
  agent[i] = {id = r.id, repo = r.repo, clone_url = "https://" .. r.repo, sha = r.sha, prompt = p, answer_file = "answer.txt"}
  details[r.id] = {family = r.family, tier = r.tier, seed = r.seed, evidence = r.truth, learned = r.learned,
    skipped = r.skipped, metrics = r.metrics}
end
local fa = file.json("agent-tasks", agent)
local fg = file.csv("grader-truth", {"task_id", "path"}, function(write)
  for _, r in ipairs(chosen) do for _, t in ipairs(r.truth) do write({task_id = r.id, path = t.path}) end end
end)
local fe = file.csv("eval-tasks", {"id", "family", "tier", "repo", "sha", "truth_files", "directories", "best_grep_f1",
  "indirect_share", "deep_share"}, function(write)
  for _, r in ipairs(chosen) do
    local m = r.metrics
    write({id = r.id, family = r.family, tier = r.tier, repo = r.repo, sha = r.sha, truth_files = m.truth_files,
      directories = m.directories, best_grep_f1 = string.format("%.2f", m.best_grep_f1),
      indirect_share = string.format("%.2f", m.indirect_share), deep_share = string.format("%.2f", m.deep_share)})
  end
end)
local fd = file.json("grader-details", {tasks = details, rejected = rejected, screened_count = CONFIG.screened,
  built_count = #CONFIG.tasks, valid_count = #valid, generated = os.date("!%Y-%m-%dT%H:%M:%SZ"),
  caveats = {"Truth sets are search-derived, not compiler-verified.",
    "Tiers measure single-grep difficulty, not agent difficulty."}})
local lines = {string.format("Delivered %d of %d requested. Built %d, valid %d, screened %d.", #chosen, CONFIG.n,
  #CONFIG.tasks, #valid, CONFIG.screened), "", "| id | family | tier | truth_files | directories | best_grep_f1 |",
  "|---|---|---|---|---|---|"}
for _, r in ipairs(chosen) do
  local m = r.metrics
  lines[#lines + 1] = string.format("| %s | %s | %s | %d | %d | %.2f |", r.id, r.family, r.tier, m.truth_files,
    m.directories, m.best_grep_f1)
end
lines[#lines + 1] = ""
for _, f in ipairs({fa, fg, fe, fd}) do lines[#lines + 1] = f.path .. " " .. f.url end
return table.concat(lines, "\n")
```
