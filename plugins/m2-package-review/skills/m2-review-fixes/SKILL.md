---
name: m2-review-fixes
description: Fix the findings of a finished Macaulay2 package review by splitting them into rounds and handing each round to a subagent, one after another, on a fix branch. Covers grouping findings by the code they touch, finding the other M2 packages that depend on the package, baselining their tests, writing short self-contained briefs, dispatching and following the rounds, and reporting. Use this whenever a review from m2-package-review (review.json / review.md) or a similar list of findings for an M2 package exists and the user wants the issues fixed — "fix everything in the review", "split up the work", "have agents fix these", "make a branch with the fixes", "fix the criticals" — even if they don't mention subagents or rounds.
---

# Fixing a reviewed Macaulay2 package with subagents

You coordinate; subagents fix. A review of a package lists dozens of findings, many touching the
same few functions. One agent fixing all of them runs out of context, and agents fixing them in
parallel edit the same lines. So split the findings into rounds by the code they change, order the
rounds so each builds on the last, and give each round to a fresh subagent with a short brief.

The result is a branch with one commit per fix (or per root cause), each with a regression test and
a message that explains the problem and the fix on its own.
The package's tests and its dependents' tests pass. Nothing is pushed unless the user asks.

The review's JSON is the source of truth for what each finding means; its `confirm_or_fix` says what
to do. The review skill, `m2-package-review`, states the goals and constraints a fix must meet.
Subagents read both themselves, so briefs stay short. The two skills ship in one plugin; if this one
was installed on its own, install that plugin too. The script below prints where it found the review
skill, and that is the path to put in the briefs.

## Step 1 — Check the ground

- **Source matches the review.** The review's `snapshot` names the file and often its SHA-256.
  Compare with `sha256sum`. If the file has moved on, the review's line numbers are stale. Subagents
  find code by function name anyway, so say in the brief that line numbers refer to the reviewed file.
- **Findings to leave out.** Skip any finding the user has withdrawn or the review's limitations
  call a false positive.
- **Branch.** Work on a branch such as `<package>-fixes`, from the base the user names (in the
  Macaulay2/M2 repository, `development`). Don't push or open a pull request unless asked.
- **Test command.** Test with the installed M2, loading packages from the working tree:

  ```bash
  M2 -q --stop --srcdir <tree>/M2/ -e 'check "Package"; exit 0'
  ```

  `<tree>/M2/` is the directory that holds `Macaulay2/packages`. `--srcdir` puts the tree's
  packages first on the path, and `check` passes it on to every test subprocess, so the package and
  every dependent load from the tree. `--stop` makes a failure exit instead of waiting in the
  debugger. Confirm the path once: `-e 'needsPackage "Package"; print Package#"source file"; exit 0'`.
  For a package outside the M2 tree, use
  `needsPackage("Package", FileName => "<path>/Package.m2"); check Package`; each test subprocess
  reloads the package from its `"source file"`. `--script` must be M2's first argument, so pass
  scripts with `-e 'load "file.m2"; exit 0'` instead.
- **Permissions.** Subagents need to run M2, which writes temporary files under `/tmp`, and to
  commit. If they run in a sandbox, check once that both work before dispatching rather than
  discovering it mid-round.

## Step 2 — Map the findings and the dependents

```bash
python3 -I <skill-dir>/scripts/fix_plan.py review.json --root <dir holding Package.m2> [--packages <dir>]
```

`--root` is the directory the review's evidence paths are relative to. `--packages` defaults to it,
which inside the M2 tree is `M2/Macaulay2/packages`, where the dependents live. The script prints
where it found the review skill's `SKILL.md` (for the briefs), then:

1. each finding's cited locations, placed in the definition, documentation page or TEST block that
   holds them (`test 13` is the index `check(13, "Package")` takes);
2. the places more than one finding touches: the seeds of your rounds;
3. the packages that load this one, where, and which of its exported symbols their loaded code uses.

Read the dependents' call sites. Other packages rely on behavior the review may change: globals they
set, files they read back, options they toggle, the shape of results. A fix that is right for the
package can break them. Note which rounds touch what each dependent uses. Uses in documentation or
after `end` can't break, because Macaulay2 never runs them; a load marked deferred happens only when
one of the dependent's functions runs (an opt-in backend, for example).

**Baseline.** Before the first round, run the package's tests and each dependent's tests once. Then
every round can tell its own failures from old ones. "capture failed; retrying" is the test runner
retrying in a fresh process; it is not a failure. A dependent that fails because an external program
is missing can't be fixed by a subagent: tell the user, since they can install it.

## Step 3 — Split the findings into rounds

Group by the code a fix changes, not by severity. Findings that share a function, a helper, a global
or a data representation go in one round: one subagent reads that code once and fixes it coherently,
and two subagents can't collide on it. Use the script's shared places as seeds, then read the
findings' `confirm_or_fix`, which sometimes points somewhere the evidence doesn't.

Order the rounds so later ones build on earlier ones:

1. **Shared foundations:** what most of the package goes through. That is its types and
   constructors, global state, option handling and caches, plus the process and file handling if the
   package runs an external program. These change how every call and every test behaves, so they go
   first.
