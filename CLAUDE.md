# mcp-google-ads — orientation

Python FastMCP server wrapping the Google Ads API. Deployed at
`https://google-ads.mcp.pathfindermarketing.com.au/mcp`.

This file covers what is **not** obvious from reading the code. The README
covers structure.

---

## This is a fork — know what is ours

Forked from `googleads/google-ads-mcp` (the `upstream` remote is configured).
Most of `ads_mcp/` is upstream code we periodically sync.

**`ads_mcp/tools/conversions.py` is entirely Pathfinder-authored** — it does
not exist upstream. Don't expect upstream fixes for it, and don't lose it in a
merge. Check `git log upstream/main -- <path>` before assuming a file is theirs.

---

## Invariant: never set `include_in_conversions_metric` on create

`create_conversion_action` must only assign fields the caller explicitly
supplied. Assigning unset optional fields is not merely untidy — it breaks the
tool outright.

Under Google's conversion-goals model, whether an action counts toward the
"Conversions" metric is governed by `primary_for_goal` and the
customer/campaign conversion goals. `include_in_conversions_metric` is not
settable at create; sending it fails the **entire** mutate with
`IMMUTABLE_FIELD`, regardless of every other argument.

This shipped broken and stayed broken because the tool had **zero test
coverage** — it was the only module in `ads_mcp/tools/` without a test file, so
nothing caught it. `tests/tools/conversions_test.py` now guards it. Do not
weaken that test.

Reference implementation to mirror when extending: Google's official
`examples/remarketing/add_conversion_action.py` in `googleads/google-ads-python`
— it sets only `name`, `type_`, `category`, `status`,
`view_through_lookback_window_days` and `value_settings`.

## Always surface `field_path_elements` on API errors

`GoogleAdsException` messages are untargeted — "The field attempted to be
mutated is immutable." names no field. Use `_format_googleads_error()`, which
renders `error.location.field_path_elements`. Without it, diagnosing a field
error costs a full code-change-and-redeploy cycle (it did, on 2026-08-13).

Apply the same pattern to any new tool that mutates.

---

## Auth: one static identity, and its access level gates every write

The server authenticates with a **static refresh token**
(`GOOGLE_ADS_REFRESH_TOKEN`), not per-user OAuth — see `ads_mcp/utils.py`. It
does **not** act as the Claude session user.

**Never drop this when resolving an upstream sync conflict.** Upstream's
`_create_credentials()` uses a FastMCP access token or Application Default
Credentials only; our env refresh-token branch must survive every merge. On
2026-10-02 a manual sync took upstream's version, the health check stayed
green, and every caller (reporting cron, Ad Ops Sentinel, the claude.ai
connector) failed with `Your default credentials were not found` until the
droplet was reset to origin on 2026-10-05. `tests/pm_static_auth_test.py` now
runs inside `docker build`, so a resolution that drops the branch fails the
build (and `sync.sh` rolls back) instead of deploying. Upstream also ships a
`Dockerfile`: when resolving a conflict there, keep the
`RUN python -m unittest tests.pm_static_auth_test` step — dropping it removes
the guard silently. If upstream renames `_create_credentials()`, update the
test rather than deleting it (every sync rolls back until you do).

## `subscriptions/listen` is off by default — keep it that way through syncs

