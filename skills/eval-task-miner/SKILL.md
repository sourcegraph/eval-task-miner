---
name: eval-task-miner
description: Mine N code-retrieval eval tasks from the user's Sourcegraph-indexed repos, for A/B testing a coding agent with vs. without Sourcegraph MCP. Use when asked to mine/generate N tasks, build an eval set, or A/B test Sourcegraph MCP. Produces five files (agent-tasks.json, grader-truth.csv, grader-details.json, eval-tasks.csv, mcp-A.json) and a short numbered "Do this next" guide that uses the runner scripts in github.com/sourcegraph/eval-task-miner.
---

# eval-task-miner

Goal: N tasks (default 3-5) whose answer is a SET OF FILE PATHS, and that a single grep of the checked-out repository cannot solve. Prefer cross-repo tasks: the answer is files in OTHER repositories of the same organization that use a package of the checked-out repository, so the agent cannot find them on disk. In an A/B pilot these were the tasks where agents chose Sourcegraph on their own and beat grep (F1 0.84 vs 0.17). Single-repo tasks qualify when they are hard tier (the best single search scores F1 <= 0.5 against the answer), or medium tier with a behavior prompt, which describes the code by what it does so there is no name to grep for. Control tasks never qualify. Medium tasks with named prompts qualify only if the user asks for them.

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
3. DISCOVER: run the DISCOVER template once per repo. It returns four candidate lists: A. key-trace (environment variables read in code), B. wrapper-chain (functions this repo defines that other code wraps or aliases), C. cross-artifact (GraphQL fields and proto messages or RPCs defined in one schema file), D. cross-repo (Go packages of this repo that other repositories in its organization import). Use as the checked-out repo one whose packages other repos import; if list D is empty for every repo, the organization has no cross-repo tasks and you use A-C only.
4. CROSS-REPO: build list D first, with the CROSS-REPO template, up to 2 candidates per call. The `seed` is a listed import path, or for a package marked "too many for the whole package", the import path plus `.Name` for one exported name that other repos use (find one with a short `keyword_search` for the package's import path). The `subject` names it, such as "the package `github.com/org/repo/lib/auditlog`" or "the type `CombinedRoutine` in the package `github.com/org/repo/lib/background`". Put repositories that only hold copies of other code, such as snapshots or test fixtures of the whole repo, in `exclude_repos`. A VALID cross-repo task is always hard tier and needs no behavior phrase.
5. BUILD: run the BUILD template with up to 2 candidates per call for lists A-C. Alternate families A, B, C, top of each list first, and skip a family whose list is empty. Each candidate needs a unique `id` (`<family>-<repo-short>-<NNN>`, lowercase `[a-z0-9-]`), its `family` (`key-trace`, `wrapper-chain` or `cross-artifact`), the `seed` exactly as listed, and a `subject` that names it, such as "the environment variable `SRC_LOG_LEVEL`", "the function `ResolveRepoRevision`" or "the GraphQL field `viewerCanAdminister`". The template returns one line per candidate with VALID or invalid, its tier, metrics and the path of its `_tmp_task-<id>` file, and for VALID candidates the lines where the seed is used ("starts at") and the names it is used through. Keep every returned path.
6. Repeat CROSS-REPO and BUILD until N candidates are VALID at hard or medium tier, or 20 candidates are built, or 16 evaluator calls are used. Most candidates are rejected quickly (too broad, ambiguous, or too few files); that is expected, so keep going down the lists. If one family keeps failing in a repo, favor the others. A candidate reported as "not built" or "ran out of time" goes into the next call.
7. BEHAVIOR: for each VALID hard or medium candidate from BUILD (not CROSS-REPO), write one noun phrase that describes its subject by what the code does, without naming it. Work from the "starts at" lines; read one of those files with `read_file` only if they are not enough. Start with the kind of thing, as the subject does: "the environment variable that ...", "the function that ...", "the GraphQL field that ...". The phrase must point to exactly one thing in the repo, and must not contain backticks, the seed, most of the seed's words (for `SRC_LOG_LEVEL`, not both "log" and "level"), a name from "used through", or a file path. Example for `GOOGLE_CLOUD_PROJECT`: "the environment variable that tells managed services which cloud account their telemetry and storage belong to".
8. EMIT: run the EMIT template with N, the number of candidates screened (entries considered from the discovery lists), every `_tmp_task` path from the CROSS-REPO and BUILD calls (valid or not), and `behavior` mapping each id from step 7 to its phrase. Leave `tiers = "hard"` unless the user asked for medium tasks with named prompts. EMIT picks the best N qualifying tasks (lowest grep F1 first, then lowest organization grep F1, one per seed), writes the task prompts, runs the leak checks and writes the four final files. If it reports that a behavior phrase leaks, rewrite that phrase and run EMIT again.

## Stopping rules
- Do not stop below N while discovered candidates remain unbuilt and budget remains.
- Never report 0 tasks if any built candidate qualified.
- Report fewer than N only after 20 candidates were built or every discovery list was used up, and say how many were invalid and why.

## What the BUILD template measures
Round 0 is every code file that uses the seed: for key-trace, the key as a whole quoted string (as in `Getenv("KEY")` or `const X = "KEY"`) or after `.env.`; for the other families, the seed as a whole word, where a cross-artifact seed also matches with its first letter capitalized the other way (a GraphQL field and its Go resolver). Comments, help text and docs never count. A seed defined more than once in code, such as the same method on two types, is rejected as ambiguous. Round 1 adds files that reference the function, method, variable, constant or type defined around each seed use; inside a Go struct or interface, that is the field or method, not the type. Round 2 does the same for every round 1 match. References are searched the way the language resolves names: Go in the same package or, for exported names, in importing files as `pkg.Name` (or `.Name` for methods); TypeScript/JavaScript in files whose import resolves to the defining module; Python in files that mention the module. A file in the same Go package that only defines a method of the same name on another type does not count. A file's hop is the round it first appears in. Tests, test utilities, mocks, fixtures, examples, stories, generated code (including protobuf, Connect and GraphQL codegen output), vendored code (including Go code copied under a folder named like a domain, such as `deps/github.com/...` or `third_party/k8s.io/...`), docs, dev tooling and non-code files are excluded. The template never ships a partial answer: if the seed is used in more than 40 files, a name is used in more than 60, a round has more than 60 files to follow or finds more than 10 definitions to follow, or the answer passes 40 files, the candidate is rejected as too broad. A candidate is VALID with 4-40 files, 2 or more top-two-level directories, and at least 40% of files at hop 1 or 2. Its tier comes from the best F1 any single search (including a plain grep for each name) achieves against the answer: hard (<= 0.5), medium (0.5-0.85), control (> 0.85). Tiers assume the searcher knows the seed, so a behavior prompt makes a task harder than its tier says.

## What the CROSS-REPO template measures
The answer is every Go file in other repositories of the checked-out repository's organization that imports the seed package, or, for a seed with `.Name`, that imports the package and uses that name through the name the file imports it as. Repositories whose root `go.mod` declares the checked-out repository's own module are copies and left out, as are those in `exclude_repos`. Tests, mocks, fakes, fixtures, examples, generated and vendored code and docs are excluded; vendored code includes any file under a folder named like a domain (`github.com`, `k8s.io`) unless the path continues with its own repository's import path, because Go copies other modules there. A candidate is VALID with 4-40 files in 2 or more other repositories. Answer paths are written `<repository>:<path>`, and EMIT records each repository's head commit, because the other repositories are not pinned. `org_grep_f1` is the best F1 of one plain organization-wide search for the seed, which an agent with GitHub code search could also run.

## Output files
Exactly five, written by the templates: `agent-tasks.json` (the only file the agent under test sees), `grader-truth.csv`, `grader-details.json`, `eval-tasks.csv`, `mcp-A.json`. The runner scripts create `mcp-B.json` themselves.

## Final answer
The reader may never have seen this conversation. Keep it short and plain.

### Part 1. Result summary
- Paste the table EMIT returned, starting with "Delivered N of requested."
- If you say why a valid task was not picked, give EMIT's rule (lowest grep F1, then lowest org_grep_f1, deepest share, most directories, one per seed) and the numbers it used. Do not give other reasons.
- Candidates screened, built, valid, and the main reasons for invalid ones. Say which families and tiers are missing (for example "no hard task").
- Caveats: truth sets are search-derived, not compiler-verified; tiers measure single-grep difficulty with the seed known, so behavior prompts are harder than their tier says; cross-repo tasks are hard tier because the answer is outside the checkout, but one organization-wide search finds as much as their org_grep_f1 says, so arm B needs a GitHub token that can read every repository under test.
- Links to the five files. Never print truth paths or file contents.

### Part 2. Do this next (print this numbered list, filled in with real task ids and clone URLs)
1. **Download the five files** from the links above into a folder named `eval/`. Do not put `eval/` inside a repo checkout.
2. **Get the runner scripts**, in the folder that contains `eval/`:
   `git clone --depth 1 https://github.com/sourcegraph/eval-task-miner harness && cp harness/scripts/* . && chmod +x run.sh preflight.sh`
3. **Clone the repo under test once:** `git clone --filter=blob:none <clone_url> base`, or set `BASE` to a clone you already have that contains the pinned commit. You need `git`, `jq`, `python3` and the `claude` CLI.
4. **Set credentials:** `unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN`, `export SRC_ACCESS_TOKEN=<your Sourcegraph access token>` and `export EVAL_GH_TOKEN=<GitHub token>`, a fine-grained token (https://github.com/settings/personal-access-tokens/new) with Resource owner the organization, Repository access "All repositories" and only "Contents: Read-only". Both arms may call the GitHub API, and arm B finds answer files only through GitHub, so the token must read every repository under test, private ones included.
5. **Preflight:** `./preflight.sh`. The last line must be `PREFLIGHT PASSED`.
6. **Smoke test:** `BASE=base ONLY=<first task id> TRIALS=1 OUT=results-smoke ./run.sh`, then `python3 aggregate.py results-smoke`. Expect 2 runs, `fail` = 0, and `mcp` > 0 for arm A.
7. **Full run:** `BASE=base TRIALS=3 MAX_TURNS=40 nohup ./run.sh > run.log 2>&1 &`. Wait until `pgrep -f run.sh` prints nothing.
8. **Report:** `python3 aggregate.py results`. For cross-repo tasks it checks files missing from the answer key on GitHub and counts real importers as correct. See the harness README for how to read it and for a prompt that lets Claude drive steps 5-8.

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
local REPO_Q = " repo:^" .. (CONFIG.repo:gsub("%.", "\\.")) .. "$ rev:" .. CONFIG.sha .. " count:all case:yes"
local SKIP = {"_test%.", "%.test%.", "%.spec%.", "%.stories%.", "/tests?/", "/[%w_]*testutils?/", "/[%w_]*testing/", "/[%w_]*testhelpers?/", "/__tests__/", "/__mocks__/", "/mocks?/",
  "/fixtures?/", "/examples?/", "/vendor/", "/node_modules/", "/third[-_]party/", "/generated/", "%.pb%.go$",
  "_gen%.go$", "%.gen%.", "%.generated%.", "%.connect%.go$", "_pb%.[jt]sx?$", "graphql%-operations%.", "/[%w_]*gen/",
  "/docs?/", "/dev/"}
local STD = {}
for w in ("context errors fmt strings strconv time json http os filepath path sync atomic sort slices maps bytes io " ..
  "ioutil bufio url log slog sql reflect regexp math rand utf8 exec runtime signal tls net template base64 hex sha256 " ..
  "md5 hmac cmp unicode testing require assert"):gmatch("%S+") do STD[w] = true end
local partial = false
local function skipped(p)
  local s = "/" .. p
  for _, pat in ipairs(SKIP) do if s:find(pat) then return true end end
  -- Go copies another module's code under a folder named like a domain (see BUILD).
  local d = s:find("%.go$") and s:find("/[%l%d%-]+%.[%l%d%-%.]*%l/")
  return d and s:sub(1, d - 1):match("[^/]*$") ~= "src" and not s:find("/" .. CONFIG.repo .. "/", 1, true) or false
end
-- Runs one search and returns the names extract() finds on matched lines, with the files each name appears in.
local function collect(query, extract, into)
  into = into or {names = {}, files = {}}
  local st = search.regex(query .. REPO_Q, function(m)
    if skipped(m.path) then return end
    for _, c in ipairs(m.chunks or {}) do
      for l in (c.content .. "\n"):gmatch("([^\n]*)\n") do
        for _, k in ipairs(extract(l)) do
          if #k >= 8 then
            if not into.files[k] then into.files[k] = {}; into.names[#into.names + 1] = k end
            into.files[k][m.path] = true
          end
        end
      end
    end
  end)
  if st.limitHit or st.incomplete then partial = true end
  return into
end
local function count(t) local n = 0 for _ in pairs(t) do n = n + 1 end return n end
local function ranked(c, max, keep)
  local out = {}
  for _, k in ipairs(c.names) do if not keep or keep(k) then out[#out + 1] = k end end
  table.sort(out, function(a, b)
    local x, y = count(c.files[a]), count(c.files[b])
    if x ~= y then return x > y end
    return a < b
  end)
  while #out > max do table.remove(out) end
  return out
end

-- A. key-trace: environment variables read in code.
local READS = [[(Getenv|getenv|LookupEnv|environ\.get|environ\[|process\.env\.|env\.(Get|MustGet)\w*\()\W{0,3}[A-Z][A-Z0-9_]{7,}]]
local a = collect(READS, function(l)
  local out = {}
  for k in l:gmatch("[^%w_]([%u][%u%d_]+)") do out[#out + 1] = k end
  return out
end)
local keys = ranked(a, 15)

-- B. wrapper-chain: exported functions this repo defines that other code wraps (returns its result) or aliases.
local b = collect([[return\s+[a-z]\w*\.[A-Z]\w{7,}\( file:\.go$]], function(l)
  local q, n = l:match("return%s+([%l][%w_]*)%.([%u][%w_]*)%(")
  return (q and not STD[q]) and {n} or {}
end)
collect([[^\s*(var\s+)?[A-Z]\w*\s*=\s*[a-z]\w*\.[A-Z]\w{7,}\s*$ file:\.go$]], function(l)
  local q, n = l:match("=%s*([%l][%w_]*)%.([%u][%w_]*)%s*$")
  return (q and not STD[q]) and {n} or {}
end, b)
collect([[^export\s*(\{[^}]+\}\s*from|const\s+\w+\s*=\s*[\w$.]+;?\s*$) file:\.(tsx?|jsx?|mjs)$]], function(l)
  local out, inner = {}, l:match("^export%s*{(.-)}")
  if inner then
    for part in inner:gmatch("[^,]+") do
      local n = part:match("^%s*([%a_$][%w_$]*)")
      if n and n ~= "type" then out[#out + 1] = n end
    end
  else
    out[1] = l:match("=%s*[%w_$.]-([%a_$][%w_$]*)%s*;?%s*$")
  end
  return out
end, b)
-- Keep names defined exactly once in this repo's code, so the seed is unambiguous and not from a dependency.
-- Names wrapped by more than 8 files are shared helpers whose answer would be too broad.
local function mid(k) return count(b.files[k]) >= 2 and count(b.files[k]) <= 8 end
local top = ranked(b, 40, mid)
local defined = {}
if #top > 0 then
  local alt = table.concat(top, "|")
  local d = {names = {}, files = {}}
  collect("^func\\s+(\\([^\\x29]*\\)\\s*)?(" .. alt .. ")\\( file:\\.go$", function(l)
    return {l:match("^func%s*%b()%s*([%w_]+)") or l:match("^func%s+([%w_]+)")}
  end, d)
  collect("^export\\s+(default\\s+)?(async\\s+)?(function\\*?|const|class|let)\\s+(" .. alt .. ")\\b file:\\.(tsx?|jsx?|mjs)$",
    function(l)
      local s = l
      for _, kw in ipairs({"export", "default", "async", "function%s*%*?", "const", "class", "let"}) do
        s = s:gsub("^" .. kw .. "%s+", "", 1)
      end
      return {s:match("^([%a_$][%w_$]*)")}
    end, d)
  for k, f in pairs(d.files) do
    local lines = 0
    for _ in pairs(f) do lines = lines + 1 end
    if lines == 1 then defined[k] = true end
  end
end
local wrapped = ranked(b, 15, function(k) return defined[k] end)

-- C. cross-artifact: GraphQL fields and proto messages or RPCs, defined in one schema file and used in code.
local c = collect([[^\s*(rpc|message|service|enum)\s+[A-Z]\w{7,} file:\.proto$]], function(l)
  return {l:match("^%s*%a+%s+([%u][%w_]*)")}
end)
collect([[^\s+[a-z]\w{7,}\s*(\(|:) file:\.(graphql|graphqls|gql)$]], function(l)
  return {l:match("^%s+([%l][%w_]*)%s*[(:]")}
end, c)
local schema = {}
for _, k in ipairs(c.names) do if count(c.files[k]) == 1 then schema[#schema + 1] = k end end
table.sort(schema, function(x, y) if #x ~= #y then return #x > #y end return x < y end)
while #schema > 15 do table.remove(schema) end

-- D. cross-repo: packages of this repository that other repositories in its organization import (Go).
local ORG = CONFIG.repo:match("^(.+)/[^/]+$")
local OSCOPE = " repo:^" .. (ORG:gsub("%.", "\\.")) .. "/ -repo:^" .. (CONFIG.repo:gsub("%.", "\\.")) .. "$ count:all case:yes"
local copies, xr = {}, {}
search.regex("^module\\s+" .. (CONFIG.repo:gsub("%.", "\\.")) .. "\\s*$ file:^go\\.mod$" .. OSCOPE, function(m) copies[m.repo] = true end)
local xst = search.keyword(CONFIG.repo .. "/ file:\\.go$" .. OSCOPE, function(m)
  if copies[m.repo] or skipped(m.path) then return end
  for _, c in ipairs(m.chunks or {}) do
    for p in c.content:gmatch('"' .. (CONFIG.repo:gsub("%p", "%%%0")) .. '/([%w_%-%./]+)"') do
      xr[p] = xr[p] or {files = {}, repos = {}}
      xr[p].files[m.repo .. ":" .. m.path] = true
      xr[p].repos[m.repo] = true
    end
  end
end)
if xst.limitHit or xst.incomplete then partial = true end
local xpk = {}
for p, v in pairs(xr) do
  local nf, nr = count(v.files), count(v.repos)
  if nr >= 2 and nf >= 4 then xpk[#xpk + 1] = {p = p, nf = nf, nr = nr} end
end
table.sort(xpk, function(x, y) if x.nr ~= y.nr then return x.nr > y.nr end return x.p < y.p end)
while #xpk > 15 do table.remove(xpk) end

local out = {"Searches hit a limit: " .. (partial and "yes, lists are partial" or "no"), "",
  "A. key-trace (subject: the environment variable KEY):"}
for _, k in ipairs(keys) do out[#out + 1] = "  " .. k .. " (" .. count(a.files[k]) .. " reading files)" end
out[#out + 1] = "B. wrapper-chain (subject: the function Name):"
for _, k in ipairs(wrapped) do out[#out + 1] = "  " .. k .. " (" .. count(b.files[k]) .. " wrapping or aliasing files)" end
out[#out + 1] = "C. cross-artifact (subject: the GraphQL field name, or the proto message or RPC Name):"
for _, k in ipairs(schema) do
  local p = next(c.files[k])
  out[#out + 1] = "  " .. k .. " (" .. (p:find("%.proto$") and "proto" or "GraphQL") .. ", " .. p .. ")"
end
out[#out + 1] = "D. cross-repo (BUILD with the CROSS-REPO template; seed is the import path, or import path plus .Name):"
for _, x in ipairs(xpk) do
  out[#out + 1] = "  " .. CONFIG.repo .. "/" .. x.p .. " (" .. x.nf .. " importing files in " .. x.nr .. " other repositories" ..
    (x.nf > 40 and "; too many for the whole package, so pick one exported name" or "") .. ")"
end
out[#out + 1] = "Build cross-repo candidates first, then alternate A, B, C, top of each list first."
return table.concat(out, "\n")
```

### CROSS-REPO

```lua
local search, file = require("search"), require("file")
local CONFIG = {
  repo = "github.com/OWNER/REPO", -- the repository the agent gets checked out
  sha = "FULL_40_CHAR_SHA",
  exclude_repos = {},             -- other repositories to leave out, such as "github.com/OWNER/old-fork"
  candidates = { -- at most 2 per call; seed is a Go import path, or an import path plus .Name for one exported name
    {id = "cross-repo-repo-001", seed = "github.com/OWNER/REPO/lib/somepkg", subject = "the package `github.com/OWNER/REPO/lib/somepkg`"},
  },
}
-- ===== Do not edit below this line. =====
local T0, NSEARCH = os.time(), 0
local MIN_FILES, MAX_FILES = 4, 40
local EXCLUDE = {"_test%.go$", "/test[%w_]*/", "/[%w_]*test/", "/[%w_]*testutils?/", "/[%w_]*testing/",
  "/[%w_]*testhelpers?/", "/mocks?/", "/mock_", "_mock%.", "/fakes?/", "/fixtures?/", "/examples?/", "/vendor/",
  "/third[-_]party/", "/generated/", "%.pb%.go$", "_gen%.go$", "%.gen%.", "%.generated%.", "%.connect%.go$",
  "/[%w_]*gen/", "/docs?/"}
local function rx(s) return (s:gsub("([%.%-%+%$%(%)%[%]%^%*%?|{}])", "\\%1")) end
local function lp(s) return (s:gsub("%p", "%%%0")) end
local function excluded(repo, p)
  local s = "/" .. p
  for _, pat in ipairs(EXCLUDE) do if s:find(pat) then return true end end
  -- Go copies another module's code under that module's import path, so a folder named like a domain (github.com,
  -- k8s.io, go.etcd.io) holds a copy. Under src/ (GOPATH layouts, Kubernetes staging/src) it holds the repository's
  -- own modules, as does a path that continues with the repository's own import path.
  local d = s:find("/[%l%d%-]+%.[%l%d%-%.]*%l/")
  return d ~= nil and s:sub(1, d - 1):match("[^/]*$") ~= "src" and not s:find("/" .. repo .. "/", 1, true)
end
-- Whether line l contains word as a whole word (frontier patterns are not available here).
local function has_word(l, word)
  local from = 1
  while true do
    local s, e = l:find(word, from, true)
    if not s then return false end
    if not l:sub(s - 1, s - 1):find("[%w_]") and not l:sub(e + 1, e + 1):find("[%w_]") then return true end
    from = e + 1
  end
end
local function is_comment(l) local t = l:match("^%s*(.-)$") return t:find("^//") or t:find("^/?%*") end
local ORG = CONFIG.repo:match("^(.+)/[^/]+$")
local SCOPE = " repo:^" .. rx(ORG) .. "/ -repo:^" .. rx(CONFIG.repo) .. "$"
for _, r in ipairs(CONFIG.exclude_repos) do SCOPE = SCOPE .. " -repo:^" .. rx(r) .. "$" end
local function find(q, cb)
  NSEARCH = NSEARCH + 1
  local st = search.regex(q .. " count:all case:yes", cb)
  return st.limitHit or st.incomplete
end
-- Repositories whose root go.mod declares this repository's own module are copies of it, not users of it. Other
-- copies, such as snapshots under another module name, go in CONFIG.exclude_repos.
local COPIES
local function copies()
  if COPIES then return COPIES end
  COPIES = {}
  find("^module\\s+" .. rx(CONFIG.repo) .. "\\s*$ file:^go\\.mod$" .. SCOPE, function(m) COPIES[m.repo] = true end)
  return COPIES
end
local function lines_of(m, f)
  for _, c in ipairs(m.chunks or {}) do
    for l in (c.content .. "\n"):gmatch("([^\n]*)\n") do if not is_comment(l) then f(l) end end
  end
end
local function build(c)
  local rec = {id = c.id, family = "cross-repo", seed = c.seed, subject = c.subject, repo = CONFIG.repo, sha = CONFIG.sha,
    valid = false, reasons = {}, skip_repos = {}, notes = {}}
  local function reject(msg) rec.reasons[#rec.reasons + 1] = msg; return rec end
  local dir, last = c.seed:match("^(.*)/([^/]+)$")
  if not dir then return reject("seed is not an import path") end
  local pname, sym = last:match("^([^.]+)%.([%u][%w_]*)$")
  local pkg = sym and (dir .. "/" .. pname) or c.seed
  if pkg:sub(1, #CONFIG.repo + 1) ~= CONFIG.repo .. "/" then return reject("seed is not a package of " .. CONFIG.repo) end
  -- The package's own name, for importers that do not rename it.
  local name = pkg:match("([^/]+)$")
  find("^package\\s+\\w+ file:^" .. rx(pkg:sub(#CONFIG.repo + 2)) .. "/[^/]+\\.go$ -file:_test\\.go$ repo:^" ..
    rx(CONFIG.repo) .. "$ rev:" .. CONFIG.sha, function(m)
    lines_of(m, function(l) name = l:match("^package%s+([%w_]+)") or name end)
    return false
  end)
  local skip = {}
  for r in pairs(copies()) do skip[r] = "declares this repository's Go module, so it is a copy" end
  -- Files in other repositories that import the package, with the name each file uses for it.
  local importers, n = {}, 0
  local bad = find(rx(pkg) .. "\\x22 file:\\.go$" .. SCOPE, function(m)
    if skip[m.repo] or excluded(m.repo, m.path) then return end
    lines_of(m, function(l)
      local alias = (l:gsub("^%s*import%s+", "")):match('^%s*([%w_%.]*)%s*"' .. lp(pkg) .. '"')
      if alias then
        importers[m.repo .. ":" .. m.path] = {repo = m.repo, path = m.path, alias = alias ~= "" and alias or name}
      end
    end)
  end)
  if bad then return reject("import search hit a limit") end
  local truth = {}
  if not sym then
    for k, f in pairs(importers) do truth[k] = f end
  else
    bad = find("\\b" .. sym .. "\\b file:\\.go$ file:has.content(" .. rx(pkg) .. "\\x22)" .. SCOPE, function(m)
      local f = importers[m.repo .. ":" .. m.path]
      if not f or f.alias == "_" then return end
      lines_of(m, function(l)
        if has_word(l, f.alias == "." and sym or (f.alias .. "." .. sym)) then truth[m.repo .. ":" .. m.path] = f end
      end)
    end)
    if bad then return reject("usage search hit a limit") end
  end
  local paths, repos = {}, {}
  for k, f in pairs(truth) do
    if not skip[f.repo] then paths[#paths + 1] = k; repos[f.repo] = true end
  end
  table.sort(paths)
  for r, why in pairs(skip) do rec.skip_repos[#rec.skip_repos + 1] = r; rec.notes[#rec.notes + 1] = r .. " " .. why end
  for _, r in ipairs(CONFIG.exclude_repos) do rec.skip_repos[#rec.skip_repos + 1] = r end
  table.sort(rec.skip_repos)
  local nr = 0
  rec.heads = {}
  for r in pairs(repos) do
    nr = nr + 1
    if nr <= 12 then
      NSEARCH = NSEARCH + 1
      search.commit("repo:^" .. rx(r) .. "$ count:1", {}, function(m) rec.heads[r] = m.oid; return false end)
    end
  end
  -- What one plain search across the organization finds, for comparison with an agent that can search GitHub.
  local plain, tp, ns = {}, 0, 0
  find((sym and ("\\b" .. name .. "\\." .. sym .. "\\b") or rx(pkg)) .. " file:\\.go$" .. SCOPE, function(m)
    plain[m.repo .. ":" .. m.path] = true
  end)
  local truthset = {}
  for _, k in ipairs(paths) do truthset[k] = true end
  for k in pairs(plain) do ns = ns + 1; if truthset[k] then tp = tp + 1 end end
  local org_f1 = (tp > 0) and (2 * (tp / ns) * (tp / #paths) / (tp / ns + tp / #paths)) or 0
  rec.metrics = {truth_files = #paths, directories = nr, indirect_share = 0, deep_share = 0, best_grep_f1 = 0,
    org_grep_f1 = org_f1, best_query = "none: every answer file is outside the checkout"}
  if #paths < MIN_FILES or #paths > MAX_FILES then reject(#paths .. " files (need " .. MIN_FILES .. "-" .. MAX_FILES .. ")") end
  if nr < 2 then reject(nr .. " repositories (need 2 or more)") end
  rec.valid = #rec.reasons == 0
  rec.tier = "hard"
  rec.truth = {}
  for i, k in ipairs(paths) do
    local f = truth[k]
    rec.truth[i] = {path = f.repo .. ":" .. f.path, hop = 0, via = sym or pkg}
  end
  return rec
end
local out = {}
for i, c in ipairs(CONFIG.candidates) do
  if i > 2 then
    out[#out + 1] = c.id .. ": not built, max 2 per call. Put it in the next call."
  elseif os.time() - T0 > 60 or NSEARCH > 60 then
    out[#out + 1] = c.id .. ": not built, out of time or searches. Put it in the next call."
  else
    local ok, rec = pcall(build, c)
    if not ok then
      out[#out + 1] = c.id .. ": script error: " .. tostring(rec):sub(1, 200)
    else
      local f = file.json("_tmp_task-" .. c.id, rec)
      local m = rec.metrics or {}
      out[#out + 1] = string.format("%s: %s files=%s repos=%s org_grep_f1=%.2f %s path=%s", c.id,
        rec.valid and "VALID" or "invalid", m.truth_files or 0, m.directories or 0, m.org_grep_f1 or 0,
        table.concat(rec.reasons, "; "), f.path)
      if #rec.notes > 0 then out[#out + 1] = "  left out: " .. table.concat(rec.notes, "; ") end
    end
  end
end
return table.concat(out, "\n") .. "\nsearches used: " .. NSEARCH .. " of 100"
```

### BUILD

```lua
local search, source, file = require("search"), require("source"), require("file")
local CONFIG = {
  repo = "github.com/OWNER/REPO",
  sha = "FULL_40_CHAR_SHA",
  exclude = {}, -- extra Lua path patterns to leave out, such as "/internal/legacy/"
  candidates = { -- at most 2 per call; family is "key-trace", "wrapper-chain" or "cross-artifact"
    {id = "key-trace-repo-001", family = "key-trace", seed = "SOME_ENV_KEY", subject = "the environment variable `SOME_ENV_KEY`"},
  },
}
-- ===== Do not edit below this line. =====
local T0, NSEARCH = os.time(), 0
local MAX_FILES, MAX_HITS, MAX_NAMES = 40, 60, 10
local EXCLUDE = {"_test%.go$", "%.test%.[jt]sx?$", "%.spec%.[jt]sx?$", "_test%.py$", "/test_[^/]*%.py$", "Tests?%.java$",
  "%.stories%.", "%.story%.", "/test[%w_]*/", "/[%w_]*test/", "/[%w_]*testutils?/", "/[%w_]*testing/",
  "/[%w_]*testhelpers?/", "/__tests__/", "/__mocks__/", "/mocks?/",
  "/mock_", "_mock%.", "/fixtures?/", "/examples?/", "/vendor/", "/node_modules/", "/third[-_]party/", "/generated/",
  "%.pb%.go$", "_gen%.go$", "%.gen%.", "%.generated%.", "%.connect%.go$", "_pb%.[jt]sx?$", "graphql%-operations%.",
  "/[%w_]*gen/", "/docs?/", "/dev/"}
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
  -- Go copies another module's code under that module's import path, so a folder named like a domain (github.com,
  -- k8s.io, go.etcd.io) holds a copy. Under src/ (GOPATH layouts, Kubernetes staging/src) it holds the repository's
  -- own modules, as does a path that continues with this repository's own import path.
  local d = lang_of(p) == "go" and s:find("/[%l%d%-]+%.[%l%d%-%.]*%l/")
  return d and s:sub(1, d - 1):match("[^/]*$") ~= "src" and not s:find("/" .. CONFIG.repo .. "/", 1, true) or false
end
local function size(t) local n = 0 for _ in pairs(t) do n = n + 1 end return n end
local function is_comment(l)
  local t = l:match("^%s*(.-)$")
  return t:find("^//") or t:find("^#") or t:find("^%*") or t:find("^/%*") or t:find("^<!%-%-") or t:find("^%-%-")
end
-- Lines of match m that contain one of words as a whole word outside comments (for key-trace seeds, as a whole
-- quoted literal or after .env.).
local function code_lines(m, words, literal)
  if type(words) == "string" then words = {words} end
  local out = {}
  for _, c in ipairs(m.chunks or {}) do
    local n = c.startLine
    for l in (c.content .. "\n"):gmatch("([^\n]*)\n") do
      if not is_comment(l) then
        local ok = false
        for _, word in ipairs(words) do
          local from = 1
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
      local l, found, defline = lines[i] or "", nil, nil
      local hit = lines[h] or ""
      if lg == "go" and i < h and (l:find("^[%w]+%s*%(%s*$") or l:find("^type%s+[%w_]+[^{]*%sstruct%s*{") or
          l:find("^type%s+[%w_]+[^{]*%sinterface%s*{")) then
        -- Go: inside a var/const block the definition is the hit line's own name, and inside a struct or
        -- interface it is the field or method on the hit line, not the type. Members are referenced as .Name.
        local n = hit:match("^%s+([%a_][%w_]*)")
        if not good(n) then break end
        found = n
        defline = l:find("^type") and ("member " .. hit:gsub("^%s+", "")) or (l:match("^%w+") .. " " .. hit:gsub("^%s+", ""))
      end
      if lg == "go" and i < h and not found and l:find("^[})]") then break end
      if not found then
        for _, pat in ipairs(DEF[lg]) do
          local n = l:match(pat)
          if good(n) then found, defline = n, l; break end
        end
      end
      if found then names[found] = defline; break end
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
      local ref = (defline:find("^func%s*%(") or defline:find("^member ")) and ("\\." .. name .. "\\b") or ("\\b" .. go_package(path, repo) .. "\\." .. name .. "\\b")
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
  if p == d.path then return false end
  -- Go: a file in the same package whose only matches define the same name (a method on another type).
  local defs = 0
  for _, l in ipairs(e.lines) do
    for _, pat in ipairs(DEF[lg] or {}) do if l.text:match(pat) == d.name then defs = defs + 1; break end end
  end
  if lg == "go" then return defs == #e.lines end
  if defs > 0 then return true end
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
  -- Schema names are often capitalized differently in code, such as a GraphQL field and its Go resolver.
  local alts, words = {[c.seed] = true}, {c.seed}
  local seed_q = "\\b" .. c.seed .. "\\b"
  if literal then
    seed_q = "[\"'\\x60]" .. c.seed .. "[\"'\\x60=:]|\\.env\\." .. c.seed .. "\\b"
  elseif c.family == "cross-artifact" then
    local f, rest = c.seed:sub(1, 1), c.seed:sub(2)
    words = {f:upper() .. rest, f:lower() .. rest}
    alts = {[words[1]] = true, [words[2]] = true}
    seed_q = "\\b[" .. f:upper() .. f:lower() .. "]" .. rest .. "\\b"
  end
  local h0, raw0, bad = files_for(seed_q, words, literal)
  if bad then return reject("seed search hit a limit") end
  if size(h0) == 0 then return reject("no code file uses the seed (" .. raw0 .. " matches were comments, docs or tests)") end
  if size(h0) > MAX_FILES then return reject("seed is used in " .. size(h0) .. " files (max " .. MAX_FILES .. ")") end
  if not literal then
    -- Two definitions of the seed (such as the same method on two types) make its references ambiguous.
    local ndef = 0
    for p, e in pairs(h0) do
      for _, l in ipairs(e.lines) do
        for _, pat in ipairs(DEF[lang_of(p)] or {}) do
          if alts[l.text:match(pat) or ""] then ndef = ndef + 1; break end
        end
      end
    end
    if ndef > 1 then return reject("ambiguous: the seed is defined " .. ndef .. " times") end
  end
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
        if not alts[name] and not seen[key] and not defs[key] then defs[key] = {name = name, path = p, line = defline}; order[#order + 1] = key end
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
  local hw = files_for("\\b" .. c.seed .. "\\b", words, false)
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
      if rec.valid then
        -- What the seed does, for writing the behavior description in step 7.
        local n = 0
        for _, t in ipairs(rec.truth) do
          if t.hop == 0 and n < 3 then
            n = n + 1
            out[#out + 1] = "  starts at " .. t.path .. ":" .. t.line .. ": " .. t.snippet:sub(1, 120)
          end
        end
        local names = {}
        for i, l in ipairs(rec.learned[1] or {}) do if i <= 5 then names[i] = l:match("^(%S+)") end end
        out[#out + 1] = "  used through: " .. table.concat(names, ", ")
      end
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
  tiers = "hard", -- "hard,medium" only if the user asked for medium tasks with named prompts
  tasks = {       -- every path the build calls returned, valid or not
    "files/_tmp_task-key-trace-repo-001.json",
  },
  behavior = {    -- task id -> what its subject does, without naming it (step 7)
    ["key-trace-repo-001"] = "the environment variable that ...",
  },
}
-- ===== Do not edit below this line. =====
local valid, rejected, chosen, seeds = {}, {}, {}, {}
-- Hard tasks always qualify. Medium tasks qualify with a behavior prompt, which hides the name a single grep
-- would start from, or when the user asked for medium tasks. Control tasks never do.
local tiers, leaks, behavior = {hard = true}, {}, CONFIG.behavior or {}
for t in CONFIG.tiers:gmatch("%a+") do if t ~= "control" then tiers[t] = true end end
local function reject(r, why) rejected[#rejected + 1] = {id = r.id, seed = r.seed, reasons = why, metrics = r.metrics} end
for _, p in ipairs(CONFIG.tasks) do
  local r = file.read_json(p)
  if not r.valid then reject(r, r.reasons)
  elseif not (tiers[r.tier] or (r.tier == "medium" and behavior[r.id])) then
    reject(r, {"tier " .. r.tier .. (r.tier == "medium" and " needs a behavior prompt" or " is never emitted")})
  else valid[#valid + 1] = r end
end
-- Why a behavior description gives the answer away, or nil. It must not name the seed, most of the seed's
-- words, a name the seed is used through, or an answer path.
local function leak(text, r)
  if text:find("\96") then return "uses backticks" end
  local low, parts, hit = text:lower(), {}, 0
  for w in r.seed:gsub("(%l)(%u)", "%1 %2"):gsub("[_%d]", " "):lower():gmatch("%a+") do
    if #w >= 4 then parts[#parts + 1] = w; if low:find(w, 1, true) then hit = hit + 1 end end
  end
  if low:find(r.seed:lower(), 1, true) or (#parts > 0 and hit * 2 > #parts) then
    return "names the seed or most of its words (" .. table.concat(parts, ", ") .. ")"
  end
  for _, l in ipairs(r.learned and r.learned[1] or {}) do
    local n = l:match("^(%S+)")
    if #n >= 4 and (" " .. text .. " "):find("[^%w_]" .. n:gsub("%p", "%%%0") .. "[^%w_]") then return "names " .. n end
  end
  for _, t in ipairs(r.truth) do if text:find(t.path, 1, true) then return "names " .. t.path end end
end
table.sort(valid, function(a, b)
  local x, y = a.metrics, b.metrics
  if x.best_grep_f1 ~= y.best_grep_f1 then return x.best_grep_f1 < y.best_grep_f1 end
  -- Cross-repo tasks all have best_grep_f1 0, so prefer the ones one organization-wide search solves least well.
  local xo, yo = x.org_grep_f1 or 0, y.org_grep_f1 or 0
  if xo ~= yo then return xo < yo end
  if x.deep_share ~= y.deep_share then return x.deep_share > y.deep_share end
  if x.directories ~= y.directories then return x.directories > y.directories end
  return a.id < b.id
end)
for _, r in ipairs(valid) do
  if #chosen < CONFIG.n and not seeds[r.seed] then
    local b = behavior[r.id]
    local why = b and leak(b, r)
    if why then
      leaks[#leaks + 1] = r.id .. ": behavior text " .. why .. ". Rewrite it and run EMIT again."
      reject(r, {"behavior text " .. why})
    else
      seeds[r.seed] = true
      r.behavior, r.style = b, b and "behavior" or "named"
      chosen[#chosen + 1] = r
    end
  end
end
local function xprompt(r)
  local org = r.repo:match("^(.+)/[^/]+$")
  local skip = {}
  for _, x in ipairs(r.skip_repos or {}) do skip[#skip + 1] = x end
  local what = r.seed:match("%.([%u][%w_]*)$") and "uses it" or "imports it"
  return "Repository: " .. r.repo .. ", checked out at commit " .. r.sha .. ". It is the only repository checked " ..
    "out locally. Other repositories in the " .. org .. " organization use packages from it.\n\n" ..
    "We plan to change " .. r.subject .. ". Find every Go file in other repositories of the " .. org ..
    " organization that " .. what .. ", so their owners can be told. Do not list files in this repository.\n\n" ..
    "Count only source files: no tests, test helpers, fakes or mocks, no generated code (such as *.pb.go or " ..
    "*.connect.go), no vendored code and no documentation. For other repositories, use their default branch." ..
    (#skip > 0 and (" Ignore " .. table.concat(skip, ", ") .. ", which only hold copies of other code.") or "") ..
    -- The answer key and aggregate.py leave out every repository whose go.mod declares this module, including ones
    -- Sourcegraph does not index, so the agent needs the rule, not only the list above.
    " Also ignore any repository whose root go.mod declares the module " .. r.repo .. ", because it is a copy of this one." ..
    "\n\nWrite your final answer to `answer.txt` in the repository root, one file per line as " ..
    "`<repository>:<path>`, for example `" .. org .. "/some-repo:cmd/server/main.go`. No other text. " ..
    "Include every file that qualifies."
end
local function prompt(r)
  if r.family == "cross-repo" then return xprompt(r) end
  local subject = r.behavior and "the subject" or r.subject
  local direct = (r.family == "key-trace"
    and ("reads " .. subject .. " directly (its name as a quoted string, or process.env) or defines a constant holding its name"))
    or (r.family == "cross-artifact" and ("defines or references " .. subject .. " itself, in a schema or in code, " ..
      "where code may capitalize its first letter differently"))
    or ("defines or references " .. subject .. " itself")
  return "Repository: " .. r.repo .. ", checked out at commit " .. r.sha .. ".\n\n" ..
    (r.behavior and ("This task describes code by what it does, not by name. The subject is " .. r.behavior ..
      ". Find it first, then work outward from it.\n\n") or "") ..
    "Find every source file that uses " .. subject .. ", directly or indirectly. A file counts if it " ..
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
  details[r.id] = {family = r.family, tier = r.tier, seed = r.seed, prompt_style = r.style, behavior = r.behavior,
    repo_heads = r.heads, skip_repos = r.skip_repos, org_grep_f1 = r.metrics.org_grep_f1,
    evidence = r.truth, learned = r.learned, metrics = r.metrics}
end
local fa = file.json("agent-tasks", agent)
local fg = file.csv("grader-truth", {"task_id", "path"}, function(write)
  for _, r in ipairs(chosen) do for _, t in ipairs(r.truth) do write({task_id = r.id, path = t.path}) end end
end)
local fe = file.csv("eval-tasks", {"id", "family", "tier", "prompt_style", "repo", "sha", "truth_files", "directories",
  "best_grep_f1", "indirect_share", "deep_share"}, function(write)
  for _, r in ipairs(chosen) do
    local m = r.metrics
    write({id = r.id, family = r.family, tier = r.tier, prompt_style = r.style, repo = r.repo, sha = r.sha, truth_files = m.truth_files,
      directories = m.directories, best_grep_f1 = string.format("%.2f", m.best_grep_f1),
      indirect_share = string.format("%.2f", m.indirect_share), deep_share = string.format("%.2f", m.deep_share)})
  end
end)
local fd = file.json("grader-details", {tasks = details, rejected = rejected, screened_count = CONFIG.screened,
  built_count = #CONFIG.tasks, valid_count = #valid, generated = os.date("!%Y-%m-%dT%H:%M:%SZ"),
  caveats = {"Truth sets are search-derived, not compiler-verified.",
    "Tiers measure single-grep difficulty with the identifier known; behavior prompts do not name it, so they are harder than their tier says."}})
local lines = {string.format("Delivered %d of %d requested (tiers: %s). Built %d, valid at those tiers %d, screened %d.",
  #chosen, CONFIG.n, CONFIG.tiers, #CONFIG.tasks, #valid, CONFIG.screened)}
for _, l in ipairs(leaks) do lines[#lines + 1] = l end
lines[#lines + 1] = ""
lines[#lines + 1] = "| id | family | tier | prompt | truth_files | directories | best_grep_f1 |"
lines[#lines + 1] = "|---|---|---|---|---|---|---|"
for _, r in ipairs(chosen) do
  local m = r.metrics
  lines[#lines + 1] = string.format("| %s | %s | %s | %s | %d | %d | %.2f |", r.id, r.family, r.tier, r.style,
    m.truth_files, m.directories, m.best_grep_f1)
end
lines[#lines + 1] = ""
for _, f in ipairs({fa, fg, fe, fd}) do lines[#lines + 1] = f.path .. " " .. f.url end
return table.concat(lines, "\n")
```
