# Agent Instructions

Before creating, editing, or reviewing any binding in this repository:

1. Read [CONTRIBUTING.md](CONTRIBUTING.md) and follow every convention there (canonical fields, transforms, cache-skip hygiene, role rules, error verdicts, and fixture expectations).
2. Run `gtme help --bindings` for the authoritative binding JSON Schema and worked example.
3. Verify every changed binding before finishing:
   ```sh
   GTME_ADAPTER_PATH=$PWD gtme adapters verify <id>
   scripts/hash.sh <dir>
   ```
4. Ensure `index.json` (`provides`, `credentials`, `sha256`) matches each modified `binding.yaml` and its directory hash.
5. Never put real personal data in fixtures.
