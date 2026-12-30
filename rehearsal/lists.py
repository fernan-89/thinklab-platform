"""Rehearsal only: every list of the platform with 5,000 items, read through the gateway with real tokens, before and after it comes in parts.
usage: lists.py seed|before|after|down"""
import json, os, statistics, subprocess, sys, time, urllib.error, urllib.parse, urllib.request, uuid
GW, ISSUER, PASSWORD = 'http://localhost:8088', 'http://localhost:8082/party-authentication/v1', 'A-genuinely-long-passphrase-1'
STATE = 'lists.json'
failed = 0

def raw(method, url, body=None, headers=None, form=None, timeout=90):
    data = urllib.parse.urlencode(form).encode() if form else json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data, {**({'Content-Type': 'application/json'} if body is not None else {}), **(headers or {})}, method=method)
    start = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return answer.status, answer.read(), answer.headers, time.time() - start
    except urllib.error.HTTPError as refused:
        return refused.code, refused.read(), refused.headers, time.time() - start
    except Exception as broken:
        return 0, str(broken).encode(), {}, time.time() - start

def call(method, url, body=None, headers=None, form=None):
    status, text, _, _ = raw(method, url, body, headers, form)
    if status >= 300 or status == 0: sys.exit(f'{method} {url} -> {status}: {text.decode()[:400]}')
    return json.loads(text) if text else None

def check(name, expected, actual):
    global failed
    ok = expected == actual
    failed += not ok
    print(f'PASS  {name}' if ok else f'FAIL  {name} -> expected {str(expected)[:300]}, got {str(actual)[:300]}', flush=True)

def mongo(db, js):
    done = subprocess.run(['docker', 'compose', 'exec', '-T', 'mongo', 'mongosh', '--quiet', db, '--eval', js], cwd='thinklab-platform', capture_output=True, text=True)
    out = (done.stdout + done.stderr).strip()
    if done.returncode: sys.exit(f'mongosh {db}: {out[:600]}')
    return out

def token(state, role='ADMIN'):
    user = state['users'][role]
    return {'Authorization': 'Bearer ' + call('POST', f'{GW}/party-authentication/v1/session/initiate', {'organisationId': state['org'], 'email': user['email'], 'password': PASSWORD})['accessToken']}

