"""Rehearsal only: a compose file that turns the token security on in every service."""
import re
print('services:')
for name in re.findall(r'^  "micronaut-[^|]+[|]([^|]+)[|]\d+"', open('scripts/stack/services.sh').read(), re.M):
    print(f'  {name}:\n    environment:\n      THINKLAB_SECURITY_ENABLED: "true"\n      THINKLAB_CLIENT_SECRET: ${{THINKLAB_CLIENT_SECRET}}')
    if name == 'party-authentication':
        print('      THINKLAB_JWT_PRIVATE_KEY: ${THINKLAB_JWT_PRIVATE_KEY}')
    if name == 'gateway':
        print('      GATEWAY_RATE_LIMIT_BURST: "1000000"\n      GATEWAY_RATE_LIMIT_RPS: "100000"')
