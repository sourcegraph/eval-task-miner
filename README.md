# eval-task-miner

Mine code-retrieval tasks from your own repositories with Sourcegraph Deep Search, then A/B test a coding agent with and without the Sourcegraph MCP server on them.

This repo has two parts:

- `skills/eval-task-miner/SKILL.md` is a Deep Search skill. It finds tasks whose answer is a set of files spread across a codebase, verifies the answer keys, and writes five files you download.
- `scripts/` runs those tasks with the Claude Code CLI in two arms and reports accuracy, time, tokens and cost for each arm.

## 1. Add the skill to Deep Search

Pick one of these:

- **Inline:** go to **User settings → Deep Search → Agents** (or **Administration → Deep Search → Agents** to add it for everyone) and click **Add skill**. Copy `name` and `description` from the frontmatter of `SKILL.md` into their fields, and paste everything below the frontmatter into **Content**.
- **From a repo:** if this repo (or a fork) is indexed by your Sourcegraph instance, add it as a skill source on the same page. Deep Search picks up `skills/eval-task-miner/SKILL.md`.

## 2. Mine tasks

Ask Deep Search, for example:

> Use the eval-task-miner skill to mine 5 tasks from github.com/my-org/my-repo.

The skill keeps only tasks that a single grep of the checked-out repository cannot solve, and prefers cross-repo tasks: find every file in other repositories of your organization that uses a package of the checked-out one. In a pilot on Sourcegraph's own repositories, those were the tasks where the agent chose Sourcegraph on its own and beat local search (F1 0.84 vs 0.17). It also mines single-repo tasks from environment variables, functions that other code wraps or aliases, and GraphQL fields or proto messages, keeping hard-tier ones and medium-tier ones whose prompt describes the code instead of naming it. If you also want medium-tier tasks with named prompts, say so in the request. Cross-repo tasks need Go code and an organization whose repositories import each other.

It replies with a summary table, links to five files, and a numbered "Do this next" list:

| File | Who reads it |
|---|---|
| `agent-tasks.json` | The agent under test. Task prompts only, no answers. |
| `grader-truth.csv` | `aggregate.py`. The answer key. |
| `grader-details.json` | You. Evidence for every answer file, rejected candidates. |
| `eval-tasks.csv` | `aggregate.py` and you. Tier and difficulty metrics per task. |
| `mcp-A.json` | Arm A. Sourcegraph MCP server config. |
| `mcp-B.json` | Arm B. No MCP servers. Created by `run.sh` and `preflight.sh`, not downloaded. |

## 3. Run the A/B test