ITEMS, NODES = 5000, 1200
# name, database, collection, address, the field of the order, how each copy differs, query
D = lambda n: f'thinklab_{n}_db'
LISTS = [
    ('incidents', D('it_incident_management'), 'incidents', 'it-incident-management/v1/retrieve', 'createdAt', '', ''),
    ('problems', D('it_problem_management'), 'problems', 'it-problem-management/v1/retrieve', 'createdAt', '', ''),
    ('service requests', D('it_service_request'), 'service_requests', 'it-service-request/v1/retrieve', 'createdAt', '', ''),
    ('work orders', D('hardware_maintenance'), 'work_orders', 'it-hardware-maintenance/v1/retrieve', 'createdAt', '', ''),
    ('changes', D('it_change_management'), 'change_requests', 'it-change-management/v1/retrieve', 'createdAt', '', ''),
    ('approvals', D('workflow_approval'), 'approval_requests', 'workflow-approval/v1/retrieve', 'createdAt', '', ''),
    ('approval inbox', D('workflow_approval'), 'approval_requests', 'workflow-approval/v1/retrieve', '+createdAt', None, 'pendingFor'),
    ('alerts', D('it_alerting'), 'alerts', 'it-alerting/v1/retrieve', 'openedAt', '', ''),
    ('discovered items', D('it_discovery'), 'discovered_items', 'it-discovery/v1/retrieve', 'createdAt', 'c.externalKey="k"+i;', ''),
    ('assets', D('asset'), 'assets', 'it-asset-registry/v1/retrieve', 'createdAt', 'c.serialNumber="SN-"+String(i).padStart(6,"0"); c.name="Servidor "+String(i).padStart(6,"0");', ''),
    ('stock', D('consumable_inventory'), 'stock_items', 'consumable-inventory/v1/retrieve', '+sku', 'c.sku="SKU-"+String(i).padStart(6,"0");', ''),
    ('ticket links', D('it_external_ticketing'), 'ticket_links', 'it-external-ticketing/v1/retrieve', 'createdAt', 'c.subjectId=new UUID(); c.externalId="ITSM-"+i;', ''),
    ('nodes', D('it_topology_graph'), 'nodes', 'it-topology-graph/v1/retrieve', 'createdAt', 'c.externalId=new UUID(); c.label="n"+i;', ''),
    ('edges', D('it_topology_graph'), 'edges', 'it-topology-graph/v1/edge/retrieve', 'createdAt', 'c.sourceNodeId=ids[i-1]; c.targetNodeId=ids[i];', ''),
    ('articles', D('it_knowledge_base'), 'articles', 'it-knowledge-base/v1/retrieve', 'createdAt', 'c.articleKey=new UUID();', ''),
    ('federated links', D('identity_federation'), 'federated_links', 'identity-federation/v1/link/retrieve', 'createdAt', 'c.subject="s"+i; c.userId=new UUID();', ''),
    ('install reports', D('it_install_kit'), 'install_reports', 'it-install-kit/v1/install-report/retrieve', 'occurredAt', '', ''),
    ('operation windows', D('operation'), 'operation_windows', 'it-operation-window/v1/retrieve', 'createdAt', '', ''),
    ('maintenance tickets', D('operation'), 'maintenance_tickets', 'it-operation-window/v1/maintenance-ticket/retrieve', 'createdAt', '', ''),
    ('users', D('party_authentication'), 'users', 'party-authentication/v1/retrieve', 'createdAt', 'c.email="u"+i+"@lists.example";', ''),
    ('notifications', D('notification'), 'notifications', 'notification-dispatch/v1/retrieve', 'createdAt', '', ''),
]
size = lambda name: NODES if name in ('nodes', 'edges') else ITEMS

