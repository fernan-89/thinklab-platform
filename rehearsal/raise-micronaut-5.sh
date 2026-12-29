#!/usr/bin/env bash
# Raises each service to the kit 0.9.0 with Micronaut 5.2.11 and Java 25, in one commit.
# usage: raise-micronaut-5.sh <dir with the clones> <service>...
#   MODE=edit   only changes the files (the rehearsals use it)
#   MODE=pr     commits, pushes and opens the draft PR: only after 0.9.0 is published and tagged, and with his yes
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$1" && pwd); shift
for name in "$@"; do
  cd "$root/$name"
  if [ "${MODE:-edit}" = pr ]; then
    git checkout -q . ; git clean -fdq; git fetch -q origin master; git checkout -q -B feat/micronaut-5 origin/master
  fi
  sed -i "s/version '0.8.0'/version '0.9.0'/" build.gradle
  sed -i 's/service-ci.yml@v0.8.0/service-ci.yml@v0.9.0/' .github/workflows/ci.yml
  # ZGC is always generational in Java 25: the option that asked for it is gone.
  sed -i 's/java21-debian12/java25-debian13/; s/ -XX:+ZGenerational//; s/ (generational)//; s/Reactive Micronaut 4 Runtime/Reactive Micronaut 5 Runtime/' Dockerfile
  sed -i 's/Micronaut 4\.4\.2/Micronaut 5/g; s/Java 21/Java 25/g; s/java21-debian12/java25-debian13/g' README.md
  why="No code of the service changes."
  if [ -f "$here/micronaut-5/$name.patch" ]; then git apply --whitespace=nowarn "$here/micronaut-5/$name.patch"; why=$(cat "$here/micronaut-5/$name.md"); fi
  if [ "${MODE:-edit}" = pr ]; then
    git add -A; git commit -qm "feat: Micronaut 5 on Java 25, with the kit 0.9.0

Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"
    git push -q -u origin feat/micronaut-5
    gh api "repos/fernan-89/$name/pulls" -f title="feat: Micronaut 5 on Java 25, with the kit 0.9.0" -f head=feat/micronaut-5 -f base=master -F draft=true --jq .html_url -f body="Before: this service was built with Micronaut 4.4.2, of May 2024, and ran on Java 21.

After: it is built with Micronaut 5.2.11 and runs on Java 25, with the security fixes of Micronaut, Netty and Jackson published since then.

$why

**How:** the version of the kit goes to 0.9.0 in the build and in the CI, and the kit brings Micronaut 5 and Java 25 (kit ADR-016). The image starts from the Java 25 one, without the option that Java 25 no longer has.

🤖 Generated with [Claude Code](https://claude.com/claude-code)"
  fi
done