You need `git`, `jq`, `python3`, the [Claude Code CLI](https://docs.anthropic.com/en/docs/claude-code) and the [GitHub CLI](https://cli.github.com) signed in (`gh auth login`) with access to the repositories under test.

1. Put the five downloaded files in a folder named `eval/`, outside any repo checkout.
2. In the folder that contains `eval/`, get the scripts:

   ```bash
   git clone --depth 1 https://github.com/sourcegraph/eval-task-miner harness
   cp harness/scripts/* . && chmod +x run.sh preflight.sh
   ```

3. Clone the repo under test once: `git clone --filter=blob:none <clone_url from agent-tasks.json> base`. The filter skips old file contents, which matters for large repos. A clone you already have works too: set `BASE` to it, as long as it has the pinned commit.
4. Set credentials. Claude Code should use its own login, not a stale API key. Both arms may call the GitHub API with `gh api`, which can also write, so they get a separate token that can only read. Create it at https://github.com/settings/personal-access-tokens/new with Resource owner your organization, Repository access "All repositories" and only the permission "Contents: Read-only". Your organization may need to approve it. The token must reach every repository under test, private ones included: arm B finds answer files only through GitHub, so a public-only token for private repositories hands arm A the win. `preflight.sh` checks this.

   ```bash
   unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
   export SRC_ACCESS_TOKEN=<your Sourcegraph access token>
   export EVAL_GH_TOKEN=<the read-only GitHub token, github_pat_...>
   ```

5. Run `./preflight.sh`. The last line must be `PREFLIGHT PASSED`.
6. Smoke test one task, one trial per arm:

   ```bash
   BASE=base ONLY=<first task id> TRIALS=1 OUT=results-smoke ./run.sh
   python3 aggregate.py results-smoke
   ```

   Expect 2 runs, `fail` = 0, and `mcp` above 0 for arm A. If not, read `results-smoke/*.stderr` and the `.jsonl` files.

7. Full run, in the background:

   ```bash
   BASE=base TRIALS=3 MAX_TURNS=40 nohup ./run.sh > run.log 2>&1 &
   ```

   Follow it with `tail -f run.log`. It is done when `pgrep -f run.sh` prints nothing.

8. Report: `python3 aggregate.py results`. Every run is also in `results/runs.csv`. For cross-repo tasks it checks extra files on GitHub with your own `gh` login (read-only calls) and caches the verdicts in `eval/verified-extras.json`.

Each trial runs in a fresh git worktree at the pinned commit. Arm A gets the Sourcegraph MCP server plus local tools. `run.sh` loads the Sourcegraph tools into the prompt upfront (`alwaysLoad`), because by default Claude Code shows the agent only their names until it searches for them, and agents then rarely use them. It also allows the Sourcegraph tools explicitly, because `--permission-mode acceptEdits` approves only file edits and nobody can approve a tool in `claude -p`. The Deep Search tools are blocked, because Deep Search does its work on the Sourcegraph side and its tokens and cost would not appear in arm A's numbers. Arm B runs without `SRC_ACCESS_TOKEN` and `SRC_ENDPOINT`, so it cannot reach Sourcegraph through the `src` CLI either. Both arms may run `gh search`, `gh api`, `gh repo clone` and `git clone`, as a developer without Sourcegraph would, so arm A is arm B plus Sourcegraph. Agents reach for `gh search` and `gh api` about equally, so allowing only one made arm B's score depend on which command it typed. They run with `EVAL_GH_TOKEN` instead of your `gh` login, so they can read the repositories under test but cannot write to GitHub. Both arms use `--permission-mode acceptEdits`, which can deny some shell commands, such as pipelines; check the `.jsonl` files for repeated denials if an arm runs out of turns. The agent never measures itself: time, tokens and cost come from the `result` line of each run's stream-json output.

## How to read the report

- Compare accuracy, time, tokens and cost together. Equal F1 with fewer turns, tokens or seconds in arm A is still a result.
- `fail` counts runs with no result line; they are left out of the means. A run that finished without writing `answer.txt` gave up, and scores F1 0. `mcp` counts only MCP calls that ran; denied or failed calls are listed under WARNINGS. `capd` counts runs that ended with something other than `success`, such as `error_max_turns`. If many runs hit the cap, raise `MAX_TURNS` for both arms and run again.
- Arm A runs with 0 MCP calls are adoption failures, not measurements of MCP.
- For cross-repo tasks, read CHECKED EXTRAS first. The answer key only covers repositories that Sourcegraph indexes, but agents with GitHub search find importers in other repositories too. `aggregate.py` reads each extra file from GitHub and counts it as correct when it imports the package (and, for a `.Name` seed, uses the name), is not a test, generated or vendored file, and is in the organization. So recall is measured against the key plus every file any run verifiably found, and precision counts only real mistakes. `--key-only` scores against the key alone. Many verified extras also show how much of the organization Sourcegraph does not index, which limits arm A.
- For single-repo tasks, read the EXTRA FILES section. A file that every trial returns but the answer key lacks often means the key is incomplete.
- If both arms are within about 0.05 F1, the tasks cannot tell the arms apart. That is not evidence that MCP does not help. `prompt_style` in `eval/eval-tasks.csv` says which tasks name their subject and which describe it.
- Three tasks with three trials is a pilot. For a real comparison, mine at least 5 tasks including hard ones, or keep only tasks where arm B scores below about 0.7.

## Optional: let Claude drive the run

Open a separate interactive Claude Code session in the folder that contains `eval/` and paste:

```text
You are the orchestrator for an A/B eval. Do not solve any task yourself.
1. Run ./preflight.sh. If it does not end with PREFLIGHT PASSED, stop and tell me.
2. Start the run in the background: BASE=base TRIALS=3 MAX_TURNS=40 nohup ./run.sh > run.log 2>&1 &
   Never run it in the foreground; your Bash tool will time out.
3. Every few minutes run: tail -n 5 run.log; ls results | wc -l. Continue until pgrep -f run.sh prints nothing.
4. Run python3 aggregate.py results.
5. Report using only the aggregator output: the tables, the WARNINGS and EXTRA FILES sections,
   and one plain paragraph of interpretation. If both arms are within about 0.05 F1 and no tier
   is hard, say the tasks cannot tell the arms apart. Do not say MCP does not help.
Rules: do not read or edit anything in eval/ other than by running the scripts. Do not edit
run.sh or aggregate.py. Do not retry failed runs. Tell me and wait.
```

## Caveats

- Vendored code is left out of answer keys, including Go code copied under a folder named like a domain, such as `deps/github.com/...` or `third_party/k8s.io/...`. Folders like that directly under `src/` (GOPATH layouts, Kubernetes `staging/src`) count as the repository's own code.
- Cross-repo answer keys use the other repositories' default branches on the day they were mined, recorded in `grader-details.json`. Run cross-repo tasks soon after mining; the answers drift as those repositories change.
- Answer keys come from search plus reading files, not from a compiler, so they can miss files. The BUILD step follows names the way each language resolves them and rejects candidates whose reference chain is too broad to trace, rather than shipping a partial key.
- Tasks mined with a version of the skill from before December 14, 2026 can have junk answer keys built from comments and help text. Re-mine them with the current `SKILL.md`.
- Tiers measure how well a single grep finds the answer when you know the identifier, not how hard the task is for an agent. Behavior prompts hide the identifier, so they are harder than their tier says.
- The scripts target the Claude Code CLI. Other agents need their own `run.sh`.