def seed():
    service = call('POST', f'{ISSUER}/token/service', form={'client_id': 'bootstrap', 'client_secret': os.environ['THINKLAB_BOOTSTRAP_SECRET']})['accessToken']
    bearer = {'Authorization': f'Bearer {service}'}
    org = call('POST', f'{GW}/party-reference-data-directory/v1/initiate', {'corporateName': 'Lists Corp', 'tradeName': 'Lists', 'taxIdentifier': str(uuid.uuid4().int)[:14],
               'billing': {'billingEmail': 'b@lists.example', 'currency': 'USD', 'taxRegime': 'SIMPLES'}}, bearer)['id']
    users = {}
    for role in ('ADMIN', 'REQUESTER'):
        auth, headers, email = f'{GW}/party-authentication/v1', {**bearer, 'X-Tenant-Id': org}, f'{role.lower()}@lists.example'
        user = call('POST', f'{auth}/initiate', {'fullName': f'Test {role}', 'email': email, 'role': role}, headers)['id']
        call('PUT', f'{auth}/{user}/control/activate', None, headers)
        call('PUT', f'{auth}/{user}/credential/update', {'password': PASSWORD}, headers)
        users[role] = {'id': user, 'email': email}
    state = {'org': org, 'users': users, 'password': PASSWORD}
    staff = token(state); me = users['ADMIN']['id']
    post = lambda path, body: call('POST', f'{GW}/{path}', body, staff)
    put = lambda path, body=None: call('PUT', f'{GW}/{path}', body, staff)
    asset = post('it-asset-registry/v1/initiate', {'name': 'Core Switch', 'category': 'NETWORK_DEVICE', 'serialNumber': 'SN-000000', 'specifications': {'ports': '48', 'vendor': 'Aruba'}})['id']
    incident = post('it-incident-management/v1/initiate', {'title': 'Impressora do financeiro parada', 'description': 'A impressora do segundo andar não responde desde cedo. ' * 5, 'impact': 'MEDIUM', 'urgency': 'MEDIUM', 'requesterId': me})['id']
    put(f'it-incident-management/v1/{incident}/assignment/update', {'assigneeId': me})
    for step in ('acknowledge', 'start'): put(f'it-incident-management/v1/{incident}/control/{step}')
    for _ in range(4): post(f'it-incident-management/v1/{incident}/comment/initiate', {'text': 'Testei o cabo e a fila de impressão, e nada mudou. ' * 3, 'internal': False})
    post('it-problem-management/v1/initiate', {'title': 'Switch drops packets', 'description': 'Loss on floor 3', 'priority': 'P2', 'relatedIncidentIds': [incident], 'affectedAssetIds': [asset]})
    item = post('it-service-request/v1/catalog/initiate', {'code': 'laptop', 'name': 'New laptop', 'description': 'A laptop', 'category': 'HARDWARE', 'fields': [{'key': 'model', 'label': 'Which?', 'required': True}], 'fulfilmentTargetHours': 72})['id']
    put(f'it-service-request/v1/catalog/{item}/control/publish')
    post('it-service-request/v1/initiate', {'catalogItemId': item, 'answers': {'model': 'X1'}, 'requesterId': me})
    post('it-hardware-maintenance/v1/initiate', {'assetId': asset, 'requesterId': me, 'title': 'Screen flickers', 'symptom': 'Under load', 'type': 'CORRECTIVE', 'location': 'Room 101'})
    post('it-change-management/v1/initiate', {'requesterId': me, 'title': 'Upgrade firmware', 'description': 'Routine', 'changeType': 'STANDARD', 'targetAssetIds': [asset]})
    policy = post('workflow-approval/v1/policy/initiate', {'name': 'CAB', 'requiredApprovals': 1, 'eligibleApproverIds': [me]})['id']
    post('workflow-approval/v1/initiate', {'subjectType': 'ChangeRequest', 'subjectId': str(uuid.uuid4()), 'requesterId': users['REQUESTER']['id'], 'policyId': policy})
    post('it-discovery/v1/initiate', {'source': 'manual', 'externalKey': 'k0', 'name': 'Mystery Box', 'rawAttributes': {'mac': 'k0'}})
    post('consumable-inventory/v1/initiate', {'sku': 'SKU-000000', 'name': 'HP 85A toner', 'unit': 'unit', 'reorderLevel': 3, 'initialQuantity': 10})
    kit = post('it-install-kit/v1/initiate', {'name': 'Windows 11 EN BASE', 'family': 'WINDOWS', 'role': 'WORKSTATION', 'language': 'EN', 'systemId': 'W11', 'machineClass': 'BASE'})['id']
    post('it-install-kit/v1/install-report/initiate', {'kitId': kit, 'addOnVersion': '1.2.2', 'outcome': 'SUCCEEDED', 'warnings': 0, 'occurredAt': '2026-11-17T12:00:00Z'})
    a, b = (post('it-topology-graph/v1/initiate', {'nodeType': 'ASSET', 'externalId': str(uuid.uuid4()), 'label': name, 'attributes': {'tier': 'web'}})['id'] for name in ('a', 'b'))
    post('it-topology-graph/v1/edge/initiate', {'relationshipType': 'DEPENDS_ON', 'sourceNodeId': a, 'targetNodeId': b})
    post('it-knowledge-base/v1/initiate', {'title': 'Switch drops packets', 'body': 'Reboot the switch every Sunday. ' * 60, 'category': 'NETWORK', 'keywords': ['switch'], 'visibility': 'PUBLIC'})
    start = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() + 86400)); end = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() + 90000))
    post('it-operation-window/v1/initiate', {'title': 'Firmware', 'description': 'd', 'windowType': 'PATCHING', 'targetAssetIds': [asset], 'startAt': start, 'endAt': end})
    post('it-operation-window/v1/maintenance-ticket/initiate', {'assetId': asset, 'title': 'Fan noise', 'description': 'Loud'})
    post('notification-dispatch/v1/initiate', {'recipient': 'ada@lists.example', 'subject': 'Welcome', 'body': 'Hello Ada', 'channel': 'LOG'})
    vendor = post('it-vendor-registry/v1/initiate', {'name': 'Dell', 'category': 'HARDWARE'})['id']
    post('it-procurement/v1/initiate', {'reference': 'PO-000000', 'vendorId': vendor, 'requesterId': me, 'currency': 'BRL', 'expectedOn': None, 'lines': [{'category': 'HARDWARE', 'item': 'LAP-14', 'quantity': 10, 'unitPrice': 1500}]})
    # Three that no call makes on its own (an outage, a connected provider, a federated sign-in): written as the service writes them.
    trail = lambda status: '[{occurredAt:new Date(),action:"INITIATED",executor:"seed",toStatus:"' + status + '"}]'
    mongo(D('it_alerting'), f'db.alerts.insertOne({{_id:new UUID(),organisationId:UUID("{org}"),ruleId:new UUID(),checkId:new UUID(),checkName:"Portal",status:"RESOLVED",openedAt:new Date(),resolvedAt:new Date(),updatedAt:new Date(),reopenCount:0,alertClass:"AVAILABILITY",notices:{{}},auditTrail:{trail("OPEN")}}})')
    mongo(D('it_external_ticketing'), f'db.ticket_links.insertOne({{_id:new UUID(),organisationId:UUID("{org}"),connectionId:new UUID(),subjectType:"INCIDENT",subjectId:new UUID(),externalId:"ITSM-0",externalUrl:"https://jira.example/ITSM-0",status:"LINKED",syncedCommentIds:[],createdAt:new Date(),updatedAt:new Date(),auditTrail:{trail("LINKED")}}})')
    mongo(D('identity_federation'), f'db.federated_links.insertOne({{_id:new UUID(),organisationId:UUID("{org}"),issuer:"https://login.example/realm",subject:"s0",userId:new UUID(),status:"ACTIVE",createdAt:new Date(),updatedAt:new Date(),auditTrail:{trail("ACTIVE")}}})')
    # Copies: three share each instant, so that the order has ties to break.
    for name, db, collection, _, order, change, _ in LISTS:
        if change is None: continue
        field = 'createdAt' if order.startswith('+') else order
        extra = f'const ids=db.nodes.find({{organisationId:o}}).sort({{_id:1}}).map(n=>n._id).toArray();' if name == 'edges' else ''
        print(f'{name:20}', mongo(db, f'''const o=UUID("{org}"); {extra} const t=db.{collection}.find({{organisationId:o}}).sort({{{field}:1}}).toArray()[0]; const have=db.{collection}.countDocuments({{organisationId:o}});
            let b=[]; let n=0; for (let i=have; i<{size(name)}; i++) {{ const c={{...t,_id:new UUID()}}; c.{field}=new Date(t.{field}.getTime()-1000*Math.floor(i/3)); {change} b.push(c); if (b.length==1000) {{ n+=db.{collection}.insertMany(b).insertedIds?b.length:0; b=[]; }} }}
            if (b.length) {{ db.{collection}.insertMany(b); n+=b.length; }} print("copied", n, "has", db.{collection}.countDocuments({{organisationId:o}}), "document", bsonsize(t), "bytes");'''))
    print('purchase orders     ', mongo(D('it_procurement'), f'''const o=UUID("{org}"); const t=db.purchase_orders.findOne({{organisationId:o}}); const b=[]; for (let i=1;i<{ITEMS};i++) {{ const late=i%50==0; b.push({{...t,_id:new UUID(),reference:"PO-"+String(i).padStart(6,"0"),createdAt:new Date(t.createdAt.getTime()-1000*i),status:late?"ORDERED":i%2?"DRAFT":"CANCELLED",expectedOn:late?"2026-01-10":null}}); }}
            db.purchase_orders.insertMany(b); print(db.purchase_orders.countDocuments({{organisationId:o}}))'''))
    json.dump(state, open(STATE, 'w'))

