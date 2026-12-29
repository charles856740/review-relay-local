# Verification report — 0.1.0

- Host: isolated Linux environment, Python 3.12.16.
- Test command: python3 -m unittest discover -s tests -v
- Result: 24/24 passed; includes real subprocess end-to-end and concurrent claim tests, exact ref/review replay, manual review cap, checkpoint resume, corrupt/locked file retention, revision guard, and symlink rejection.
- Synthetic demo: init, observe, repeat observe, claim, record, repeat record returned INITIALIZED, PENDING, UNCHANGED, ACCEPTED, REVIEW, ALREADY_REVIEWED, respectively. Exactly one completed review; revision 3.
- Python compile: passed for main, tests, and demo.
- Public package allowlist audited for known private project/account/path identifiers; none matched. All examples are fictional. Review this source before publication.
- No external network services, model invocations, package installations, production repositories, or private source files were used.
- Not tested: native Windows/macOS, network filesystems, hostile filesystem writers, sudden power loss, real GitHub integration, AI provider identity/usage. No claims of independent review or real adoption.
