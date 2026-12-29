#!/usr/bin/env python3
"""Fails when docker-compose.yml opens a port to the network that is not the web app or the gateway.

The services trust the headers they get while the token security is off (the default), and MongoDB and NATS have no password, so every other
port is published on 127.0.0.1 only: the machine that runs the stack reaches it, the rest of the network does not (README, "Who reaches the ports").

    python3 scripts/stack/check-compose-ports.py              # reads `docker compose ... config --format json` (all profiles)
    python3 scripts/stack/check-compose-ports.py --self-test  # also proves the check fails when a port is opened, or a door is closed

Standard library only.
"""
import copy
import sys

from compose_config import load_services

LOOPBACK = "127.0.0.1"
OPEN = {"web": "3000", "gateway": "8088"}


def problems(services):
    found = []
    for name, service in sorted(services.items()):
        for port in service.get("ports", []):
            published, host_ip = str(port.get("published")), port.get("host_ip", "")
            if OPEN.get(name) == published:
                if host_ip:
                    found.append(f"{name}: port {published} is how other machines reach the platform, but it is published on {host_ip} only")
            elif host_ip != LOOPBACK:
                found.append(f"{name}: port {published} is open to the network, publish it as \"{LOOPBACK}:{published}:{port.get('target')}\"")
    for name, published in OPEN.items():
        if published not in [str(p.get("published")) for p in services.get(name, {}).get("ports", [])]:
            found.append(f"{name}: does not publish port {published}")
    return found


def self_test(services):
    """Each mutation of a good configuration must be caught; otherwise the check proves nothing."""
    cases = []
    for name in ("mongo", "nats", "party-authentication", "gateway-plans"):
        broken = copy.deepcopy(services)
        broken[name]["ports"][0].pop("host_ip")
        cases.append((f"{name} is published on every interface", broken))

    broken = copy.deepcopy(services)
    broken["mongo"]["ports"][0]["host_ip"] = "0.0.0.0"
    cases.append(("mongo is published on 0.0.0.0", broken))

    broken = copy.deepcopy(services)
    broken["gateway"]["ports"].append({"published": "9999", "target": 9999})
    cases.append(("the gateway opens a second port", broken))

    broken = copy.deepcopy(services)
    broken["web"]["ports"][0]["host_ip"] = LOOPBACK
    cases.append(("the web app is closed to the network", broken))

    broken = copy.deepcopy(services)
    del broken["gateway"]["ports"]
    cases.append(("the gateway publishes nothing", broken))

    failures = 0
    for label, config in cases:
        caught = problems(config)
        print(f"  self-test: {label}: {'caught' if caught else 'NOT CAUGHT'}")
        failures += 0 if caught else 1
    return failures


def main():
    services = load_services()
    found = problems(services)
    for line in found:
        print(f"PROBLEM {line}")
    if found:
        return 1
    ports = sum(len(s.get("ports", [])) for s in services.values())
    print(f"{ports} published ports: {', '.join(f'{n} {p}' for n, p in OPEN.items())} open to the network, the others on {LOOPBACK} only")
    if "--self-test" in sys.argv:
        if self_test(services):
            print("the self-test found a mutation that the check does not catch")
            return 1
        print("the self-test caught every mutation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