def address(state, path, query, **more):
    q = {**({'pendingFor': state['users']['ADMIN']['id']} if query == 'pendingFor' else {}), **more}
    return f'{GW}/{path}' + ('?' + urllib.parse.urlencode(q) if q else '')

def before():
    state = json.load(open(STATE)); staff = token(state); state['before'] = {}; state['indexes'] = {}
    for name, db, collection, path, *_, query in LISTS:
        runs = [raw('GET', address(state, path, query), None, staff) for _ in range(3)]
        status, body, _, _ = runs[-1]
        got = len(json.loads(body)) if status == 200 else json.loads(body or b'{}').get('error_code') if body[:1] == b'{' else body[:80]
        state['before'][name] = [status, len(body), round(statistics.median(r[3] for r in runs), 2)]
        state['indexes'][f'{db}.{collection}'] = json.loads(mongo(db, f'print(EJSON.stringify(db.{collection}.getIndexes()))'))
        print(f'BEFORE {name:20} status {status} items {got} bytes {len(body):>9} seconds {state["before"][name][2]}', flush=True)
    json.dump(state, open(STATE, 'w'))

def after():
    state = json.load(open(STATE)); staff = token(state); org = state['org']
    for name, db, collection, path, order, change, query in LISTS:
        staff = token(state)
        ascending, field = order.startswith('+'), order.lstrip('+')
        new = json.loads(mongo(db, f'print(EJSON.stringify(db.{collection}.getIndexes()))'))
        old = state['indexes'][f'{db}.{collection}']
        check(f'{name}: every index it had is as it was', [], [i['name'] for i in old if i not in new])
        added = [i['name'] for i in new if i not in old]
        runs = [raw('GET', address(state, path, query), None, staff) for _ in range(3)]
        status, body, headers, _ = runs[-1]
        was = state['before'][name]
        print(f'AFTER  {name:20} status {status} items {len(json.loads(body)) if status == 200 else body[:200]} bytes {len(body):>9} seconds {round(statistics.median(r[3] for r in runs), 2)} (before: {was[0]}, {was[1]} bytes, {was[2]} s) indexes added {added}', flush=True)
        if status != 200: check(f'{name}: answers', 200, status); continue
        check(f'{name}: a hundred, and where the next part is', (100, True), (len(json.loads(body)), 'rel="next"' in (headers.get('Link') or '')))
        inbox = ',status:"PENDING"' if query == 'pendingFor' else ''
        way = 1 if ascending else -1
        stored = lambda: json.loads(mongo(db, f'print(JSON.stringify(db.{collection}.find({{organisationId:UUID("{org}"){inbox}}},{{_id:1}}).sort({{{field}:{way},_id:{way}}}).map(d=>d._id.toUUID().toString()).toArray()))'))
        expected = stored()
        url, read, parts = address(state, path, query, limit=500), [], 0
        while url:
            status, body, headers, _ = raw('GET', url, None, staff)
            if status != 200: check(f'{name}: part {parts + 1}', 200, (status, body[:200])); break
            read += [i['id'] for i in json.loads(body)]; parts += 1
            link = headers.get('Link'); url = GW + link[1:link.index('>')] if link else None
            if parts == 2:  # one that comes before everything already read, while the rest is still to be read
                first = '-100000000' if not ascending else None
                change_first = {'sku': 'c.sku="AAA-000";'}.get(field, f'c.{field}=new Date(t.{field}.getTime()+3600000);' if not ascending else f'c.{field}=new Date(t.{field}.getTime()-360000000);')
                uniques = '' if not change or field == 'sku' else change.replace('ids[i-1]', 'new UUID()').replace('ids[i]', 'new UUID()')
                mongo(db, f'const o=UUID("{org}"); const i=999999; const t=db.{collection}.find({{organisationId:o}}).sort({{{field}:{way},_id:{way}}}).limit(1).toArray()[0]; const c={{...t,_id:new UUID()}}; {uniques} {change_first} db.{collection}.insertOne(c);')
        check(f'{name}: {len(expected)} in {parts} parts, none twice, none left out, in order, with one that came in between', True, read == expected)
        if read != expected: print('   read', len(read), 'distinct', len(set(read)), 'expected', len(expected), 'missing', len(set(expected) - set(read)))
        now = json.loads(raw('GET', address(state, path, query), None, staff)[1])
        check(f'{name}: and the one that came in is the first when the list is read again', True, now[0]['id'] == stored()[0] and now[0]['id'] not in read)
    search = lambda text: json.loads(raw('GET', address(state, 'it-asset-registry/v1/retrieve', '', search=text), None, staff)[1])
    check('assets: the oldest of all is found by its serial', ['SN-004999'], [a['serialNumber'] for a in search('sn-004999')])
    check('assets: and by its name, in any case', ['Servidor 004999'], [a['name'] for a in search('servidor 004999')])
    check('assets: what is typed is not a pattern', [], search('SN-00499.'))
    items = json.loads(raw('GET', address(state, 'it-incident-management/v1/retrieve', ''), None, staff)[1])
    one = json.loads(raw('GET', f'{GW}/it-incident-management/v1/{items[0]["id"]}/retrieve', None, staff)[1])
    check('incidents: the list leaves the comments to the item, which has them', (None, 4), (items[0].get('comments'), len(one['comments'])))
    check('incidents: a cursor nobody gave is refused', 400, raw('GET', address(state, 'it-incident-management/v1/retrieve', '', cursor='x'), None, staff)[0])
    check('incidents: a limit over the most is the most', 500, len(json.loads(raw('GET', address(state, 'it-incident-management/v1/retrieve', '', limit=9999), None, staff)[1])))
    check('incidents: a requester still sees only their own', [], json.loads(raw('GET', address(state, 'it-incident-management/v1/retrieve', ''), None, token(state, 'REQUESTER'))[1]))
    status, body, _, seconds = raw('GET', f'{GW}/it-procurement/v1/summary/retrieve', None, staff)
    check('purchase orders: every one is counted', {'total': 5000, 'byStatus': {'CANCELLED': 2400, 'DRAFT': 2501, 'ORDERED': 99}, 'late': 99}, json.loads(body) if status == 200 else (status, body[:300]))
    print('   in', round(seconds, 2), 's')

