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
4. BUILD: run the BUILD template with up to 2 candidates per call, top of the discovery list first. Each candidate needs a unique `id` (`<family>-<repo-short>-<NNN>`, lowercase `[a-z0-9-]`), the `seed` (the key or identifier, at least 8 characters, letters, digits and `_` only) and a `subject` that names it for the task prompt, such as "the environment variable `SRC_LOG_LEVEL`". The template returns one line per candidate with VALID or invalid, its tier, metrics and the path of its `_tmp_task-<id>` file. Keep every returned path.
5. Repeat BUILD until N candidates are VALID, or 15 candidates are built, or 14 evaluator calls are used. Most candidates are rejected quickly (too broad, or too few files); that is expected, so keep going down the list. A candidate reported as "not built" or "ran out of time" goes into the next call.
6. FALLBACK, only if fewer than N are valid after the discovery list is used up: pick seeds from family B or C below with one short search script of your own, then build them with the same BUILD template. Seeds must still be distinctive identifiers of at least 8 characters, never common words.
   - B. wrapper-chain: an exported function or variable in a shared package that others reach through aliases or thin wrappers. Subject example: "the function `ResolveRepoRevision`".
   - C. cross-artifact: a GraphQL field, proto RPC or message, or metric name that appears in more than one language or layer, in exactly one schema or proto file. Subject example: "the GraphQL field `viewerCanAdminister`".
7. EMIT: run the EMIT template with N, the number of candidates screened (keys considered from discovery plus fallback seeds), and every `_tmp_task` path from the BUILD calls, valid or not. It picks the best N valid tasks (lowest grep F1 first, one per seed), writes the task prompts, runs the leak check and writes the four final files.

## Stopping rules
- Do not stop below N while discovered candidates remain unbuilt and budget remains.
- Never report 0 tasks if any built candidate was VALID.
- Report fewer than N only after at least 15 candidates were built, and say how many were invalid and why.

## What the BUILD template measures
Round 0 is every code file that uses the seed: for key-trace, the key as a whole quoted string (as in `Getenv("KEY")` or `const X = "KEY"`) or after `.env.`; comments, help text and docs never count. Round 1 adds files that reference the function, method, variable, constant or type defined around each seed use. Round 2 does the same for every round 1 match. References are searched the way the language resolves names: Go in the same package or, for exported names, in importing files as `pkg.Name` (or `.Name` for methods); TypeScript/JavaScript in files whose import resolves to the defining module; Python in files that mention the module. A file's hop is the round it first appears in. Tests, mocks, fixtures, examples, stories, generated and vendored code, docs, dev tooling and non-code files are excluded. The template never ships a partial answer: if the seed is used in more than 40 files, a name is used in more than 60, a round has more than 60 files to follow or finds more than 10 definitions to follow, or the answer passes 40 files, the candidate is rejected as too broad. A candidate is VALID with 4-40 files, 2 or more top-two-level directories, and at least 40% of files at hop 1 or 2. Its tier comes from the best F1 any single search (including a plain grep for each name) achieves against the answer: hard (<= 0.5), medium (0.5-0.85), control (> 0.85).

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
  candidates = { -- at most 2 per call
    {id = "key-trace-repo-001", family = "key-trace", seed = "SOME_ENV_KEY", subject = "the environment variable `SOME_ENV_KEY`"},
  },
}
-- ===== Do not edit below this line. =====
local T0, NSEARCH = os.time(), 0
local MAX_FILES, MAX_HITS, MAX_NAMES = 40, 60, 10
local EXCLUDE = {"_test%.go$", "%.test%.[jt]sx?$", "%.spec%.[jt]sx?$", "_test%.py$", "/test_[^/]*%.py$", "Tests?%.java$",
  "%.stories%.", "%.story%.", "/test[%w_]*/", "/[%w_]*test/", "/__tests__/", "/__mocks__/", "/mocks?/",
  "/mock_", "_mock%.", "/fixtures?/", "/examples?/", "/vendor/", "/node_modules/", "/third[-_]party/", "/generated/",
  "%.pb%.go$", "_gen%.go$", "%.gen%.", "%.generated%.", "/docs?/", "/dev/"}
