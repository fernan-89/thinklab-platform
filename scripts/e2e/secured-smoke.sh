#!/usr/bin/env bash
# Live proof of the platform with the token security ON (kit JwtVerifier, party-authentication ADR-020/021/024, identity-federation ADR-035,
# gateway ADR-022). It also covers who may administer users and identity providers. Every credential is real: a service token
# from the bootstrap client creates the first organisation and users, who then sign in; nothing is hand-crafted but the tokens meant to be refused.
#
# Needs the stack up and the services of docker-compose.secured.yml recreated with it (the header of that file has the command), and the same secret here:
#   THINKLAB_BOOTSTRAP_SECRET=<the value given to compose> scripts/e2e/secured-smoke.sh
# Everything goes through the gateway, as a real client would, except the two paths the gateway denies by design and the checks that name a service.
set -uo pipefail
gateway="${GATEWAY_URL:-http://localhost:8088}"
issuer="${AUTH_URL:-http://localhost:8082}/party-authentication/v1"
federation_direct="${FEDERATION_URL:-http://localhost:8097}/identity-federation/v1"
bootstrap_secret="${THINKLAB_BOOTSTRAP_SECRET:?set THINKLAB_BOOTSTRAP_SECRET to the value the stack was started with}"
auth="$gateway/party-authentication/v1"
orgs="$gateway/party-reference-data-directory/v1"
assets="$gateway/it-asset-registry/v1"
windows="$gateway/it-operation-window/v1"
incidents="$gateway/it-incident-management/v1"
catalog_direct="${CATALOG_URL:-http://localhost:8093}/ci-type-catalog/v1"
hash_direct="${HASH_URL:-http://localhost:8080}/hash-token-registry/v1"
federation="$gateway/identity-federation/v1"
ledger="$gateway/compliance-audit-ledger/v1"
ledger_direct="${LEDGER_URL:-http://localhost:8094}/compliance-audit-ledger/v1"
gated="${GATED_URL:-http://localhost:8188}"
billing="$gated/subscription-billing/v1"
password='A-genuinely-long-passphrase-1'
checks=0
failed=0
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# An answer that is not JSON, or lacks the field, reads as empty: the check that follows fails and says so.
json() { python3 -c "import json,sys; print(json.load(sys.stdin)$1)" 2>/dev/null; }
uuid() { python3 -c 'import uuid; print(uuid.uuid4())'; }
in_hours() { python3 -c "import datetime as d; print((d.datetime.now(d.timezone.utc)+d.timedelta(hours=$1)).strftime('%Y-%m-%dT%H:%M:%SZ'))"; }
role_in() { python3 -c "
import base64,json,sys
p=sys.argv[1].split('.')[1]; p+='='*(-len(p)%4)
print(json.loads(base64.urlsafe_b64decode(p))['role'])" "$1" 2>/dev/null; }

# req METHOD URL [BODY] [HEADER...] -> sets status and body; never exits on a non-2xx.
req() {
  local method=$1 url=$2 data=${3:-}; shift 3 || shift $#
  local args=(-sS --max-time 20 -X "$method" -o "$tmp/body" -w '%{http_code}')
  for h in "$@"; do args+=(-H "$h"); done
  [[ -n "$data" ]] && args+=(-H 'Content-Type: application/json' -d "$data")
  : > "$tmp/body"
  status=$(curl "${args[@]}" "$url")
  body=$(cat "$tmp/body")
}

check_status() {
  local name=$1 expected=$2
  checks=$((checks + 1))
  if [[ "$status" == "$expected" ]]; then echo "PASS  $name"; else failed=$((failed + 1)); echo "FAIL  $name -> expected $expected, got $status: $(cut -c1-400 <<<"$body")"; fi
}

check_equal() {
  local name=$1 expected=$2 actual=$3
  checks=$((checks + 1))
  if [[ "$actual" == "$expected" ]]; then echo "PASS  $name"; else failed=$((failed + 1)); echo "FAIL  $name -> expected [$expected], got [$actual]"; fi
}

# A refusal must come from the rule under test, not from another 403 (the kit answers ERR-AUTH-00403 for a method the role may not use).
check_refused() { check_equal "$1" "403 $2" "$status $(json "['error_code']" <<<"$body")"; }

check_refused_token() { check_equal "$1" '401 ERR-AUTH-00401' "$status $(json "['error_code']" <<<"$body")"; }

bearer() { echo "Authorization: Bearer $1"; }
service_token() { status=$(curl -sS --max-time 20 -o "$tmp/body" -w '%{http_code}' --data-urlencode "client_id=$1" --data-urlencode "client_secret=$2" "$issuer/token/service"); body=$(cat "$tmp/body"); }

echo '== 1. The edge'
req GET "$orgs/retrieve"
check_status 'no token is a 401' 401
req GET "$orgs/retrieve" '' "$(bearer not.a.valid.jwt)"
check_status 'a malformed token is a 401' 401
req GET "$gateway/health/liveness"
check_status 'health is public' 200
req GET "$auth/.well-known/jwks.json"
check_status 'the public keys are public' 200
req GET "$auth/token/service"
check_status 'the service token path does not exist at the gateway (404)' 404
req GET "$auth/session/revoked"
check_status 'nor does the revoked sessions feed (404)' 404
service_token no-such-client x
check_status 'on the issuer itself, an unknown client is a 401' 401

echo '== 2. A service token creates the first organisation and its users'
service_token bootstrap "$bootstrap_secret"
check_status 'the bootstrap client gets a token' 200
service=$(json "['accessToken']" <<<"$body")
tax_id=$(printf '%014d' $(( (RANDOM << 30 | RANDOM << 15 | RANDOM) % 100000000000000 )))
req POST "$orgs/initiate" "{\"corporateName\":\"Secure Corp\",\"tradeName\":\"Secure\",\"taxIdentifier\":\"$tax_id\",\"billing\":{\"billingEmail\":\"b@secure.example\",\"currency\":\"USD\",\"taxRegime\":\"SIMPLES\"}}" "$(bearer "$service")"
check_status 'organisation created' 201
org_id=$(json "['id']" <<<"$body")
tenant="X-Tenant-Id: $org_id"

sign_in() { req POST "$auth/session/initiate" "{\"organisationId\":\"$org_id\",\"email\":\"$1\",\"password\":\"$password\"}"; }

# new_user ROLE -> sets user_id, user_email, access and refresh
new_user() {
  user_email="${1,,}.$(uuid | cut -c1-8)@secure.example"
  req POST "$auth/initiate" "{\"fullName\":\"Test $1\",\"email\":\"$user_email\",\"role\":\"$1\"}" "$(bearer "$service")" "$tenant"
  check_status "$1 created by the service" 201
  user_id=$(json "['id']" <<<"$body")
  req PUT "$auth/$user_id/control/activate" '' "$(bearer "$service")" "$tenant"
  check_status "$1 activated by the service" 204
  req PUT "$auth/$user_id/credential/update" "{\"password\":\"$password\"}" "$(bearer "$service")" "$tenant"
  check_status "$1 gets a password" 204
  sign_in "$user_email"
  check_status "$1 signs in" 200
  access=$(json "['accessToken']" <<<"$body"); refresh=$(json "['refreshToken']" <<<"$body")
  check_equal "the token of the $1 says $1" "$1" "$(role_in "$access")"
}
new_user ADMIN;     admin_id=$user_id; admin=$access
new_user VIEWER;    viewer_id=$user_id; viewer=$access
new_user OPERATOR;  operator_id=$user_id; operator_email=$user_email; operator=$access; operator_refresh=$refresh
new_user REQUESTER; requester_id=$user_id; requester_email=$user_email; requester=$access

echo '== 3. Tenant, executor and role are what the token says'
req GET "$assets/retrieve" '' "$(bearer "$admin")"
check_status 'the token alone is enough' 200
req GET "$assets/retrieve" '' "$(bearer "$admin")" "X-Tenant-Id: $(uuid)"
check_status 'a tenant header that is not the one of the token is a 403' 403
req POST "$assets/initiate" "{\"name\":\"srv-01\",\"category\":\"SERVER\",\"serialNumber\":\"SN-$(uuid | cut -c1-8)\"}" "$(bearer "$admin")"
check_status 'the administrator creates an asset' 201
asset_id=$(json "['id']" <<<"$body")
req GET "$assets/retrieve" '' "$(bearer "$viewer")"
check_status 'a viewer reads' 200
req POST "$assets/initiate" '{"name":"x","category":"SERVER","serialNumber":"SN-VIEW"}' "$(bearer "$viewer")"
check_status 'a viewer does not write (403)' 403

echo '== 4. Only an administrator or a service administers users (party-authentication ADR-024)'
a_user() { echo "{\"fullName\":\"Someone\",\"email\":\"someone.$(uuid | cut -c1-8)@secure.example\",\"role\":\"VIEWER\"}"; }
req POST "$auth/initiate" "$(a_user)" "$(bearer "$operator")"
check_refused 'an operator does not create users' ERR-USR-00403
req POST "$auth/initiate" "$(a_user)" "$(bearer "$requester")"
check_refused 'a requester does not create users' ERR-AUTH-00403
req PUT "$auth/$operator_id/update" '{"fullName":"Test OPERATOR","role":"ADMIN"}' "$(bearer "$operator")"
check_refused 'an operator does not change a role, their own included' ERR-USR-00403
req PUT "$auth/$operator_id/update" '{"fullName":"Test OPERATOR","role":"ADMIN"}' "$(bearer "$operator")" 'X-Role: ADMIN'
check_refused 'a role header sent by the client counts for nothing' ERR-USR-00403
for action in suspend activate deactivate; do
  req PUT "$auth/$viewer_id/control/$action" '' "$(bearer "$operator")"
  check_refused "an operator does not $action users" ERR-USR-00403
done
req PUT "$auth/$viewer_id/credential/update" '{"password":"another-long-passphrase-2"}' "$(bearer "$operator")"
check_refused 'an operator does not change the password of someone else' ERR-USR-00403
req GET "$auth/$viewer_id/retrieve" '' "$(bearer "$admin")"
check_equal 'the refused calls changed nothing' ACTIVE "$(json "['status']" <<<"$body")"
req POST "$auth/initiate" "$(a_user)" "$(bearer "$admin")"
check_status 'an administrator creates a user' 201
someone=$(json "['id']" <<<"$body")
req PUT "$auth/$someone/update" '{"fullName":"Someone Else","role":"OPERATOR"}' "$(bearer "$admin")"
check_status 'an administrator changes the role' 204
req PUT "$auth/$someone/control/activate" '' "$(bearer "$admin")"
check_status 'an administrator activates' 204
req PUT "$auth/$someone/control/suspend" '' "$(bearer "$admin")"
check_status 'an administrator suspends' 204
req GET "$auth/$someone/retrieve" '' "$(bearer "$admin")"
check_equal 'the user is what the administrator decided' 'OPERATOR SUSPENDED' "$(json "['role']" <<<"$body") $(json "['status']" <<<"$body")"

echo '== 5. Only an administrator manages identity providers and links (identity-federation ADR-035)'
provider='{"issuer":"https://login.example.com","clientId":"thinklab","clientSecretRef":"OIDC_SECRET","autoProvision":false}'
for caller in operator service; do
  req POST "$federation/initiate" "$provider" "$(bearer "${!caller}")" "$tenant"
  check_refused "the $caller does not register a provider" ERR-FED-00403
done
req POST "$federation/initiate" "$provider" "$(bearer "$requester")" "$tenant"
check_refused 'a requester does not reach the providers' ERR-AUTH-00403
req GET "$federation/retrieve" '' "$(bearer "$viewer")"
check_refused 'a viewer does not read the provider' ERR-FED-00403
req GET "$federation_direct/link/retrieve" '' "$(bearer "$operator")" 'X-Role: ADMIN'
check_refused 'on the service itself, a role header sent by the client counts for nothing' ERR-FED-00403
req GET "$federation_direct/retrieve" '' "$tenant"
check_status 'on the service itself, no token is a 401' 401
req POST "$federation/initiate" "$provider" "$(bearer "$admin")"
check_status 'the administrator registers the provider' 201
provider_id=$(json "['id']" <<<"$body")
req PUT "$federation/$provider_id/control/enable" '' "$(bearer "$admin")"
check_status 'the administrator enables it' 204
req POST "$federation/link/initiate" "{\"userId\":\"$operator_id\",\"subject\":\"subject-1\"}" "$(bearer "$operator")"
check_refused 'an operator does not link an identity' ERR-FED-00403
req POST "$federation/link/initiate" "{\"userId\":\"$operator_id\",\"subject\":\"subject-1\"}" "$(bearer "$admin")"
check_status 'the administrator links an identity' 201
link_id=$(json "['id']" <<<"$body")
req PUT "$federation/link/$link_id/control/revoke" '' "$(bearer "$operator")"
check_refused 'an operator does not revoke a link' ERR-FED-00403
req PUT "$federation/link/$link_id/control/revoke" '' "$(bearer "$admin")"
check_status 'the administrator revokes it' 204
req GET "$federation/login/initiate?organisationId=$(uuid)"
check_status 'the sign-in route needs no token (404: that organisation has no provider)' 404

echo '== 6. Refresh rotation, and reuse as theft'
req POST "$auth/session/refresh" "{\"refreshToken\":\"$operator_refresh\"}"
check_status 'a refresh token buys a new pair' 200
rotated=$(json "['refreshToken']" <<<"$body")
check_equal 'the new token still says OPERATOR' OPERATOR "$(role_in "$(json "['accessToken']" <<<"$body")")"
check_equal 'the refresh token rotated' yes "$([[ -n "$rotated" && "$rotated" != "$operator_refresh" ]] && echo yes || echo no)"
req POST "$auth/session/refresh" "{\"refreshToken\":\"$operator_refresh\"}"
check_status 'the old refresh token is refused' 401
req GET "$issuer/$operator_id/retrieve" '' "$(bearer "$operator")"
check_status 'its reuse revoked the session: the issuer refuses the access token at once' 401
req POST "$auth/session/refresh" "{\"refreshToken\":\"$rotated\"}"
check_status 'and the rotated refresh token too' 401

echo '== 7. Logout, alone and forced'
req POST "$auth/session/revoke" '{"refreshToken":"not-a-real-token"}'
check_status 'a logout with an unknown token says nothing (204)' 204
sign_in "$requester_email"
leaving=$(json "['refreshToken']" <<<"$body")
req POST "$auth/session/revoke" "{\"refreshToken\":\"$leaving\"}"
check_status 'a logout ends the session (204)' 204
req POST "$auth/session/refresh" "{\"refreshToken\":\"$leaving\"}"
check_status 'its refresh token buys nothing any more' 401
req GET "$issuer/session/revoked"
check_status 'the other services read the revoked sessions on the issuer itself' 200
req PUT "$auth/$admin_id/session/control/revoke" '' "$(bearer "$requester")"
check_refused 'a requester does not sign someone else out' ERR-USR-00403
req PUT "$auth/$viewer_id/session/control/revoke" '' "$(bearer "$admin")"
check_status 'the administrator signs the viewer out everywhere' 204
# The other services learn of it on their next poll of the issuer (15 seconds by default).
deadline=$((SECONDS + 45))
while req GET "$assets/retrieve" '' "$(bearer "$viewer")"; [[ "$status" != 401 ]] && ((SECONDS < deadline)); do sleep 2; done
check_status 'the other services refuse the revoked session after their next poll' 401

echo '== 8. Overriding a change freeze needs an administrator (operation-window ADR-021)'
window() { echo "{\"title\":\"$1\",\"windowType\":\"$2\",\"targetAssetIds\":[\"$asset_id\"],\"startAt\":\"$(in_hours "$3")\",\"endAt\":\"$(in_hours "$4")\"$5}"; }
override=',"changeFreezeOverrideJustification":"P1 outage, ECAB approved"'
sign_in "$operator_email"
check_status 'the operator signs in again' 200
operator=$(json "['accessToken']" <<<"$body")
req POST "$windows/initiate" "$(window 'Secured freeze' CHANGE_FREEZE 40 44 '')" "$(bearer "$admin")"
check_status 'the administrator creates a freeze' 201
req POST "$windows/initiate" "$(window 'Emergency fix' DEPLOYMENT 41 42 '')" "$(bearer "$admin")"
check_status 'a deployment over the freeze is a 409' 409
req POST "$windows/initiate" "$(window 'Emergency fix' DEPLOYMENT 41 42 "$override")" "$(bearer "$operator")"
check_status 'an operator does not override it (403)' 403
req POST "$windows/initiate" "$(window 'Emergency fix' DEPLOYMENT 41 42 "$override")" "$(bearer "$admin")"
check_status 'an administrator does (201)' 201

echo '== 9. A service answers another one only with a token (kit ADR-010)'
# Every creation above already went through the hash token registry, and every asset through the CI type catalog, both of them secured.
req POST "$hash_direct/initiate" '{}' "$tenant" 'X-Executor: someone'
check_refused_token 'the hash token registry refuses a call without a token'
req GET "$catalog_direct/retrieve" '' "$tenant"
check_refused_token 'so does the CI type catalog'
req POST "$assets/initiate" "{\"name\":\"srv-02\",\"category\":\"SERVER\",\"serialNumber\":\"SN-$(uuid | cut -c1-8)\"}" "$(bearer "$operator")"
check_status 'an asset is created all the same: its registry presents a token of its own to both' 201

echo '== 10. A requester reaches their own tickets, and nothing that is not listed (kit ADR-011)'
incident='{"title":"My laptop will not boot","description":"Black screen","impact":"LOW","urgency":"MEDIUM"}'
req POST "$incidents/initiate" "$incident" "$(bearer "$requester")"
check_status 'a requester files an incident' 201
incident_id=$(json "['id']" <<<"$body")
req GET "$incidents/$incident_id/retrieve" '' "$(bearer "$requester")"
check_status 'and reads it' 200
req POST "$incidents/$incident_id/comment/initiate" '{"text":"It also beeps twice"}' "$(bearer "$requester")"
check_status 'and comments on it' 201
req PUT "$incidents/$incident_id/control/acknowledge" '' "$(bearer "$requester")"
check_refused 'a requester does not acknowledge it' ERR-AUTH-00403
req GET "$assets/retrieve" '' "$(bearer "$requester")"
check_refused 'nor lists the assets' ERR-AUTH-00403
req GET "$windows/retrieve" '' "$(bearer "$requester")"
check_refused 'nor the operation windows' ERR-AUTH-00403
req PUT "$incidents/$incident_id/control/acknowledge" '' "$(bearer "$operator")"
check_status 'an operator acknowledges it' 204
req PUT "$auth/$operator_id/credential/update" "{\"password\":\"$password\"}" "$(bearer "$requester")"
check_refused "a requester does not change someone else's password" ERR-USR-00403
req PUT "$auth/$requester_id/credential/update" "{\"password\":\"$password-2\"}" "$(bearer "$requester")"
check_status 'but changes their own' 204
password="$password-2" sign_in "$requester_email"
check_status 'and signs in with it' 200

echo '== 11. One format for every error (kit ADR-007)'
req GET "$assets/there-is-nothing-here" '' "$(bearer "$admin")"
check_equal 'an address that does not exist has a code and a trace' '404 ERR-HTTP-00404 True' "$status $(json "['error_code']" <<<"$body") $(json "['trace_id'] != ''" <<<"$body")"

echo '== 12. The gateway says who it is on its own calls, to the ledger and to billing (gateway ADR-028)'
req GET "$ledger_direct/retrieve" '' "$tenant"
check_refused_token 'the ledger refuses a call without a token'
# What the administrator did in section 3 and what the operator was refused in section 4; the gateway records after it answers.
recorded() { python3 -c "
import json,sys
actor,action,detail = sys.argv[1:]
print(any((e['actor'],e['action'],e['detail']) == (actor,action,detail) for e in json.load(sys.stdin)))" "$@" <<<"$body" 2>/dev/null; }
deadline=$((SECONDS + 15))
while req GET "$ledger/retrieve?limit=200" '' "$(bearer "$admin")"
      [[ "$(recorded "$admin_id" 'POST /it-asset-registry/v1/initiate' status=201)" != True ]] && ((SECONDS < deadline)); do sleep 1; done
check_status 'the administrator reads the ledger' 200
check_equal 'what the administrator did is on it' True "$(recorded "$admin_id" 'POST /it-asset-registry/v1/initiate' status=201)"
check_equal 'and what the operator was refused' True "$(recorded "$operator_id" 'POST /party-authentication/v1/initiate' status=403)"
req GET "$ledger/integrity-check/evaluate" '' "$(bearer "$admin")"
check_equal 'the chain is valid' True "$(json "['valid']" <<<"$body")"
plan="SEC$(date +%s%3N)"
req POST "$billing/plan/initiate" "{\"code\":\"$plan\",\"name\":\"No audit\",\"entitlements\":{\"discovery\":1,\"audit\":0,\"sso\":1}}" "$(bearer "$service")"
check_status 'a plan without the audit feature is drafted' 201
req PUT "$billing/plan/$(json "['id']" <<<"$body")/control/activate" '' "$(bearer "$service")"
check_status 'and activated' 204
req POST "$billing/initiate" "{\"planCode\":\"$plan\"}" "$(bearer "$service")" "$tenant"
check_status 'the organisation subscribes to it' 201
req PUT "$billing/$(json "['id']" <<<"$body")/control/activate" '' "$(bearer "$service")" "$tenant"
check_status 'and the subscription is active' 204
sleep 2   # let a cached "no subscription" answer expire
req GET "$gated/compliance-audit-ledger/v1/retrieve" '' "$(bearer "$admin")"
check_refused 'the gateway that enforces plans refuses the ledger: billing answered it' ERR-GTW-00403
req GET "$gated/it-asset-registry/v1/retrieve" '' "$(bearer "$admin")"
check_status 'and lets through what no plan limits' 200

echo '== 13. The rate limit (docker-compose.secured.yml sets a burst of 5)'
limited=$(seq 60 | xargs -P 30 -I{} curl -s --max-time 20 -o /dev/null -w '%{http_code}\n' -H "$(bearer "$admin")" "$assets/retrieve" | grep -c '^429$')
check_equal 'thirty calls at a time are limited' yes "$( ((limited > 0)) && echo yes || echo no)"

echo "Secured smoke: $checks checks, $failed failed"
((failed == 0))
