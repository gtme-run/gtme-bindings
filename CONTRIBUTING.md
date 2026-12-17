# Contributing Bindings

Use `gtme help --bindings` for the binding JSON Schema, discovery path, and a worked example. `gtme adapters verify` enforces schema validity and offline fixtures; this guide covers the conventions, design decisions, and footguns CI cannot catch.

---

## 1. Canonical fields & transforms

Map vendor responses onto gtme's canonical field names first (`email`, `first_name`, `last_name`, `full_name`, `title`, `linkedin_url`, `location`, `company_name`, `company_domain`, `company_website`, `company_linkedin_url`, `company_employees`, `company_industry`, etc.). Put vendor-specific fields under `<vendor>.*`.

Apply gtme's built-in transforms whenever they fit:

| Field / shape | Transform | Notes |
| --- | --- | --- |
| Email address | `transform: email` | Normalizes address casing/shape. |
| Person LinkedIn URL | `transform: linkedin` | Classify-and-route rule (SPEC §4). Strips tracking params and routes to `linkedin_url`, `linkedin_internal_url`, or `linkedin_sales_nav_url` — **declare all routed fields in `provides`** so `additionalProperties: false` does not reject them, and raw tracking URLs do not drop billed records. |
| Company LinkedIn URL | `transform: linkedin_url` | Normalizes trailing slashes and canonical URL form. |
| Company domain | `transform: domain` | Derive `company_domain` whenever the API returns a domain **or** website URL (e.g. `paths: [primary_domain, website_url]` or `path: website`). |
| Enum-like status / verdict | `transform: lower` | Ensures consistent lowercase values for downstream SQL filters. |

Also:
- Use `absent: [...]` for vendor sentinel values that mean "no data" (e.g. `0` for unknown employee count).
- Use `skip_if_input: true` on enrich fields the incoming record may already carry (such as `company_name` or `linkedin_url`) so enrichment does not overwrite higher-quality input values.

---

## 2. `provides` & cache-skip hygiene

- Always set `additionalProperties: false`.
- Extract fields useful for joining, filtering, scoring, or composing; skip UI/transport noise (redundant cover image sizes, opaque internal URNs, pagination envelopes).
- **Avoid cache-skip collisions:** gtme skips a step when all of its `provides` fields are already fresh on the record. Never reuse an upstream canonical field when a step does independent verification or re-scoring (for example, `neverbounce/verify` provides `neverbounce.result`, not `email_status`, because `apollo/enrich` already provides `email_status`).
- **Optional fields in `provides` are fine:** A field the API sometimes omits does not cost a re-call. When a provided field is missing, gtme still cache-skips the step if this adapter already answered for the record within its freshness window.
- **Verify against live responses:** Vendor OpenAPI specs frequently drift from live payloads (numbers documented as strings, strings documented as booleans). Test against at least one live response when possible, and widen types (e.g. `[integer, string]`) or use `paths:` fallbacks where docs disagree with reality.

---

## 3. Config design (maximum flexibility, minimal narrowing)

- Expose all documented endpoint filters as optional `config_schema` properties; do not hardcode personal preferences or drop valid vendor filters.
- **Exceptions:**
  - Omit filters that conflict with a `traverse`'s parent binding (see §4).
  - Never hardcode workspace- or portal-specific custom fields — a registry binding must work against any account.
- Only list fields in `required` when the API requires them or as a spend guardrail (`limit` on paid/large searches).
- **Opt-in flags:** Leave `default` unset on optional query/header flags so an omitted config key omits the parameter/header on the wire. Do not set `default: false` when sending `false` is unwanted; for presence-only headers (such as opt-in API headers), use `type: string` + `enum: ["true"]` with no `default`.
- Always include `base_url` with the production API host as `default` so offline fixtures can override it.

---

## 4. Role-specific guidelines

