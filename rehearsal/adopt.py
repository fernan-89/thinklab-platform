"""Rehearsal only: the services that take MongoDB from the kit, over the data and the indexes that the versions before left.
usage: adopt.py before|after|secured|down|dependency|fresh"""
import json, os, re, subprocess, sys, time, uuid
sys.argv, command = [sys.argv[0], 'none'], sys.argv[1]
src = open(os.path.join(os.path.dirname(__file__), 'lists.py')).read().split('\nglobals()[sys.argv[1]]()')[0]
exec(src)
STATE = 'adopt.json'
PORTS = {m[0]: int(m[1]) for m in re.findall(r'^  "micronaut-[^|]+[|]([^|]+)[|](\d+)"', open('thinklab-platform/scripts/stack/services.sh').read(), re.M)}
DBS = dict(line.split() for line in '''it-health-monitoring it_health_monitoring
it-license-registry it_license_registry
it-cloud-cost it_cloud_cost
compliance-audit-ledger compliance_audit_ledger
site-reference-data-directory site
it-capacity-registry it_capacity_registry
it-dr-registry it_dr_registry
it-backup-registry it_backup_registry
subscription-billing subscription_billing
it-cloud-inventory it_cloud_inventory
it-vendor-registry it_vendor_registry
it-ipam it_ipam
it-patch-registry it_patch_registry
ci-type-catalog ci_type_catalog
it-procurement it_procurement
party-reference-data-directory company'''.splitlines())
READS = '''it-health-monitoring retrieve summary/retrieve
it-license-registry retrieve promises/retrieve usage/retrieve
it-cloud-cost retrieve cost/retrieve
compliance-audit-ledger retrieve integrity-check/evaluate anchor/retrieve
site-reference-data-directory retrieve
it-capacity-registry retrieve promises/retrieve sample/retrieve
it-dr-registry retrieve promises/retrieve exercise/retrieve
it-backup-registry retrieve promises/retrieve run/retrieve
subscription-billing plan/retrieve retrieve current/retrieve
it-cloud-inventory retrieve promises/retrieve summary/retrieve
it-vendor-registry retrieve promises/retrieve agreement/retrieve
it-ipam retrieve allocation/retrieve
it-patch-registry retrieve promises/retrieve finding/retrieve
ci-type-catalog retrieve
it-procurement retrieve summary/retrieve promises/retrieve band/retrieve
party-reference-data-directory retrieve'''
READS = [(l.split()[0], p) for l in READS.splitlines() for p in l.split()[1:]]
compose = lambda *a: subprocess.run(['docker', 'compose', *a], cwd='thinklab-platform', check=True, capture_output=True)

def store(db):
    """Every collection of a database: its indexes and, by id, a digest of each document."""
    return json.loads(mongo(f'thinklab_{db}_db', '''const all={}; for (const c of db.getCollectionNames().filter(n=>!n.startsWith("system."))) {
        const docs={}; db[c].find().forEach(d=>{ const f={}; for (const k in d) if (k!=="_id") f[k]=EJSON.stringify(d[k],{relaxed:false}); docs[EJSON.stringify(d._id)]=f; });
        all[c]={indexes:JSON.parse(EJSON.stringify(db[c].getIndexes(),{relaxed:false})),docs}; } print(JSON.stringify(all));'''))

def tenants(snapshot):
    count = {}
    for collection in snapshot.values():
        for doc in collection['docs'].values():
            found = re.search(r'"base64":"([^"]+)"', doc.get('organisationId', ''))
            if found:
                import base64
                key = str(uuid.UUID(bytes=base64.b64decode(found[1]))); count[key] = count.get(key, 0) + 1
    return sorted(count, key=lambda k: (-count[k], k))[:6]

def read(service, path, tenant):
    status, body, _, _ = raw('GET', f'http://localhost:{PORTS[service]}/{service}/v1/{path}', None, {'X-Tenant-Id': tenant, 'X-Executor': 'rehearsal'})
    try: return [status, json.loads(body)]
    except ValueError: return [status, body.decode(errors='replace')[:200]]

def take():
    state = {'stores': {s: store(db) for s, db in DBS.items()}, 'answers': {}}
    for service, path in READS:
        for tenant in tenants(state['stores'][service]) or [str(uuid.UUID(int=1))]:
            state['answers'][f'{service} {path} {tenant}'] = read(service, path, tenant)
    return state

def before():
    state = take(); json.dump(state, open(STATE, 'w'))
    for service, collections in state['stores'].items():
        print(f'{service:32}', ', '.join(f'{c} {len(v["docs"])} documents {len(v["indexes"])} indexes' for c, v in sorted(collections.items())))
    print(len(state['answers']), 'answers kept, by status:', {s: sum(a[0] == s for a in state['answers'].values()) for s in sorted({a[0] for a in state['answers'].values()})})
    check('there is something to compare', True, sum(len(c['docs']) for s in state['stores'].values() for c in s.values()) > 500)

