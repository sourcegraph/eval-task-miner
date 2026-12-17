# Scores every run and reports accuracy, time, tokens, cost, turns and MCP calls per arm.
# usage: python3 aggregate.py [results_dir] [--key-only]   (run from the folder that contains eval/)
# For cross-repo tasks, files an agent lists that the answer key lacks are checked on GitHub with gh: a file that
# really imports (or uses) the seed counts as correct, because the key only covers repositories Sourcegraph indexes.
# Checks are cached in eval/verified-extras.json. --key-only scores against the answer key alone.
import csv, json, glob, os, re, subprocess, sys, urllib.parse
from collections import defaultdict
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
OUT = ARGS[0] if ARGS else "results"
KEY_ONLY = "--key-only" in sys.argv
def norm(p):
    # A path, or repo:path for tasks that span repositories (github.com/org/repo:path, org/repo:path or a URL).
    p = re.sub(r"^https?://", "", p.strip().strip("`").replace("\\", "/"))
    repo, sep, path = p.rpartition(":")
    if sep and "/" in repo:
        repo = repo if repo.count("/") >= 2 else "github.com/" + repo
        return repo.lower() + ":" + (path[2:] if path.startswith("./") else path)
    return p[2:] if p.startswith("./") else p
truth = defaultdict(set)
for r in csv.DictReader(open("eval/grader-truth.csv")):
    truth[r["task_id"]].add(norm(r["path"]))
tier = {r["id"]: r["tier"] for r in csv.DictReader(open("eval/eval-tasks.csv"))}
home = {t["id"]: t["repo"].lower() for t in json.load(open("eval/agent-tasks.json"))}
details = json.load(open("eval/grader-details.json"))["tasks"] if os.path.exists("eval/grader-details.json") else {}
runs = []
for f in sorted(glob.glob(f"{OUT}/*.jsonl")):
    base = os.path.basename(f)[:-6]
    arm, rest = base.split("-", 1)
    tid, n = rest.rsplit("-", 1)
    res, tools, mcp_ids, mcp_failed = None, 0, set(), 0
    for line in open(f):
        try: e = json.loads(line)
        except ValueError: continue
        if not isinstance(e, dict): continue
        msg = e.get("message") if isinstance(e.get("message"), dict) else {}
        content = msg.get("content") if isinstance(msg.get("content"), list) else []
        blocks = [b for b in content if isinstance(b, dict)]
        if e.get("type") == "assistant":
            for b in blocks:
                if b.get("type") == "tool_use":
                    tools += 1
                    if b.get("name", "").startswith("mcp__"): mcp_ids.add(b.get("id"))
        elif e.get("type") == "user":
            # A denied or failed MCP call comes back as an error result; count only calls that ran.
            mcp_failed += sum(1 for b in blocks if b.get("type") == "tool_result" and b.get("is_error")
                              and b.get("tool_use_id") in mcp_ids)
        elif e.get("type") == "result":
            res = e
    ans_path = f"{OUT}/{base}.answer.txt"
    # A run that finished without writing an answer gave up, which scores 0; only a run with no result line failed.
    ans = {norm(l) for l in open(ans_path) if l.strip()} if os.path.exists(ans_path) else (set() if res else None)
    u = (res or {}).get("usage") or {}
    if ans and any(":" in x for x in truth[tid]):  # cross-repo task: a bare path is a file in the checked-out repo
        ans = {x if ":" in x else f"{home.get(tid, '')}:{x}" for x in ans}
    runs.append(dict(arm=arm, task=tid, tier=tier.get(tid, "?"), n=n, ans=ans, no_answer=not os.path.exists(ans_path),
        # An API error (such as a usage limit, 429) means the agent never got to work: not scored.
        harness_fail=(ans is None or res is None or bool(res.get("api_error_status"))
                      or res.get("terminal_reason") == "api_error"),
        subtype=(res or {}).get("subtype", "no_result"),
        secs=((res or {}).get("duration_ms") or 0) / 1000,
        tin=u.get("input_tokens", 0), tout=u.get("output_tokens", 0),
        tcache=u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
        cost=(res or {}).get("total_cost_usd") or 0, turns=(res or {}).get("num_turns") or 0,
        tools=tools, mcp=len(mcp_ids) - mcp_failed, mcp_failed=mcp_failed))

# Checking extra files on GitHub. The rules match the CROSS-REPO template in SKILL.md.
SKIP_KIND = re.compile(r"_test\.go$|/test\w*/|/\w*test/|/\w*testutils?/|/\w*testing/|/\w*testhelpers?/|/mocks?/|/mock_|"
    r"_mock\.|/fakes?/|/fixtures?/|/examples?/|/vendor/|/third[-_]party/|/generated/|\.pb\.go$|_gen\.go$|\.gen\.|"
    r"\.generated\.|\.connect\.go$|/\w*gen/|/docs?/")