fastmcp >=4.2 registers the MCP 2026 `subscriptions/listen` handler by default.
Our tool catalog is static and never publishes change notifications, so
`ads_mcp/__init__.py` defaults `FASTMCP_ENABLE_SUBSCRIPTIONS_LISTEN` to `false`
(our port of upstream `f49039f`, whose `coordinator.py` wrapper targets the
GoogleProvider/audit code we don't ship — see `.fork-sync-ignore`). Set the env
var to `true` to opt back in (e.g. an older go-sdk client that 404s on
`subscriptions/listen` while loading tools).

`ads_mcp/__init__.py` is an upstream file: when resolving a conflict there, keep
the PM-Labs block. The Dockerfile runs `tests.pm_listen_default_test` next to
`pm_static_auth_test` — keep that step too.

Consequence: every write tool's success depends on the Google Ads access role
of that one identity on MCC `1062239797`. If it holds `READ_ONLY`, all reads
succeed and **all ~20 mutating tools fail** with
`PERMISSION_DENIED — The user does not have permission…`. That exact state
existed until 2026-08-13.

To check the current identity's role:

```
SELECT customer_user_access.email_address, customer_user_access.access_role
FROM customer_user_access
```
(run against the MCC; requires ADMIN to return rows)

`STANDARD` is sufficient for conversion actions and campaign management —
`ADMIN` is not required.

## Decision: no write gate

Unlike `mcp-bing-ads` — which hides every mutating tool behind
`BING_ADS_MCP_WRITE` in `src/writeGate.ts` and refuses them at call time when
unset — this server has **no gate**, on purpose. A gate would be one on/off
switch for the whole shared server, and the conversion work needs writes on, so
it would block nothing. All mutating tools are exposed unconditionally against
every client account in the MCC. Don't add a gate without a per-account design.

---

## Conversion tools (`conversions.py`, `conversion_uploads.py`)

Four tools: `create_conversion_action`, `update_conversion_action`,
`remove_conversion_action`, `upload_offline_conversions`.

- **`CREATABLE_TYPES` is an allowlist** (web page, website call, ad call,
  click-to-call, upload clicks, upload calls). The other types in Google's enum
  come from linking GA4/Firebase/app stores or are Google-reserved. The type is
  **immutable after create** — `update_conversion_action` can't change it.
- **"Primary" is `primary_for_goal`**, settable on create and update. `False`
  is a real value: check `is not None`, never truthiness.
- **Update sends only supplied fields**, with an explicit `update_mask`
  (`value_settings.*` for the nested ones). Same principle as the create
  invariant above — never assign a field the caller didn't pass.
- **Remove sets status REMOVED** (the action stays listed). Google currently
  lets `update_conversion_action(status="ENABLED")` revive a removed action
  (verified live 2026-10-01), so don't call removal permanent. A removed
  action's **name stays reserved**: creating another with the same name fails
  with "name already exists". `status` on update accepts only ENABLED (Google
  rejects HIDDEN on update for every type tried) and points at the remove tool.
- **Every write reads back** from the API and returns that state, not the
  request echoed.
- **Uploads always use partial failure** and return one result per row.
  Unknown row keys are refused (a typo'd `gclidd` would otherwise upload
  nothing silently). Out of scope by design: enhanced conversions for leads
  (hashed email/phone) and upload adjustments (restatements/retractions).
- Tag snippets are only waited for on types that return them
  (`TYPES_WITH_TAG`: web page, website call, click-to-call, upload calls — set
  from live evidence); other types return `snippets_ready: None` instead of
  burning the retry budget.
- **Click uploads are blocked by Google for our developer token** (checked live
  2026-10-01): `UploadClickConversions` answers "New integrations ... should use
  the Data Manager API ... limited to existing users" for every row. Call
  uploads still work. The fix is a Data Manager API path, which needs the API
  enabled in the Cloud project, a refresh token re-minted with the
  `https://www.googleapis.com/auth/datamanager` scope (a shared credential — it
  affects every tool), and the operating account granted access to the
  destination. **Decision 1 Oct 2026: dropped, don't chase the permission.** HubSpot already uploads our click conversions itself and no team skill uploads clicks; and granting the Google Ads scope to an analytics service account via domain-wide delegation would let it act as any employee with Ads access (delegation is not limited to info@).
- **`validate_only` lives in the request object.** The client library's
  `upload_*_conversions()` methods don't take it as a keyword; build the request
  type. Mock-based tests accepted the bad call and the tool shipped broken, so
  the upload tests use REAL v25 protobuf classes plus a signature check on the
  real client.
- **Where the conversion id/label live depends on the type.** Web page: a
  `'send_to': 'AW-…/label'` event. Website call: a `gtag('config', 'AW-…/label')`
  call. `_parse_send_to` handles both; the global site tag has the bare account
  id only, so it is not matched. Add a case there when a new type's snippet
  returns empty id/label.
- **Only send what the caller asked for — live proof:** Google rejects
  `value_settings.always_use_default_value` (even `False`) on website-call and
  ad-call types, so it is sent only when `True`. Unit tests can't catch this
  class of bug; run new types against a real account.

---

## Conversion-goal tools (`conversion_goals.py`)

Pathfinder-authored, like `conversions.py`. Three tools that flip which goals
campaigns bid on: `update_customer_conversion_goal` (account-default goals,
the "Use as account-default goal" switch), `update_campaign_conversion_goal`
(campaign-specific goals) and `set_campaign_goal_config_level` (CUSTOMER =
the campaign uses the account defaults, CAMPAIGN = its own goals).

- A goal is a `(category, origin)` pair and can't be created or removed via the
  API: Google creates it once a conversion action of that kind exists. An
  unknown pair returns NOT_FOUND.
- Resource names use the enum NAMES (`.../customerConversionGoals/SUBMIT_LEAD_FORM~WEBSITE`,
  `.../campaignConversionGoals/<campaign>~CATEGORY~ORIGIN`), so the tools
  validate the name rather than resolving to the numeric value.
- `biddable=False` is a real value and is always in the update mask.
- Which actions are primary inside a goal is still `primary_for_goal` on
  `update_conversion_action`; a primary action in a non-biddable goal is not
  bid on.

---

## Env vars

| Var | Notes |
|---|---|
| `GOOGLE_ADS_DEVELOPER_TOKEN` | Required; raises at client construction if unset |
| `GOOGLE_ADS_REFRESH_TOKEN` | With client id/secret — the static identity above |
| `GOOGLE_ADS_LOGIN_CUSTOMER_ID` | The MCC. Optional, but omit it and child-account calls fail |

---

## Runtime gotchas

- **fastmcp 3.3.1 breaking changes:** import from `fastmcp`, not
  `mcp.server.fastmcp`; `host`/`port` moved off the `FastMCP()` constructor onto
  `mcp.run()`.
- **fastmcp is pinned `>=4.2.5,<5`** (needs Python 3.11+, so `requires-python`
  is `>=3.11`). Docker builds have no lockfile and take the latest 4.x.
- **Node oauth-proxy sidecar** (port 8080) starts the Python backend on 8081 via
  `start.sh`. Both must be healthy for the MCP to answer.

---

## Tests

```bash
uv run --with "google-ads>=31.0.0" --with fastmcp --with pytest \
  python -m pytest tests/ -q --ignore=tests/smoke
```

`tests/smoke/test_token_usage.py` needs `google.genai`, which isn't in the
default dev set — it fails at **collection** and aborts the whole run, so
exclude `tests/smoke` unless you've installed it.
