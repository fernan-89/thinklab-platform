"""The resolved docker-compose.yml, every profile included, for the check-compose-*.py scripts. `docker compose config` needs no running daemon."""
import json
import subprocess

PROFILES = ["sso-test", "ticketing-test", "health-test", "plan-gating", "web"]


def load_services():
    command = ["docker", "compose"]
    for profile in PROFILES:
        command += ["--profile", profile]
    command += ["config", "--format", "json"]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)["services"]
