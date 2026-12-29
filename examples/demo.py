"""Run only synthetic data in a temporary directory and show the CLI output."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

SCRIPT = Path(__file__).resolve().parents[1] / "review_relay.py"
HEAD = "a" * 40
BASE = "b" * 40
MERGE_BASE = "c" * 40


def main():
    with tempfile.TemporaryDirectory(prefix="review-relay-demo-") as tmp:
        store = Path(tmp) / "demo.json"

        def run(*args):
            result = subprocess.run([sys.executable, str(SCRIPT), "--store", str(store), *args],
                                    text=True, capture_output=True, check=True)
            return json.loads(result.stdout)

        print("Init:", run("init")["status"])
        common = ["--task", "DEMO-1", "--head", HEAD, "--base", BASE]
        obs = ["observe", *common, "--repo", "example/demo", "--pr", "7",
               "--branch", "demo/review", "--merge-base", MERGE_BASE,
               "--author", "writer", "--reviewer", "checker",
               "--authorization", "synthetic-owner-decision"]
        print("Observe:", run(*obs)["status"])
        print("Repeat identical refs:", run(*obs)["status"])
        claim = run("claim", *common, "--reviewer", "checker")
        token = claim["lease"]
        print("Claim:", claim["status"])
        record = ["record", *common, "--reviewer", "checker", "--lease", token,
                  "--verdict", "PASS", "--evidence", "synthetic-test-report"]
        print("Record:", run(*record)["status"])
        print("Repeat completed result:", run(*record)["status"])
        data = run("status")
        assert data["tasks"]["DEMO-1"]["rounds_completed"] == 1
        print(json.dumps({"revision": data["revision"],
                          "rounds": data["tasks"]["DEMO-1"]["rounds_completed"],
                          "execution_evidence": data["execution_evidence"]}, indent=2))
        print("Demo only. Temporary ledger removed; no network or AI invocation.")


if __name__ == "__main__":
    main()
