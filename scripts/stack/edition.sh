#!/usr/bin/env bash
# The editions of the local stack: the services each one starts, with a heap that suits it, and a check of what that costs in memory.
#
#   scripts/stack/edition.sh <homelab|team|enterprise> up          # starts only that edition (the images must be built: scripts/stack/build.sh)
#   scripts/stack/edition.sh <edition> down                        # stops them
#   scripts/stack/edition.sh <edition> footprint                   # memory of the running containers of this project; exits 1 over the budget
#   scripts/stack/edition.sh <edition> config                      # the compose file as that edition reads it
#   scripts/stack/edition.sh <edition> services                    # the services of the set, one per line (the CI checks that each is defined in docker-compose.yml)
#
# Each edition contains the one before it:
#   homelab     sign-in, assets, discovery, health checks, capacity, incidents and alerting, the Quick Install kits and the MCP server for AI assistants, behind the gateway.
#   team        + sites, maintenance windows and hardware maintenance, change management with its approvals, the service desk (requests, problems,
#               knowledge base), the topology graph and the type catalog, notifications, and the backup, patch, DR, vendor and licence registries.
#   enterprise  everything the compose file starts: also the audit ledger and its anchor store, plans and subscriptions, consumables, single sign-on,
#               the Jira and ServiceNow connector, IPAM and cloud costs.
# The gateway of an edition has no route to a registry that the edition does not start and that the screen of what is broken or the MCP server reads: it answers
# 404, so they leave that registry out instead of saying that it does not answer. Any other service that is not started answers 502; nothing else depends on it. Environment:
#   THINKLAB_JAVA_OPTS               the JVM options of every service (default below: a 160 MiB heap for homelab, 192 MiB for team, the compose default of 256 MiB for enterprise)
#   THINKLAB_GATEWAY_JAVA_OPTS       the same for the gateway, which is not capped outside these editions (default below: 256 MiB)
#   THINKLAB_FOOTPRINT_BUDGET_MIB    what `footprint` allows in total (default per edition: 2816, 7168 and 10240 MiB, about a fifth above what was measured idle: 2.3, 5.7 and 8.4 GiB)
#   COMPOSE_FILE / COMPOSE_PROJECT_NAME   as docker compose reads them (for instance to add an override file)
set -euo pipefail
cd "$(dirname "$0")/../.."

edition="${1:-}"; command="${2:-}"

homelab=(mongo nats hash-token-registry party-reference-data-directory party-authentication it-asset-registry it-discovery it-health-monitoring
         it-capacity-registry it-incident-management it-alerting it-install-kit platform-mcp gateway)
team=("${homelab[@]}" site-reference-data-directory it-operation-window it-hardware-maintenance workflow-approval it-change-management it-service-request
      it-problem-management it-knowledge-base it-topology-graph ci-type-catalog notification-dispatch it-backup-registry it-patch-registry it-dr-registry
      it-vendor-registry it-license-registry)
enterprise=("${team[@]}" compliance-audit-ledger anchor-store subscription-billing consumable-inventory identity-federation it-external-ticketing it-ipam it-cloud-cost it-cloud-inventory it-procurement)

case "$edition" in
  homelab) services=("${homelab[@]}"); heap="-Xmx160m"; budget_default=2816 ;;
  team) services=("${team[@]}"); heap="-Xmx192m"; budget_default=7168 ;;
  enterprise) services=("${enterprise[@]}"); heap="-Xmx256m"; budget_default=10240 ;;
  *) echo "usage: $0 <homelab|team|enterprise> up|down|footprint|config|services" >&2; exit 2 ;;
esac
export THINKLAB_JAVA_OPTS="${THINKLAB_JAVA_OPTS:-$heap -Xss512k -XX:+UseSerialGC -XX:TieredStopAtLevel=1}"
export THINKLAB_GATEWAY_JAVA_OPTS="${THINKLAB_GATEWAY_JAVA_OPTS:--Xmx256m -Xss512k -XX:+UseSerialGC -XX:TieredStopAtLevel=1}"
budget="${THINKLAB_FOOTPRINT_BUDGET_MIB:-$budget_default}"

# A blank address is no route (RouteTable of the gateway). It is a space and not nothing, which compose would replace with the address of the full stack.
for registry in it-backup-registry it-dr-registry it-patch-registry it-capacity-registry it-cloud-inventory it-vendor-registry it-license-registry it-procurement \
                it-topology-graph it-problem-management it-knowledge-base it-ipam; do
  [[ " ${services[*]} " == *" $registry "* ]] || export "GATEWAY_$(tr 'a-z-' 'A-Z_' <<<"$registry")_URL= "
done
[[ " ${services[*]} " == *" compliance-audit-ledger "* ]] || export MCP_AUDIT_ENABLED=false

case "$command" in
  up) docker compose run --rm --no-deps tools && docker compose up -d --no-build "${services[@]}" ;;   # tools fills the volume the healthchecks run from (one-shot, not in the lists: footprint counts running containers)
  down) docker compose stop "${services[@]}" ;;
  config) docker compose config ;;
  services) printf '%s\n' "${services[@]}" ;;
  footprint)
    ids=$(docker compose ps -q "${services[@]}")
    [[ -n "$ids" ]] || { echo "no $edition container is running (scripts/stack/edition.sh $edition up)" >&2; exit 2; }
    # shellcheck disable=SC2086
    docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' $ids | python3 -c '
import re,sys
total=0.0
rows=[]
for line in sys.stdin:
    name,used=line.split()[0],line.split()[1]
    n=float(re.match(r"[0-9.]+",used).group())
    mib=n*1024 if "GiB" in used else n/1024 if "KiB" in used else n
    rows.append((mib,name)); total+=mib
for mib,name in sorted(rows,reverse=True): print("%8.1f MiB  %s" % (mib,name))
budget=float(sys.argv[1])
print("%8.1f MiB  total in %d containers (budget %.0f MiB)" % (total,len(rows),budget))
sys.exit(0 if total<=budget else 1)' "$budget"
    ;;
  *) echo "usage: $0 $edition up|down|footprint|config|services" >&2; exit 2 ;;
esac