def down():
    state = json.load(open(STATE)); staff = token(state)
    targets = [(name, address(state, path, query)) for name, _, _, path, *_, query in LISTS] + [('purchase orders', f'{GW}/it-procurement/v1/summary/retrieve')]
    compose = lambda *a: subprocess.run(['docker', 'compose', *a], cwd='thinklab-platform', check=True, capture_output=True)
    ids = lambda: subprocess.run("docker compose ps -q | xargs docker inspect --format '{{.Name}} {{.State.StartedAt}}' | grep -v mongo | sort", shell=True, cwd='thinklab-platform', capture_output=True, text=True).stdout
    started = ids()
    compose('stop', 'mongo')
    for name, url in targets:
        status, body, _, seconds = raw('GET', url, None, staff)
        print(f'DOWN   {name:20} {status} {body[:160].decode(errors="replace")} {round(seconds, 1)} s', flush=True)
        check(f'{name}: with the database down it says 503', 503, status)
    compose('start', 'mongo')
    since = time.time()
    for name, url in targets:
        while raw('GET', url, None, staff)[0] != 200 and time.time() - since < 120: time.sleep(1)
        check(f'{name}: back by itself', 200, raw('GET', url, None, staff)[0])
    print('all back', round(time.time() - since), 's after the database')
    check('and nothing was restarted', started, ids())

globals()[sys.argv[1]]()
print(f'{sys.argv[1]}: {failed} failed'); sys.exit(1 if failed else 0)
