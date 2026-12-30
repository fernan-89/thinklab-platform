# ADR-002: the rules every service shares are checked by one suite

## Status
Accepted (2026-12-30).

## Context
Each of the 36 services has its own Postman suite. A third of their requests (688 of 2,157) checked the same rules in every service: another
organisation finds nothing, an id nobody has is a 404, a header that is missing is a 400, nothing is deleted. They were copied by hand, so a rule
reached the routes that somebody remembered: of the 301 routes that take the id of an item, the suites called 106 as another organisation.

## Decision
1. `scripts/e2e/common-suite.mjs` checks those rules, on every route that the suite of the service gets accepted. It reads what newman sent in that
   suite and repeats each accepted request with one thing wrong, which has to be refused for that reason.
2. There is no second description of the services to keep. A route that enters the suite of its service enters the common one.
3. A route that the service publishes in its OpenAPI document and that its suite never gets accepted fails the run, unless
   `scripts/e2e/common-suite.json` says why. So does a route that answers without an organisation.
4. An exception has a reason, and says what the service answers instead when that can be checked, so it cannot outlive its reason.
5. Every refusal of a run, in the suite of a service and in the common one, has to be a problem document as the kit writes it: JSON, the status of
   the answer, an `error_code` that ends in it, and `type`, `title`, `detail`, `instance`, `timestamp` and `trace_id`. The runner checks it, so a
   suite that only looks at the status is covered too.
6. The suites of the services keep what is their own: the life of their items, their validations and their conflicts.

## The rules
| Rule | On | Answer |
|---|---|---|
| `other-organisation` | every route with an id; every list | 404; 200 or 404 with no id of ours in it |
| `unknown-id`, `malformed-id` | each id of the address | 404 of the item, not of the address; 400 |
| `no-organisation`, `malformed-organisation` | every route | 400 |
| `no-executor` | every write that says who is asking | 400 |
| `requester` | every route of the services of the staff (`staffOnly`) | 403 |
| `no-delete` | each kind of item | 404 or 405 |
| `promises-limits` | `promises/retrieve` (ADR-001) | 400 |
| `health`, `liveness`, `readiness`, `metrics`, `documentation` | every service | 200 |

## Consequences
- A service that breaks a shared rule fails the platform's e2e, not its own CI: the rules need the services running.
- Whoever opens the suite of one service in Postman does not see these rules there. The suite that was generated for it is in the reports of the
  run (`.e2e/reports/<repository>.common.json`) and opens in Postman.
- It only runs in bash, like the smokes. `run-e2e.ps1` runs the suites of the services without it.
- What a requester reaches with the token security on is the job of `secured-smoke.sh`: here the role is the `X-Role` header.