def differences(a, b, at=''):
    if type(a) is not type(b): return [at]
    if isinstance(a, dict): return [d for k in sorted(set(a) | set(b)) for d in differences(a.get(k), b.get(k), f'{at}.{k}')]
    if isinstance(a, list): return [f'{at}[{len(a)}!={len(b)}]'] if len(a) != len(b) else [d for x, y in zip(a, b) for d in differences(x, y, f'{at}[]')]
    return [] if a == b else [at]

named = lambda indexes: {i['name']: {k: v for k, v in i.items() if k != 'name'} for i in indexes}

def after():
    old, new = json.load(open(STATE)), take()
    for service, collections in old['stores'].items():
        now = new['stores'][service]
        check(f'{service}: the same collections', sorted(collections), sorted(now))
        check(f'{service}: the same indexes, by name, keys, order and options', {c: named(v['indexes']) for c, v in collections.items()}, {c: named(v['indexes']) for c, v in now.items()})
        changed = {}
        for c, v in collections.items():
            for key in set(v['docs']) | set(now.get(c, {'docs': {}})['docs']):
                for field in differences(v['docs'].get(key), now.get(c, {'docs': {}})['docs'].get(key)): changed[f'{c}{field}'] = changed.get(f'{c}{field}', 0) + 1
        if service == 'it-health-monitoring':  # it goes on probing by itself while the versions change
            print('   the monitor wrote on its own:', changed)
            changed = {k: n for k, n in changed.items() if k.startswith('checks') and k.split('.')[-1] in ('name', 'target', 'organisationId', 'status', 'createdAt', 'checks')}
        check(f'{service}: no document changed by starting', {}, changed)
    for key, was in old['answers'].items():
        now = new['answers'].get(key)
        found = sorted(set(differences(was, now)))
        moving = [d for d in found if re.search(r'(?i)(age|elapsed|remaining|now|evaluatedAt|asOf|lastCheck|checkedAt|latency|since|responseTime|trace_id|timestamp|consecutive|lastTransition|updatedAt|nextCheck)', d)]
        check(f'reads the same: {key} ({was[0]}{", " + str(len(was[1])) + " items" if isinstance(was[1], list) else ""})', [], [d for d in found if d not in moving])
        if moving: print('   what moves with the clock:', moving)

def people():
    service = call('POST', f'{ISSUER}/token/service', form={'client_id': 'bootstrap', 'client_secret': os.environ['THINKLAB_BOOTSTRAP_SECRET']})['accessToken']
    bearer = {'Authorization': f'Bearer {service}'}
    org = call('POST', f'{GW}/party-reference-data-directory/v1/initiate', {'corporateName': 'Adopt Corp', 'tradeName': 'Adopt', 'taxIdentifier': str(uuid.uuid4().int)[:14],
               'billing': {'billingEmail': 'b@adopt.example', 'currency': 'USD', 'taxRegime': 'SIMPLES'}}, bearer)['id']
    auth, headers, email = f'{GW}/party-authentication/v1', {**bearer, 'X-Tenant-Id': org}, 'admin@adopt.example'
    user = call('POST', f'{auth}/initiate', {'fullName': 'Test ADMIN', 'email': email, 'role': 'ADMIN'}, headers)['id']
    call('PUT', f'{auth}/{user}/control/activate', None, headers)
    call('PUT', f'{auth}/{user}/credential/update', {'password': PASSWORD}, headers)
    json.dump({'org': org, 'users': {'ADMIN': {'id': user, 'email': email}}}, open('adopt-people.json', 'w'))

def secured():
    people(); state = json.load(open('adopt-people.json')); staff = token(state)
    for service, path in READS:
        url = f'{GW}/{service}/v1/{path}'
        check(f'{service} {path}: nothing without a token', 401, raw('GET', url)[0])
        direct = f'http://localhost:{PORTS[service]}/{service}/v1/{path}'
        check(f'{service} {path}: nor straight at the service', 401, raw('GET', direct, None, {'X-Tenant-Id': state['org']})[0])
        status, body, _, _ = raw('GET', url, None, staff)
        print('TOKEN', service, path, status, body[:140].decode(errors='replace'))
        check(f'{service} {path}: with a token it answers', True, status in (200, 403, 404))
    post = lambda path, body: call('POST', f'{GW}/{path}', body, staff)
    vendor = post('it-vendor-registry/v1/initiate', {'name': 'Dell', 'category': 'HARDWARE'})['id']
    check('a repeated vendor is a 409, told by the index', 409, raw('POST', f'{GW}/it-vendor-registry/v1/initiate', {'name': 'Dell', 'category': 'HARDWARE'}, staff)[0])
    post('it-procurement/v1/initiate', {'reference': 'PO-1', 'vendorId': vendor, 'requesterId': state['users']['ADMIN']['id'], 'currency': 'BRL', 'expectedOn': None, 'lines': [{'category': 'HARDWARE', 'item': 'LAP-14', 'quantity': 10, 'unitPrice': 1500}]})
    check('and the order made with a token is there', ['PO-1'], [o['reference'] for o in call('GET', f'{GW}/it-procurement/v1/retrieve', None, staff)])