2. **Representations and edge cases:** conversions between forms, empty, zero and degenerate
   inputs, and parsing of whatever the package reads.
3. **The public operations built on them.**
4. **Semantic fixes that need a decision** (below).
5. **Documentation and test coverage last**, so the pages describe the final behavior and the new
   tests cover it.

Skip a stage the review gives nothing to; most packages have no external program and no files.

Keep a round to one area, about four to nine findings; a documentation round can be larger. A finding
with a code part and a documentation part can be split across rounds: name the part in each brief.

Run rounds one after another. A package is usually one `.m2` file whose tests sit together, so
parallel rounds conflict even when their functions don't. Parallel rounds are safe only when they
touch different files and different tests.

**Decisions.** Some fixes are the user's call:

- removing or renaming an exported function, option or accepted value;
- changing what an exported function returns, or the type of a value it returns;
- choosing between alternatives in `confirm_or_fix` that differ in public behavior;
- needing a newer external program or a new dependency.

Collect them, ask once before dispatching, and put each answer into its round's brief as one line.
Without an answer, keep exported names and documented behavior working and warn where something has
no effect. A public change the review itself prescribes, such as a value that becomes a fraction or
a key that gains a field, needs no decision. List it in the plan anyway, so the user sees it before
it happens.

Show the user the plan in a short table (round, findings, area, why together), with the decisions and
the public changes, then dispatch. If they already said to go ahead, don't wait for approval. If they
asked only for a plan, include the first round's brief, so they can judge the instructions as well as
the split.

## Step 4 — Brief each subagent

A subagent starts with nothing but its brief. Keep the brief short. The review already describes each
finding, and the review skill already states the constraints. Restating them invites the two versions
to drift, and a long brief buries the one line that matters. Fill in this template:

```
On branch <branch>, fix review findings <ids> in <path/to/Package.m2>. They're described in <review.json> and <review.md>; line numbers there refer to the unmodified file.[ Earlier rounds already committed fixes on this branch; see git log.]

First read the goals and constraints in the m2-package-review skill (<review skill SKILL.md>), focusing on <sections> and the matching sections of references/checklist.md. Follow references/style-guide.md for code and docs.

Work through the findings one or a few at a time: fix, add a regression test, run the tests, commit. Begin each new test with a comment saying what behavior it checks, and explain any input chosen for a non-obvious reason. Write each commit message for someone reading the history who has never seen the review: what was wrong and how it showed up, then what the fix changes and why, and the tests it adds. Don't cite finding IDs or the review files there, or in comments and tests. In your final report, list which commit fixes which finding.

Run tests with the installed M2, loading packages from this tree:
<test command>

Other M2 packages call <Package> (<dependents, and how any load on demand>; grep <packages dir> for others). For each fix, run the tests of the packages whose calls it affects, or read the code around those calls, and confirm the fix doesn't break them. <baseline: e.g. "On the unmodified branch all their tests pass.">

<decision lines, if any>Keep exported names and documented behavior working unless a finding says otherwise. Don't push.
```

The bracketed sentence goes in from the second round on. Choose `<sections>` from the round's
finding kinds, and add R3 to every round that adds tests.

| Finding kind | Review-skill section |
|---|---|
| `correctness` | R2 (with R1 when a public result changes) |
| `api-contract` | R1 |
| `robustness-validation` | I1 |
| `state-side-effects` | I2 |
| `documentation` | I3 |
| `external-lifecycle` | I4 |
| `tests` | R3 |

For the documentation round, add: "Also update the documentation for behavior that earlier commits
on this branch changed." Earlier rounds update pages as their behavior changes, and this catches
what they missed.

Don't add fix instructions of your own beyond the review's text and the user's decisions. In
particular, don't tell a subagent to remove or rename public API unless the user chose that.

## Step 5 — Dispatch and follow

Spawn one subagent per round with its brief as the whole task. Start the next round when the previous
one reports. Save each brief and each final report in a scratch directory: you need them for status
updates and for the final report.

Don't redo a subagent's work. Re-running its tests or re-reviewing its commits doubles the cost, and
the subagent ran the same tests. Check only what is cheap and structural:

- the branch has new commits, and the report maps each of the round's findings to one of them;
- each commit message explains its problem and fix without citing the review, its finding IDs or its
  files. Commits outlive the review: whoever reads the history, upstream maintainers included, has
  only the message and the diff;
- the working tree is clean;
- the report says which tests ran, and that they passed.

If a finding is missing or the report shows failures, send a follow-up for just that before moving on.
If a round's diff is far larger than its findings need (a restructuring rather than fixes), tell the
user. If they want small diffs, for an upstream pull request say, add "Keep changes as small as the
findings allow" to the remaining briefs.

When the user asks for status, say which round is running and list the commits since it started.
The finding behind each commit comes from the subagent's report, not from the commit message.

## Step 6 — Report

When the last round finishes, give the user:

- a table of rounds: findings, the commits that fixed them (from the reports), and anything left
  unfixed or changed in scope;
- the tests the subagents reported: the package's count before and after, and each dependent's;
- the size of the diff;
- that nothing was pushed, and whether the package's `Version` in `newPackage` should be bumped
  (Macaulay2 packages bump it when behavior changes).

Then ask whether to push the branch or open a pull request.