### `source`
- Must provide fields that satisfy a gtme identity tier (SPEC §4: e.g. `email`, `linkedin_url`, `company_domain`, or a name hash: `full_name` or `first_name` + `last_name`, salted with `company_domain`). A source that provides names but no `company_domain` keys those people by name alone, so same-named people anywhere become one record unless a stronger key (`email`, a public `linkedin_url`) is also provided.
- Require `limit` on paid or large endpoints to cap spend; configure explicit `pagination.termination`.
- Map `400` to `fail_run` (bad query parameters are a config error, not a per-record error).

### `traverse`
- When one API endpoint serves both standalone search and per-parent fan-out, ship **two** bindings (`role: source` and `role: traverse`) — a binding declares one `role`, and `source` cannot template `{{record.*}}` values.
- Omit config filters that conflict with the parent binding (for example, `current_companies` when pinned to `{{record.harvest.company_id}}`, or `sales_nav_url` if it overrides all other parameters).
- Document in `limit`'s description that it caps emitted children **per parent**.
- Keep shared `provides`, `extract`, and query parameters in lockstep with the sibling `source` binding.

### `enrich`
- Use `cost.per: record` (the engine records enrich cost only for `per: record`).
- Map `404` to `skip` so a missing vendor lookup does not fail the record or run.
- Set `freshness_days` appropriately and document any cache caveats (for example, when changing step config requires `cache: 0d`).
- Use `entity_type: "*"` when the endpoint is entity-agnostic.

### `deliver`
- `idempotency_scope` must name a config key holding a **stable identifier** of the destination (an ID, API slug, file path, or URL) — never a display name the owner can rename (gtme ADR-062). Where the identifier has a known shape, constrain it in `config_schema` with `pattern` and a `description` explaining where to find it.
- Prefer `needs: { dynamic: true, ... }` with `config_schema.properties.variables` and `"$variables": true` in the request body (ADR-018) so callers can map arbitrary ledger fields without hardcoding destination properties.

---

## 5. Errors, retries, and cost

- **Standard error verdicts:**
  - `401` / `403` → `fail_run` (`class: auth`)
  - `429` → `retry` (`class: rate_limit`)
  - `5xx` → `retry` (`class: provider`)
  - `404` on single-record lookup → `skip`
  - `400` on `source` → `fail_run`; `4xx` on `enrich` / `traverse` → `fail_record`
- **HTTP 200 error bodies:** If a vendor signals auth or throttle failures inside HTTP 200 JSON, document the behavior in the header comment and include a fixture case for it.
- **Cost:** Use `per: record` for `enrich` and `deliver`, `per: request` for paginated `source` and `traverse`. Expose a configurable `cost_per_*_usd` property whenever pricing varies by plan or token volume.

---

## 6. Header comment & fixtures

- **Top of `binding.yaml`:** Include a concise header comment covering: what the binding does, endpoint URL, auth mechanism, API docs URL, cost basis, and any non-obvious API or caching quirks.
- **Fixtures (`fixtures/conformance.json`):**
  - Never include real personal data — synthesize values while preserving real response shapes.
  - Cover the tricky paths the binding handles (pagination termination, internal `/in/ACw...` LinkedIn URLs, HTTP 200 error bodies, multi-job arrays).

---

## 7. Before opening a PR

1. Verify offline conformance:
   ```sh
   GTME_ADAPTER_PATH=$PWD gtme adapters verify <id>
   ```
2. Commit the binding, then compile and pin its index entry:
   ```sh
   scripts/index.py --pin <id>
   ```
   This writes the entry's derived fields (`vendor`, `role`, `entity_type`, `needs`, `provides`, `credentials`, `sha256`) from `binding.yaml` and pins `source.sha` to `HEAD`. For a new binding it adds the row; write its `description` by hand. The script needs PyYAML (`python3 -m pip install pyyaml`), or run it as `uv run scripts/index.py`. Commit `index.json` as its own commit (`index: <id> pinned at <sha>`).
3. Run `scripts/index.py --check`. CI runs the same check: it fails when a derived field drifts from its binding, or when the content at a pin does not hash to the entry's `sha256` (which `gtme adapters add` would refuse).
4. Merge with a merge commit, not squash or rebase: either one leaves the pinned commit off `main`.