DOMAIN_DIR = re.compile(r"/[a-z0-9-]+\.[a-z0-9.-]*[a-z]/")
class Unreachable(Exception): pass
def gh_file(repo, path):
    """The file on the repository's default branch, or None if it does not exist."""
    owner_name = repo.removeprefix("github.com/")
    r = subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github.raw",
                        f"repos/{owner_name}/contents/{urllib.parse.quote(path)}"], capture_output=True, text=True, timeout=60)
    if r.returncode == 0: return r.stdout
    if "404" in r.stderr or "Not Found" in r.stderr: return None
    raise Unreachable(r.stderr.strip()[:200])
gomod = {}
def check_extra(tid, key):
    """'ok' when the file qualifies, else why not."""
    d = details[tid]
    repo, _, path = key.partition(":")
    hrepo = home[tid]
    if not path: return "not written as <repository>:<path>"
    if repo == hrepo: return "in the checked-out repository"
    if not repo.startswith(hrepo.rsplit("/", 1)[0] + "/"): return "outside the organization"
    if repo in {r.lower() for r in d.get("skip_repos") or []}: return "in a repository the prompt says to ignore"
    if not path.endswith(".go"): return "not a Go file"
    s = "/" + path
    m = DOMAIN_DIR.search(s)
    if SKIP_KIND.search(s) or (m and s[:m.start()].rsplit("/", 1)[-1] != "src" and f"/{repo}/" not in s):
        return "a test, mock, generated, vendored or docs file"
    if not repo.startswith("github.com/"): return "cannot check repositories outside github.com"
    if repo not in gomod: gomod[repo] = gh_file(repo, "go.mod") or ""
    if re.search(rf"(?m)^module\s+{re.escape(hrepo)}\s*$", gomod[repo]): return "repository is a copy of the checked-out one"
    text = gh_file(repo, path)
    if text is None: return "no such file on the default branch"
    seed = d["seed"]
    pdir, last = seed.rsplit("/", 1)
    sm = re.match(r"^([^.]+)\.([A-Z]\w*)$", last)
    pkg, sym = (f"{pdir}/{sm[1]}", sm[2]) if sm else (seed, None)
    code = [l for l in text.splitlines() if not re.match(r"\s*(//|/?\*)", l)]
    aliases = [m[1] or pkg.rsplit("/", 1)[1] for l in code if (m := re.match(rf'\s*(?:import\s+)?([\w.]*)\s*"{re.escape(pkg)}"', l))]
    if not aliases: return "does not import " + pkg
    if not sym: return "ok"
    words = [sym if a == "." else f"{a}.{sym}" for a in aliases if a != "_"]
    if any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", l) for w in words for l in code): return "ok"
    return f"imports {pkg} but does not use {sym}"
verified, rejected_extras, unreachable = defaultdict(set), defaultdict(lambda: defaultdict(list)), []
cache = json.load(open("eval/verified-extras.json")) if os.path.exists("eval/verified-extras.json") else {}
for tid in sorted({x["task"] for x in runs}):
    if KEY_ONLY or details.get(tid, {}).get("family") != "cross-repo": continue
    extras = set().union(*[x["ans"] for x in runs if x["task"] == tid and x["ans"]]) - truth[tid]
    done = cache.setdefault(tid, {})
    for i, k in enumerate(sorted(extras - set(done))):
        print(f"checking {tid} extra {i + 1}: {k}", file=sys.stderr)
        try: done[k] = check_extra(tid, k)
        except Exception as e: unreachable.append(f"{tid} {k}: {e}")
    for k in extras & set(done):
        if done[k] == "ok": verified[tid].add(k)
        else: rejected_extras[tid][done[k]].append(k)
if cache:
    with open("eval/verified-extras.json", "w") as fh: json.dump(cache, fh, indent=1, sort_keys=True)
for x in runs:
    t, ans = truth[x["task"]] | verified[x["task"]], x["ans"]
    tp = len(t & ans) if ans is not None else 0
    p = tp / len(ans) if ans else 0.0
    rc = tp / len(t) if t else 0.0
    x.update(f1=2*p*rc/(p+rc) if p+rc else 0.0, p=p, r=rc)
def mean(xs): return sum(xs) / len(xs) if xs else float("nan")
METRICS = ["f1", "p", "r", "secs", "tin", "tout", "tcache", "cost", "turns", "tools", "mcp"]
def summarize(rs):
    ok = [x for x in rs if not x["harness_fail"]]
    s = {m: mean([x[m] for x in ok]) for m in METRICS}
    s["runs"], s["scored"], s["fail"] = len(rs), len(ok), len(rs) - len(ok)
    s["capped"] = sum(x["subtype"] != "success" for x in rs)
    return s
