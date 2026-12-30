#!/usr/bin/env python3
"""Says which audit entries the gateway dropped, and why, from the logs of the running stack.

The gateway appends to the compliance ledger off the request path and drops the entry that fails (gateway ADR-023), so a smoke that counts entries
only sees that some are missing. The gateway's log has the call and how the append failed (a time limit, a connection, the answer of the ledger); what
was behind an answer that says little, a 500 above all, is in the ledger's own log. The gateway appends one entry at a time, so the line of the ledger
that belongs to a drop is the last one before it.

    scripts/e2e/audit-drops.py              # the drops since the gateway started; always exits 0, it explains and does not judge
    scripts/e2e/audit-drops.py --provoke    # sends one entry that the ledger refuses and fails if the report does not explain it
    scripts/e2e/audit-drops.py --self-test  # the reading of the logs, on lines written here; needs no stack

What it prints: each reason once, on both sides, with the calls it took: how many, since when, the method and the path with its ids masked. The ledger names a refused field and never its value;
the organisation is left out, and anything that looks like an email address is masked. Standard library only.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter

ANSI = re.compile(r"\x1b\[[0-9;]*m")
DROP = re.compile(r"^(\S+) .*\[AUDIT\] Could not append (.+?) to the ledger \(organisation .*?Reason: (.*)$")
REFUSAL = re.compile(r"^(\S+) .*\[PATH: /compliance-audit-ledger/v1/initiate\]\s*(.*)$")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# The gateway gives an append 1 s to connect and 2 s to answer.
LONGEST_APPEND = 3.5
SHOWN = 30
PROBE = "/consumable-inventory/v1/audit-drops-probe"
SILENT = "nothing in its log: the entry did not arrive, or the answer came too late"


def seconds(clock):
    hours, minutes, rest = clock.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(rest)


def matches(pattern, log):
    return [found.groups() for found in map(pattern.match, ANSI.sub("", log).splitlines()) if found]


def short(reason):
    """An answer of the platform is a problem document: its status, code and detail say it all, and the rest differs in every answer."""
    try:
        problem = json.loads(reason)
        return f"{problem['status']} {problem['error_code']} {problem['detail']}"
    except (ValueError, KeyError, TypeError):
        return reason


def read(gateway_log, ledger_log):
    """[(time, call, what the gateway says, what the ledger says)]"""
    refusals = [(seconds(clock), text) for clock, text in matches(REFUSAL, ledger_log)]
    drops = []
    for clock, call, reason in matches(DROP, gateway_log):
        # The remainder keeps a drop just after midnight next to its refusal just before it.
        before = [(round((seconds(clock) - at) % 86400, 3), text) for at, text in refusals]
        near = min((pair for pair in before if pair[0] <= LONGEST_APPEND), default=(0, SILENT))
        drops.append(tuple(EMAIL.sub("[email]", text) for text in (clock, call, short(reason), near[1].removeprefix("- "))))
    return drops


def docker(*args):
    done = subprocess.run(["docker", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=60)
    return done.stdout if done.returncode == 0 else ""


def container(service):
    project = os.environ.get("COMPOSE_PROJECT_NAME", "thinklab")
    names = docker("ps", "-a", "--filter", f"label=com.docker.compose.project={project}", "--filter", f"label=com.docker.compose.service={service}",
                   "--format", "{{.Names}}").split()
    return names[0] if names else None


def drops_of(gateway):
    since = docker("inspect", "--format", "{{.State.StartedAt}}", gateway).strip()
    ledger = container("compliance-audit-ledger")
    return since, read(docker("logs", gateway), docker("logs", "--since", since, ledger) if ledger else "")


def lines(drops):
    """Each reason once, the most frequent first, with the calls it took."""
    printed = []
    for (reason, refusal), times in Counter(drop[2:] for drop in drops).most_common():
        same = [drop for drop in drops if drop[2:] == (reason, refusal)]
        printed += [f"  {times} from {same[0][0]} to {same[-1][0]}", f"    gateway: {reason}", f"    ledger:  {refusal}"]
        calls = Counter(call for _, call, _, _ in same).most_common()
        printed += [f"      {count} x {call}" for call, count in calls[:SHOWN]]
        if len(calls) > SHOWN:
            printed.append(f"      ... and {len(calls) - SHOWN} other calls")
    return printed


def report():
    for service in ("gateway", "gateway-plans"):
        gateway = container(service)
        if not gateway:
            print(f"{service}: no container, nothing to read")
            continue
        since, drops = drops_of(gateway)
        print(f"{service}: {len(drops)} audit entries dropped since it started ({since[:19]})", *lines(drops), sep="\n")


def provoke():
    """The words that the report looks for are in two other repositories: this is what notices when they change."""
    request = urllib.request.Request(os.environ.get("GATEWAY_URL", "http://localhost:8088") + PROBE, data=b"{}", method="POST", headers={
        "Content-Type": "application/json", "X-Tenant-Id": str(uuid.uuid4()),
        # The ledger refuses an actor that looks like a credential (its ADR-033). This is not one.
        "X-Executor": "password=audit-drops-probe"})
    try:
        urllib.request.urlopen(request, timeout=20).close()
    except urllib.error.HTTPError as refused:
        refused.close()  # the address does not exist; the gateway records the attempt all the same
    found = []
    for _ in range(20):
        found = [drop for drop in drops_of(container("gateway"))[1] if PROBE in drop[1]]
        if found:
            break
        time.sleep(0.5)
    explained = bool(found) and "Actor looks like it contains a credential" in found[-1][3]
    print(f"{'PASS' if explained else 'FAIL'}  an entry that the ledger refuses is reported with the reason -> {found[-1] if found else 'not reported'}")
    return explained


def self_test():
    def line(clock, text):
        return f"\x1b[36m{clock}\x1b[0;39m \x1b[37m[thread         ]\x1b[0;39m WARN  c.t.X ([trace=T | ip=1.2.3.4 | client=c]) - {text}\n"

    def drop(clock, call, reason):
        return line(clock, f"[AUDIT] Could not append {call} to the ledger (organisation 11111111-2222-3333-4444-555555555555); "
                           f"the request already completed. Reason: {reason}")

    def refusal(clock, text):
        return line(clock, f"[ACTION: GLOBAL_EXCEPTION_HANDLER] [PATH: /compliance-audit-ledger/v1/initiate] {text}")

    answer = '{"type":"t","title":"Bad Request","status":400,"error_code":"ERR-1","detail":"no.","trace_id":"%s"}'
    gateway = (line("10:00:00.000", "Startup completed") + drop("10:00:01.100", "PUT /a/v1/{id}/x", answer % "T1")
               + drop("10:00:01.200", "PUT /a/v1/{id}/x", answer % "T2") + drop("10:00:09.000", "POST /c/v1/initiate", "Read Timeout")
               + drop("00:00:00.050", "PUT /d/v1/bob@example.com", '{"not":"a problem"}'))
    ledger = (refusal("10:00:01.090", "- first") + refusal("10:00:01.190", "- first") + refusal("23:59:59.990", "- last of the day")
              + line("10:00:08.990", "[PATH: /compliance-audit-ledger/v1/retrieve] - another route"))
    drops = read(gateway, ledger)
    expected = [("10:00:01.100", "PUT /a/v1/{id}/x", "400 ERR-1 no.", "first"), ("10:00:01.200", "PUT /a/v1/{id}/x", "400 ERR-1 no.", "first"),
                ("10:00:09.000", "POST /c/v1/initiate", "Read Timeout", SILENT), ("00:00:00.050", "PUT /d/v1/[email]", '{"not":"a problem"}', "last of the day")]
    cases = [("each drop has its own refusal, one with none says so, midnight, the email is masked", drops, expected),
             ("the same reason is printed once, with the calls it took", lines(drops)[:4],
              ["  2 from 10:00:01.100 to 10:00:01.200", "    gateway: 400 ERR-1 no.", "    ledger:  first", "      2 x PUT /a/v1/{id}/x"]),
             ("no drop, no line", lines(read(line("10:00:00.000", "Startup completed"), ledger)), []),
             ("the organisation is not printed", "11111111" in str(drops), False)]
    for name, actual, wanted in cases:
        print(f"{'PASS' if actual == wanted else 'FAIL'}  {name}" + ("" if actual == wanted else f" -> expected {wanted}, got {actual}"))
    return all(actual == wanted for _, actual, wanted in cases)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        sys.exit(0 if self_test() else 1)
    if sys.argv[1:] == ["--provoke"]:
        sys.exit(0 if provoke() else 1)
    if sys.argv[1:]:
        sys.exit(__doc__)
    report()