local LANG = {go = "go", py = "py", ts = "js", tsx = "js", js = "js", jsx = "js", mjs = "js", svelte = "js",
  java = "java", kt = "java", scala = "java", cs = "java", graphql = "schema", proto = "schema"}
local FILE_RE = {go = "\\.go$", py = "\\.py$", js = "\\.(tsx?|jsx?|mjs|svelte)$", java = "\\.(java|kt|scala|cs)$"}
local DEF = {
  go = {"^func%s*%b()%s*([%a_][%w_]*)", "^func%s+([%a_][%w_]*)", "^var%s+([%a_][%w_]*)", "^const%s+([%a_][%w_]*)",
    "^type%s+([%a_][%w_]*)"},
  py = {"^%s*def%s+([%a_][%w_]*)", "^class%s+([%a_][%w_]*)", "^([%a_][%w_]*)%s*[:=]"},
  js = {"function%s*%*?%s*([%a_$][%w_$]*)%s*[<(]", "^%s*export%s+const%s+([%a_$][%w_$]*)", "^const%s+([%a_$][%w_$]*)",
    "^%s+async%s+([%a_$][%w_$]*)%s*%(", "^%s+([%a_$][%w_$]*)%s*%(.-%)%s*[:{]"},
  java = {"^%s+[%w_<>%[%], ]-[%w_>%]]%s+([%a_][%w_]*)%s*%(.-%)%s*[%w%s,]*{%s*$"},
}
local KEYWORDS = {}
for w in ("if for while switch catch return function constructor typeof init main"):gmatch("%S+") do KEYWORDS[w] = true end
local REPO_Q = " repo:^" .. (CONFIG.repo:gsub("%.", "\\.")) .. "$ rev:" .. CONFIG.sha .. " count:all case:yes"
local function lang_of(p) return LANG[p:match("%.(%w+)$") or ""] end
local function excluded(p)
  if not lang_of(p) then return true end
  local s = "/" .. p
  for _, list in ipairs({EXCLUDE, CONFIG.exclude}) do
    for _, pat in ipairs(list) do if s:find(pat) then return true end end
  end
  return false
end
local function size(t) local n = 0 for _ in pairs(t) do n = n + 1 end return n end
local function is_comment(l)
  local t = l:match("^%s*(.-)$")
  return t:find("^//") or t:find("^#") or t:find("^%*") or t:find("^/%*") or t:find("^<!%-%-") or t:find("^%-%-")
