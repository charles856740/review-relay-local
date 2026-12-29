# Security and trust boundaries

Review Relay Local is a single-user local coordination aid. It is not an authentication system or distributed task scheduler, does not verify real AI authorship, and never invokes models or network services. Do not use it to approve production changes or store secrets or personal data.

Use an owner-controlled local directory with verified filesystem permissions. Do not run inside an untrusted repository, share the ledger, or give other processes direct write access. Symlink rejection is a guardrail, not a sandbox. Concurrent writers must use the same ledger path and this program; alias paths, noncooperating processes, network directories and external edits are out of scope.

Report security problems with only minimal synthetic data. If a private vulnerability contact is not available, avoid posting exploit details publicly. No live third-party testing is authorized by this project.
