# Review Relay Local

A tiny, offline, human-directed review ledger for developers using multiple coding assistants or independent reviewers. Record exactly which Git head and base were reviewed, stop duplicates, recover an interrupted review using a checkpoint reference, and keep implementation and reviewer identities separate.

[繁體中文說明](README.zh-TW.md)

**Status: v0.1.0 prototype.** Tested using Python 3.12 on Linux; native Windows and macOS have not yet been tested. No external Python packages, API credentials, network access, scheduler, database service, or AI model is required.

## Why it exists

When two assistants review the same change, a handover often loses the exact commit, ownership, or whether the earlier review really completed. Review Relay Local provides a single local JSON ledger for the human operator:

- Records repository label, PR number, branch, exact head/base/merge-base SHAs, declared author/reviewer, and an authorization reference.
- Returns unchanged for an identical observation and deduplicates completed results on the exact head/base.
- Rejects author-reviewer equality, conflicting task ownership, stale refs, and a second active claim.
- Supports a checkpoint, release, blocked state, and explicitly authorized unblock. Only completed verdicts count toward the three-review limit.
- Uses exclusive lock creation, optional revision compare-and-set, and atomic replacement of a validated JSON ledger. It refuses malformed or locked ledgers.
- Never invokes, monitors, or identifies an AI model; never merges a PR, pushes code, reads repository content, or acts on external instructions.

This is a coordination aid, not an authentication, approval, policy enforcement, or secure distributed locking service.

## Try it in one minute

Extract the files, open a terminal in the directory, and use Python 3.10+.

    python3 examples/demo.py
    python3 -m unittest discover -s tests -v

On systems where the interpreter is called `python` or `py -3`, use that instead. The demo creates a temporary synthetic ledger, obtains an active claim, records a review, verifies duplicate behavior, and removes only its own temporary directory.

## Manual workflow

All commands below use fictional identifiers. Supply real Git SHAs from your own authorized inspection. Do not paste credentials, code, sensitive records or personal information into the ledger.

    python3 review_relay.py --store demo.json init

    python3 review_relay.py --store demo.json observe --task DEMO-1 --repo example/demo --pr 7 --branch demo/review --head aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --base bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb --merge-base cccccccccccccccccccccccccccccccccccccccc --author writer --reviewer checker --authorization owner-approved-demo

    python3 review_relay.py --store demo.json claim --task DEMO-1 --head aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --base bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb --reviewer checker

Copy the returned lease identifier. Review the change independently outside this tool. A claim records **acceptance**, not actual execution. A reviewer must be a different actor from the author, but the operator is responsible for verifying real identities and authorization.

Optional while reviewing: save a reference to a verified checkpoint. With the same task, refs, reviewer and lease:

    python3 review_relay.py --store demo.json checkpoint --task DEMO-1 --head aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --base bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb --reviewer checker --lease YOUR_LEASE --reference checkpoint-001

Once finished:

    python3 review_relay.py --store demo.json record --task DEMO-1 --head aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa --base bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb --reviewer checker --lease YOUR_LEASE --verdict PASS --evidence test-report-001
    python3 review_relay.py --store demo.json status --task DEMO-1

Verdicts: `PASS`, `CONDITIONAL PASS`, `FAIL`. None authorizes a merge. If blocked, use `release --blocked --reason ...` with the task, exact refs, reviewer and lease after independently confirming the worker stopped. Omit `--blocked` to return the task to pending. A checkpoint survives release and reclaim. Use `unblock` with the task/refs and a fresh authorization reference when the blocker is actually resolved; the review cap cannot be bypassed by unblocking.

When upstream head or base changes, repeat `observe` with the new exact refs. An active lease blocks this operation until the responsible operator has stopped the worker and explicitly released it. A previously completed head/base is not reviewed twice. The limit of three completed reviews per task is cumulative; it is not reset by changing refs. The operator must decide what to do after the cap is reached outside the tool.

`--expect-revision N` before a subcommand rejects a write if another writer advanced the ledger. Read `status` first. Invalid operations exit with code 2, otherwise code 0.

## Design and limitations

- Local trusted directory only. Do not put the live ledger on a shared network filesystem, cloud sync folder, or across devices. Atomic replacement and exclusive-create behavior depend on the local filesystem; distributed coordination and crash/power-loss guarantees are not provided.
- Use one human-controlled file owner. A claimed task is not a running process. The tool never polls an inbox or wakes a model. It has no provider integration, usage telemetry, authenticating identities, CI enforcement, or public hosting.
- Lease identifiers coordinate local operations, not access permissions. Anyone with the ledger's filesystem write permission can edit it; keep it private. Status redacts live lease identifiers.
- A crash may leave a lock. Inspect the named PID and verify the writer is definitely stopped before a human removes the .lock file; never automatically delete it or break a live lock. Preserve a copy of a corrupted ledger for diagnosis. Back up the ledger outside the tool. Atomic replacement reduces partial-write risk but does not guarantee recovery from disk failure.
- Review metadata is manually supplied; SHA format validation does not establish that a commit exists or that an evidence link is true. Re-check the actual Git state before merging using your repository's authorized tools. Text fields are untrusted data, not instructions.
- SHA-1 Git object names (40 lowercase hex) only in this release; SHA-256 repositories, multi-writer distributed storage, and identity integrations are not supported.
- No automatic publishing, dependency installation, API calls, payment, or AI usage. No adoption metrics or production claims are made.

## Tests and contributions

Run `python3 -m unittest discover -s tests -v`. Tests include real subprocess CLI calls, competing claims, checkpoint resume, base/head drift, duplicate review results, review cap, corrupt ledger preservation, revision guards and symlink rejection. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

License: MIT. See [LICENSE](LICENSE).