def line(name, arm, s):
    return (f"{name:<28}{arm:<4}{s['runs']:>5}{s['scored']:>7}{s['fail']:>6}{s['capped']:>6}"
            f"{s['f1']:>6.2f}{s['p']:>6.2f}{s['r']:>6.2f}{s['secs']:>8.0f}{s['tin']:>9.0f}{s['tout']:>8.0f}"
            f"{s['tcache']:>10.0f}{s['cost']:>7.2f}{s['turns']:>6.1f}{s['mcp']:>5.1f}")
def table(title, keyfn):
    print(f"\n== {title} ==")
    print(f"{'group':<28}{'arm':<4}{'runs':>5}{'scored':>7}{'fail':>6}{'capd':>6}{'F1':>6}{'P':>6}{'R':>6}{'time_s':>8}"
          f"{'in_tok':>9}{'out_tok':>8}{'cache_tok':>10}{'cost$':>7}{'turns':>6}{'mcp':>5}")
    groups = defaultdict(list)
    for x in runs: groups[(keyfn(x), x["arm"])].append(x)
    S = {k: summarize(v) for k, v in groups.items()}
    for (g, arm) in sorted(S): print(line(g, arm, S[(g, arm)]))
    print("-- paired A minus B (negative time/tokens/cost = A is cheaper) --")
    for g in sorted({k[0] for k in S}):
        if (g, "A") in S and (g, "B") in S:
            a, b = S[(g, "A")], S[(g, "B")]
            print(f"{g:<28}dF1={a['f1']-b['f1']:+.2f}  dtime={a['secs']-b['secs']:+.0f}s  "
                  f"dtokens={(a['tin']+a['tout']+a['tcache'])-(b['tin']+b['tout']+b['tcache']):+.0f}  "
                  f"dcost=${a['cost']-b['cost']:+.2f}  dturns={a['turns']-b['turns']:+.1f}")
table("Per task", lambda x: x["task"])
table("Per tier", lambda x: x["tier"])
table("Overall", lambda x: "all")
print("\nWARNINGS")
for x in runs:
    if x["harness_fail"]: print(f"  harness failure (not scored): {x['arm']}-{x['task']}-{x['n']} subtype={x['subtype']}")
    elif x["subtype"] != "success": print(f"  scored but ended abnormally: {x['arm']}-{x['task']}-{x['n']} subtype={x['subtype']}")
    if x["arm"] == "A" and x["mcp"] == 0 and not x["harness_fail"]: print(f"  arm A made 0 MCP calls that ran: {x['task']}-{x['n']}")
    if x["mcp_failed"]: print(f"  {x['mcp_failed']} MCP calls were denied or failed: {x['arm']}-{x['task']}-{x['n']}")
    if x["no_answer"] and not x["harness_fail"]: print(f"  no answer.txt, scored as F1 0: {x['arm']}-{x['task']}-{x['n']}")
    if x["arm"] == "B" and x["mcp"] > 0: print(f"  arm B used MCP (config leak): {x['task']}-{x['n']}")
if not details and not KEY_ONLY: print("  eval/grader-details.json is missing, so extra files were not checked on GitHub")
for u in unreachable: print(f"  could not check (scored as wrong, rerun to retry): {u}")
if verified or rejected_extras:
    print("\nCHECKED EXTRAS: files missing from the answer key that agents listed, checked on GitHub")
    for tid in sorted(set(verified) | set(rejected_extras)):
        print(f"  {tid}: key {len(truth[tid])} files, {len(verified[tid])} more verified and scored as correct")
        for k in sorted(verified[tid]): print(f"    + {k}")
        for why, ks in sorted(rejected_extras[tid].items()): print(f"    - {len(ks)} wrong: {why}, such as {sorted(ks)[0]}")
print("\nEXTRA FILES returned by every scored trial but missing from the truth set (the key may be wrong, read them):")
for tid in sorted(truth):
    sets = [x["ans"] for x in runs if x["task"] == tid and not x["harness_fail"]]
    common = set.intersection(*sets) - truth[tid] - set(cache.get(tid, {})) if sets else set()
    if common: print(f"  {tid}: {sorted(common)}")
cols = ["arm","task","tier","n","harness_fail","no_answer","subtype","f1","p","r","secs","tin","tout","tcache","cost","turns","tools","mcp","mcp_failed"]
with open(f"{OUT}/runs.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore"); w.writeheader()
    for x in runs: w.writerow(x)
print(f"\nPer-run data written to {OUT}/runs.csv")