end
-- Lines of match m that contain word as a whole word outside comments (for key-trace seeds, as a whole quoted
-- literal or after .env.).
local function code_lines(m, word, literal)
  local out = {}
  for _, c in ipairs(m.chunks or {}) do
    local n = c.startLine
    for l in (c.content .. "\n"):gmatch("([^\n]*)\n") do
      if not is_comment(l) then
        local from, ok = 1, false
        while not ok do
          local s, e = l:find(word, from, true)
          if not s then break end
          local before, after = l:sub(s - 1, s - 1), l:sub(e + 1, e + 1)
          if literal then
            ok = (before:find("[\"'\96]") and after:find("[\"'\96=:]")) or l:sub(1, s - 1):find("%.env%.$")
          else
            ok = not before:find("[%w_]") and not after:find("[%w_]")
          end
          from = e + 1
        end
        if ok then out[#out + 1] = {n = n, text = l} end
      end
      n = n + 1
    end
  end
  return out
end
-- Files matching query, keeping only code files with at least one qualifying line.
local function files_for(query, word, literal)
  NSEARCH = NSEARCH + 1
  local hits, raw = {}, 0
  local st = search.regex(query .. REPO_Q, function(m)
    raw = raw + 1
    if not excluded(m.path) then
      local lines = code_lines(m, word, literal)
      if #lines > 0 then hits[m.path] = {m = m, lines = lines} end
    end
  end)
  return hits, raw, (st.limitHit or st.incomplete)
end
-- Definitions (functions, methods, variables, constants) enclosing the qualifying lines of one file.
local function enclosing(path, e)
  local lg = lang_of(path)
  if not DEF[lg] then return {} end
  local first, last = e.lines[1].n, e.lines[#e.lines].n
  local start = math.max(1, first - 250)
  local ok, f = pcall(source.read_file, {repo = e.m.repo, path = path, revision = CONFIG.sha, startLine = start, endLine = last})
  if not ok or not f or not f.content then return {} end
  local lines = {}
  for l in (f.content .. "\n"):gmatch("([^\n]*)\n") do lines[#lines + 1] = l end
  local names = {}
  local function good(n) return n and #n >= 3 and not KEYWORDS[n] and not n:find("^[Tt]est") end
  for _, hl in ipairs(e.lines) do
    local h = hl.n - start + 1
    for i = h, 1, -1 do
      local l, found, stop = lines[i] or "", nil, false
      -- Go: inside a var/const block the definition is the hit line's own name; a closing brace means top level.
      if lg == "go" and l:find("^[%w]+%s*%(%s*$") then
        local n = (lines[h] or ""):match("^%s*([%a_][%w_]*)")
        if good(n) then found = n end
        stop = true
      end
      if lg == "go" and i < h and l:find("^[})]") then break end
      for _, pat in ipairs((found or stop) and {} or DEF[lg]) do
        local n = l:match(pat)
        if good(n) then found = n; break end
      end
      if found then names[found] = stop and (lines[h] or "") or l; break end
      if stop then break end
    end
  end
  return names
end
local function esc(s) return (s:gsub("([%.%-%+%$%(%)%[%]%^%*%?])", "\\%1")) end
local PKG = {}
local function go_package(path, repo)
  local dir = path:match("^(.*)/[^/]+$") or ""
  if PKG[dir] == nil then
    local ok, f = pcall(source.read_file, {repo = repo, path = path, revision = CONFIG.sha, startLine = 1, endLine = 40})
    PKG[dir] = ok and f and f.content and f.content:match("\npackage%s+([%w_]+)") or
      (ok and f and f.content and f.content:match("^package%s+([%w_]+)")) or dir:match("([^/]+)$") or ""
  end
  return PKG[dir]
end
-- Searches for references to a name defined in path, scoped the way the language resolves names:
-- Go: same package, plus importers using pkg.Name (functions, variables, types) or .Name (methods).
-- JS/TS: importers of the module for exported names and methods, nothing for file-local names.
-- Python: files mentioning the module, nothing for _private names.
local function queries_for(name, path, defline, repo)
  local lg = lang_of(path)
  local w = "\\b" .. name .. "\\b"
  local dir, base = path:match("^(.*)/([^/]+)$")
  if lg == "go" then
    local qs = {w .. " " .. (dir and ("file:^" .. esc(dir) .. "/[^/]+\\.go$") or "file:^[^/]+\\.go$")}
    if dir and name:find("^%u") then
      local ref = defline:find("^func%s*%(") and ("\\." .. name .. "\\b") or ("\\b" .. go_package(path, repo) .. "\\." .. name .. "\\b")
      qs[2] = ref .. " file:\\.go$ file:has.content(/" .. esc(dir) .. "\\x22)"
    end
    return qs
  end
  local stem = (base or path):match("^(.-)%.[^.]+$") or base or path
  if (stem == "index" or stem == "__init__") and dir then stem = dir:match("([^/]+)$") end
  if lg == "js" then
    if not (defline:find("export") or defline:find("^%s")) then return {} end
    return {w .. " file:" .. FILE_RE.js .. " file:has.content(/" .. esc(stem) .. "[\\x22\\x27])"}
  end
  if lg == "py" then
    if name:find("^_") then return {} end
    return {w .. " file:\\.py$ file:has.content(\\b" .. esc(stem) .. "\\b)"}
  end
  return {w .. " file:" .. FILE_RE[lg]}
end
-- False positives a scoped search can still return: a file with its own definition of the same name, or (JS/TS)
-- a file whose import of the name resolves to a different module.
local function resolve(from, spec)
  local parts = {}
  for seg in (from:match("^(.*)/[^/]+$") or ""):gmatch("[^/]+") do parts[#parts + 1] = seg end
  for seg in spec:gmatch("[^/]+") do
    if seg == ".." then table.remove(parts) elseif seg ~= "." then parts[#parts + 1] = seg end
  end
  return table.concat(parts, "/")
end
local function wrong_target(p, e, d)
  local lg = lang_of(d.path)
  if p == d.path or lg == "go" then return false end
  for _, l in ipairs(e.lines) do
    for _, pat in ipairs(DEF[lg] or {}) do if l.text:match(pat) == d.name then return true end end
  end
  if lg ~= "js" then return false end
  local mod = d.path:gsub("%.%w+$", "")
  local moddir = mod:gsub("/index$", "")
  for _, l in ipairs(e.lines) do
    local spec = l.text:match("from%s*[\"']([^\"']+)[\"']") or l.text:match("import%(%s*[\"']([^\"']+)[\"']")
      or l.text:match("require%(%s*[\"']([^\"']+)[\"']")
    if spec then
      if spec:find("^%.") then
        local target = resolve(p, spec):gsub("%.%w+$", "")
        return target ~= mod and target ~= moddir
      end
      local s = spec:gsub("^[%$@~][%w]*/", "")
      return mod:sub(-#s) ~= s and moddir:sub(-#s) ~= s
    end
  end
  return false
end
local function build(c)
  local rec = {id = c.id, family = c.family, seed = c.seed, subject = c.subject, repo = CONFIG.repo, sha = CONFIG.sha,
    valid = false, reasons = {}, learned = {}}
  local function reject(msg) rec.reasons[#rec.reasons + 1] = msg; return rec end
  local truth, qsets = {}, {}
  local literal = c.family == "key-trace"
  local seed_q = literal and ("[\"'\\x60]" .. c.seed .. "[\"'\\x60=:]|\\.env\\." .. c.seed .. "\\b") or ("\\b" .. c.seed .. "\\b")
  local h0, raw0, bad = files_for(seed_q, c.seed, literal)
  if bad then return reject("seed search hit a limit") end
  if size(h0) == 0 then return reject("no code file uses the seed (" .. raw0 .. " matches were comments, docs or tests)") end
  if size(h0) > MAX_FILES then return reject("seed is used in " .. size(h0) .. " files (max " .. MAX_FILES .. ")") end
  local function add(hits, hop, via)
    local s = {}
    for p, e in pairs(hits) do
      s[p] = true
      if not truth[p] then
        local l = e.lines[1]
        truth[p] = {path = p, hop = hop, line = l.n, snippet = l.text:gsub("^%s+", ""):sub(1, 200), via = via}
      end
    end
    return s
  end
  qsets["seed"] = add(h0, 0, c.seed)
  local frontier, seen = h0, {}
  for hop = 1, 2 do
    if size(frontier) > MAX_HITS then return reject("too broad: " .. size(frontier) .. " files to follow at hop " .. hop) end
    local defs, order = {}, {}
    for p, e in pairs(frontier) do
      for name, defline in pairs(enclosing(p, e)) do
        local key = name .. "@" .. (lang_of(p) == "go" and (p:match("^(.*)/[^/]+$") or "") or p)
        if not seen[key] and not defs[key] then defs[key] = {name = name, path = p, line = defline}; order[#order + 1] = key end
      end
    end
    table.sort(order)
    rec.learned[hop] = {}
    for i, key in ipairs(order) do rec.learned[hop][i] = defs[key].name .. " (" .. defs[key].path .. ")" end
    if #order > MAX_NAMES then return reject("too broad: " .. #order .. " definitions to follow at hop " .. hop) end
    local nextf = {}
    for _, key in ipairs(order) do
      seen[key] = true
      local d = defs[key]
      if os.time() - T0 > 100 then rec.incomplete = true; return rec end
      local hits = {}
      for _, q in ipairs(queries_for(d.name, d.path, d.line, frontier[d.path].m.repo)) do
        local h, raw, wbad = files_for(q, d.name, false)
        if wbad or size(h) > MAX_HITS then return reject("too broad: " .. d.name .. " is used in " .. raw .. "+ files") end
        for p, e in pairs(h) do if not wrong_target(p, e, d) then hits[p] = e end end
      end
      qsets[d.name] = add(hits, hop, d.name)
      -- What a plain grep for the name finds, for the difficulty tier only.
      local hb, _, bbad = files_for("\\b" .. d.name .. "\\b file:" .. FILE_RE[lang_of(d.path)], d.name, false)
      if not bbad then
        local s = {}
        for p in pairs(hb) do s[p] = true end
        qsets[d.name .. " (plain grep)"] = s
      end
      for p, e in pairs(hits) do
        if nextf[p] then for _, l in ipairs(e.lines) do table.insert(nextf[p].lines, l) end else nextf[p] = e end
      end
      if size(truth) > MAX_FILES then return reject("too broad: more than " .. MAX_FILES .. " files") end
    end
    for _, e in pairs(nextf) do table.sort(e.lines, function(a, b) return a.n < b.n end) end
    frontier = nextf
  end
  local hw = files_for("\\b" .. c.seed .. "\\b", c.seed, false)
  local s = {}
  for p in pairs(hw) do s[p] = true end
  qsets["seed word"] = s
  local nt, dirs, ind, deep = size(truth), {}, 0, 0
  for p, e in pairs(truth) do
    dirs[p:match("^([^/]+/[^/]+)/") or p:match("^([^/]+)/") or "."] = true
    if e.hop >= 1 then ind = ind + 1 end
    if e.hop >= 2 then deep = deep + 1 end
  end
  local best, bestq = 0, ""
  for q, qs in pairs(qsets) do
    local tp, ns = 0, size(qs)
    for p in pairs(qs) do if truth[p] then tp = tp + 1 end end
    if tp > 0 then
      local pr, rc = tp / ns, tp / nt
      local f = 2 * pr * rc / (pr + rc)
      if f > best then best, bestq = f, q end
    end
  end
  rec.metrics = {truth_files = nt, directories = size(dirs), indirect_share = ind / nt, deep_share = deep / nt,
    best_grep_f1 = best, best_query = bestq}
  if nt < 4 then reject(nt .. " truth files (need 4-" .. MAX_FILES .. ")") end
  if size(dirs) < 2 then reject("only 1 directory") end
  if ind / nt < 0.4 then reject(string.format("indirect_share %.2f (need 0.4)", ind / nt)) end
  rec.valid = #rec.reasons == 0
  rec.tier = best <= 0.5 and "hard" or (best <= 0.85 and "medium" or "control")
  local paths = {}
  for p in pairs(truth) do paths[#paths + 1] = p end
  table.sort(paths)
  rec.truth = {}
  for i, p in ipairs(paths) do rec.truth[i] = truth[p] end
  return rec
end
local out = {}
for i, c in ipairs(CONFIG.candidates) do
  if i > 2 then
    out[#out + 1] = c.id .. ": not built, max 2 per call. Put it in the next call."
  elseif os.time() - T0 > 60 or NSEARCH > 35 then
    out[#out + 1] = c.id .. ": not built, out of time or searches. Put it in the next call."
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
  local direct = r.family == "key-trace"
    and ("reads " .. r.subject .. " directly (its name as a quoted string, or process.env) or defines a constant holding its name")
    or ("references " .. r.subject .. " itself")
  return "Repository: " .. r.repo .. ", checked out at commit " .. r.sha .. ".\n\n" ..
    "Find every source file that uses " .. r.subject .. ", directly or indirectly. A file counts if it " ..
    "(1) " .. direct .. ", (2) references a function, method, variable, constant or type whose definition " ..
    "does (1), or (3) references a function, method, variable, constant or type whose definition uses one of " ..
    "those from (2). For Go, a reference to an exported name counts in its own package or in a file that " ..
    "imports that package. Mentions in comments, help text or log messages do not count. Do not count tests, " ..
    "test helpers, mocks, fixtures, examples, stories, generated or vendored code, docs, dev tooling, or " ..
    "non-code files such as YAML, JSON, Markdown or lockfiles.\n\n" ..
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
