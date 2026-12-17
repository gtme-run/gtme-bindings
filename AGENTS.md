# Agent Instructions

Before creating, editing, or reviewing any binding in this repository:

1. Read [CONTRIBUTING.md](CONTRIBUTING.md) and follow every convention there (canonical fields, transforms, cache-skip hygiene, role rules, error verdicts, and fixture expectations).
2. Run `gtme help --bindings` for the authoritative binding JSON Schema and worked example.
3. Verify every changed binding before finishing:
   ```sh
   GTME_ADAPTER_PATH=$PWD gtme adapters verify <id>
   ```
4. Never hand-edit `index.json`'s derived fields (`vendor`, `role`, `entity_type`, `needs`, `provides`, `credentials`, `sha256`). Commit the binding, then run `scripts/index.py --pin <id>` to compile them and pin the entry to that commit, and commit `index.json` separately. Only `description`, `tier` and `since` are written by hand. `scripts/index.py --check` is what CI runs.
5. Never put real personal data in fixtures.