def down():
    state = json.load(open('adopt-people.json')); staff = token(state)
    fine = [(s, p) for s, p in READS if raw('GET', f'{GW}/{s}/v1/{p}', None, staff)[0] == 200]
    check('at least one address of each service', sorted(DBS), sorted({s for s, _ in fine}))
    ids = lambda: subprocess.run("docker compose ps -q | xargs docker inspect --format '{{.Name}} {{.State.StartedAt}}' | grep -v mongo | sort", shell=True, cwd='thinklab-platform', capture_output=True, text=True).stdout
    started = ids(); compose('stop', 'mongo')
    for service in DBS:
        path = next(p for s, p in fine if s == service)
        status, body, headers, seconds = raw('GET', f'{GW}/{service}/v1/{path}', None, staff)
        check(f'{service}: with the database down it says 503, with its code', (503, 'ERR-DEPENDENCY-00503'), (status, json.loads(body or b'{}').get('error_code') if body[:1] == b'{' else body[:100])); print('  ', round(seconds, 1), 's')
    compose('start', 'mongo'); since = time.time()
    for service, path in fine:
        while raw('GET', f'{GW}/{service}/v1/{path}', None, staff)[0] != 200 and time.time() - since < 120: time.sleep(1)
        check(f'{service} {path}: back by itself', 200, raw('GET', f'{GW}/{service}/v1/{path}', None, staff)[0])
    print('all back', round(time.time() - since), 's after the database'); check('and nothing was restarted', started, ids())

def dependency():
    import http.client
    state = json.load(open('adopt-people.json')); staff = token(state)
    def told(method, path, body=None, headers=staff):
        status, text, headers, _ = raw(method, f'{GW}/{path}', body, headers)
        problem = json.loads(text) if text[:1] == b'{' else {}
        print('TOLD', method, path, status, text[:330].decode(errors='replace'), 'Retry-After', headers.get('Retry-After'))
        return status, problem.get('error_code')
    def around(service, method, path, body, up):
        check(f'{service} up: {path}', up, told(method, path, body)); compose('stop', service)
        check(f'{service} down: {path} is a 503', (503, 'ERR-DEPENDENCY-00503'), told(method, path, body)); compose('start', service)
        since = time.time()
        while told(method, path, body) != up and time.time() - since < 90: time.sleep(3)
        check(f'{service} back: {path}', up, told(method, path, body))
    around('it-health-monitoring', 'PUT', 'it-alerting/v1/evaluation/execute', None, (200, None))
    around('workflow-approval', 'POST', 'it-procurement/v1/band/initiate', {'currency': 'BRL', 'fromAmount': 0, 'policyId': str(uuid.uuid4())}, (400, 'ERR-VALIDATION-00400'))
    provider = call('POST', f'{GW}/identity-federation/v1/initiate', {'issuer': 'http://mock-oidc:9000', 'clientId': 'thinklab-mock', 'clientSecretRef': 'THINKLAB_MOCK_OIDC_SECRET', 'autoProvision': False}, staff)['id']
    call('PUT', f'{GW}/identity-federation/v1/{provider}/control/enable', None, staff)
    def hop(path):
        c = http.client.HTTPConnection('localhost', 8088, timeout=60); c.request('GET', path); a = c.getresponse(); text = a.read()
        print('HOP', path.split('?')[0], a.status, a.getheader('Location'), text[:300]); return a.status, a.getheader('Location') or '', text
    start = f'/identity-federation/v1/login/initiate?organisationId={state["org"]}'
    status, location, _ = hop(start); check('the sign-in starts', 302, status)
    compose('stop', 'mock-oidc')
    status, _, text = hop(start); check('provider down: the sign-in does not start, 503', (503, 'ERR-DEPENDENCY-00503'), (status, json.loads(text).get('error_code')))
    login = re.search(r'[?&]state=([^&]+)', location)[1]
    _, location, _ = hop(f'/identity-federation/v1/login/callback?code=x&state={login}'); check('provider down in the middle of a sign-in: the login page is told', True, location.endswith('sso_error=ERR-DEPENDENCY-00503'))
    compose('start', 'mock-oidc'); time.sleep(8)
    check('provider back: the sign-in starts', 302, hop(start)[0])

def fresh():
    """The same indexes also where there was no database: dropped, and made again by the new versions."""
    old = json.load(open(STATE))['stores']
    compose('stop', *DBS)
    for db in DBS.values(): mongo(f'thinklab_{db}_db', 'db.dropDatabase()')
    names = list(DBS)
    for i in range(0, len(names), 6): compose('up', '-d', '--no-deps', '--no-build', '--wait', '--wait-timeout', '180', *names[i:i + 6])
    time.sleep(10)
    for service, db in DBS.items():
        want = {c: named(v['indexes']) for c, v in old[service].items() if len(v['indexes']) > 1}
        have = {c: named(v['indexes']) for c, v in store(db).items() if len(v['indexes']) > 1}
        check(f'{service}: a new database gets the same indexes ({sum(len(v) - 1 for v in want.values())})', want, have)

globals()[command]()
print(f'{command}: {failed} failed'); sys.exit(1 if failed else 0)
