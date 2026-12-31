#!/usr/bin/env node
// Live proof of the MCP server (micronaut-platform-mcp-service ADR-001) with the token security ON: people create access keys, and an AI assistant asks the
// registries with them. Every credential is real, and everything goes through the gateway, as an assistant does, except the exchange of a key, which the
// gateway denies by design. Nothing is printed of a key or of a token.
//
// Needs the stack up and the services of docker-compose.secured.yml recreated with it (the header of that file has the command), and the same secret here:
//   THINKLAB_BOOTSTRAP_SECRET=<the value given to compose> node scripts/e2e/mcp-smoke.mjs
// With `claude` on the PATH, the real Claude Code connects too; in the CI (CI=true) it has to be there.
import { spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const gateway = process.env.GATEWAY_URL ?? 'http://localhost:8088';
const issuer = `${process.env.AUTH_URL ?? 'http://localhost:8082'}/party-authentication/v1`;
const mcpUrl = `${gateway}/platform-mcp/v1/mcp`;
const bootstrapSecret = process.env.THINKLAB_BOOTSTRAP_SECRET;
if (!bootstrapSecret) { console.error('set THINKLAB_BOOTSTRAP_SECRET to the value the stack was started with'); process.exit(2); }

let checks = 0, failed = 0, answer;
function check(name, expected, actual) {
  checks++;
  const same = JSON.stringify(expected) === JSON.stringify(actual);
  if (!same) failed++;
  console.log(same ? `PASS  ${name}` : `FAIL  ${name} -> expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)?.slice(0, 500)}`);
  // What the assistant was told the last time says more than what the check looked at. There is never a key in it.
  if (!same && answer) console.log(`      the last answer of a tool: ${answer.slice(0, 1000)}`);
}

/** The gateway of the secured stack lets a burst of 5 through: over it, waits and asks again, as a client should. */
async function call(method, url, { token, body, headers = {} } = {}) {
  for (let attempt = 0; ; attempt++) {
    const response = await fetch(url, {
      method, signal: AbortSignal.timeout(20_000),
      headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...headers },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (response.status === 429 && attempt < 5) { await new Promise((done) => setTimeout(done, 1000)); continue; }
    const text = await response.text();
    let json; try { json = JSON.parse(text); } catch { json = undefined; }
    return { status: response.status, json, text };
  }
}

const ACCEPT = { Accept: 'application/json, text/event-stream' };
const rpc = (key, method, params = {}, headers = {}) => call('POST', mcpUrl, { token: key, body: { jsonrpc: '2.0', id: 1, method, params }, headers: { ...ACCEPT, ...headers } });
/** What a tool answers, or the whole message when it is not an answer. */
const ask = async (key, name, args = {}) => {
  const { json, text } = await rpc(key, 'tools/call', { name, arguments: args });
  answer = text;
  return json?.result?.structuredContent ?? json ?? text;
};

const auth = `${gateway}/party-authentication/v1`;
const password = 'A-genuinely-long-passphrase-1';
const form = await fetch(`${issuer}/token/service`, { method: 'POST', body: new URLSearchParams({ client_id: 'bootstrap', client_secret: bootstrapSecret }) });
const service = (await form.json()).accessToken;

async function organisation(name) {
  const taxIdentifier = String(Math.floor(Math.random() * 1e14)).padStart(14, '0');
  const { json } = await call('POST', `${gateway}/party-reference-data-directory/v1/initiate`, { token: service,
    body: { corporateName: name, tradeName: name, taxIdentifier, billing: { billingEmail: 'b@mcp.example', currency: 'USD', taxRegime: 'SIMPLES' } } });
  return json.id;
}

/** A person who signed in: { id, token }. */
async function person(organisationId, role) {
  const tenant = { 'X-Tenant-Id': organisationId };
  const email = `${role.toLowerCase()}.${randomUUID().slice(0, 8)}@mcp.example`;
  const { json } = await call('POST', `${auth}/initiate`, { token: service, headers: tenant, body: { fullName: `Test ${role}`, email, role } });
  await call('PUT', `${auth}/${json.id}/control/activate`, { token: service, headers: tenant });
  await call('PUT', `${auth}/${json.id}/credential/update`, { token: service, headers: tenant, body: { password } });
  const signedIn = await call('POST', `${auth}/session/initiate`, { body: { organisationId, email, password } });
  return { id: json.id, tenant, token: signedIn.json.accessToken };
}
/** The status, and what came with it when it is not the one of a creation: a check that fails says why. */
const creation = ({ status, text }) => (status === 201 ? 201 : `${status} ${text}`);
const newKey = (who, name) => call('POST', `${auth}/access-key/initiate`, { token: who.token, body: { name } });

console.log('== 1. People and their keys');
const [ours, theirs] = [await organisation('MCP Corp'), await organisation('Another Corp')];
const operator = await person(ours, 'OPERATOR');
const stranger = await person(theirs, 'OPERATOR');
const created = await newKey(operator, 'Claude Code');
check('an operator creates a key', [201, true], [created.status, created.json?.accessKey?.startsWith('tlk_')]);
const key = created.json.accessKey;
const strangerKey = (await newKey(stranger, 'Claude Code')).json.accessKey;
check('the list of keys never shows one', false, (await call('GET', `${auth}/access-key/retrieve`, { token: operator.token })).text.includes(key));
for (const role of ['REQUESTER', 'VIEWER']) check(`a ${role} has no key`, 403, (await newKey(await person(ours, role), 'x')).status);

console.log('== 2. The protocol');
check('an assistant that prefers the version without initialize is refused, so that it goes back', 400, (await rpc(key, 'server/discover', {}, { 'MCP-Protocol-Version': '2026-07-28' })).status);
const hello = await rpc(key, 'initialize', { protocolVersion: '2025-11-25', capabilities: {}, clientInfo: { name: 'mcp-smoke', version: '1' } });
check('it speaks the version of Claude Code', [200, '2025-11-25', 'thinklab'], [hello.status, hello.json?.result?.protocolVersion, hello.json?.result?.serverInfo?.name]);
const tools = (await rpc(key, 'tools/list')).json?.result?.tools ?? [];
check('its tools', ['asset_summary', 'search', 'what_a_failure_affects', 'what_is_broken'], tools.map((tool) => tool.name).sort());
check('every one says that it only reads', true, tools.every((tool) => tool.annotations?.readOnlyHint === true));

console.log('== 3. What is broken');
const as = (who, path, body) => call('POST', `${gateway}/${path}`, { token: who.token, body });
const mark = randomUUID().slice(0, 8);
const asset = async (name) => (await as(operator, 'it-asset-registry/v1/initiate', { name, category: 'SERVER', serialNumber: `SN-${name}` })).json?.id;
const [assetId, dependentId] = [await asset(`db-${mark}`), await asset(`portal-${mark}`)];
const policy = `Nightly ${randomUUID().slice(0, 8)}`;
const promised = await as(operator, 'it-backup-registry/v1/initiate', { name: policy, assetId, frequencyHours: 24, rpoHours: 48, rtoMinutes: 120, retentionDays: 30 });
check('a backup is promised', 201, creation(promised));
const ago = (hours) => new Date(Date.now() - hours * 3_600_000).toISOString();
const run = await as(operator, 'it-backup-registry/v1/run/initiate', { policyId: promised.json?.id, kind: 'BACKUP', outcome: 'SUCCEEDED', startedAt: ago(73), finishedAt: ago(72) });
check('and the last one is three days old, one more than the promise allows', 201, creation(run));
const broken = await ask(key, 'what_is_broken');
check('the assistant is told, with the asset', [1, policy, assetId], [broken.total, broken.promises?.[0]?.name, broken.promises?.[0]?.assetId]);
check('the eight registries answered', [8, []], [broken.answered?.length, broken.notAnswering]);
check('one registry can be asked alone', [1, ['it-backup-registry']], await ask(key, 'what_is_broken', { registry: 'it-backup-registry' }).then((a) => [a.total, a.answered]));
check('an argument that does not serve is refused with words', 'The limit must be between 1 and 200.', (await ask(key, 'what_is_broken', { limit: 0 })).error?.message);

console.log('== 4. Search, the summary of an asset and what its failure affects');
const incident = await as(operator, 'it-incident-management/v1/initiate', { title: `Slow ${mark}`, description: 'A word that stays inside', impact: 'HIGH', urgency: 'HIGH', requesterId: operator.id, affectedAssetIds: [assetId] });
check('an incident is opened about the asset', 201, creation(incident));
const article = await as(operator, 'it-knowledge-base/v1/initiate', { title: `Restart the database ${mark}`, body: `When ${mark} stops, restart it.`, category: 'OPS', keywords: [], visibility: 'INTERNAL' });
check('an article is written', 201, creation(article));
const reviewer = await person(ours, 'OPERATOR');
const move = (who, id, action) => call('PUT', `${gateway}/it-knowledge-base/v1/${id}/control/${action}`, { token: who.token });
check('a draft is not found', 0, (await ask(key, 'search', { text: mark })).articles?.length);
check('an article is reviewed by somebody else', [204, 204], [(await move(operator, article.json?.id, 'submit')).status, (await move(reviewer, article.json?.id, 'publish')).status]);
const found = await ask(key, 'search', { text: mark });
check('one text finds the assets and the published article, which says how it begins', [[dependentId, assetId].sort(), [article.json?.id], [`When ${mark} stops, restart it.`], []],
  [found.assets?.map((a) => a.id).sort(), found.articles?.map((a) => a.id), found.articles?.map((a) => a.excerpt), found.notAnswering]);
const summary = await ask(key, 'asset_summary', { assetId });
check('the summary has the asset, its incident and its promise', [`db-${mark}`, `Slow ${mark}`, policy, []],
  [summary.asset?.name, summary.openIncidents?.[0]?.title, summary.promises?.[0]?.name, summary.notAnswering]);
check('and not the text of the incident', false, JSON.stringify(summary).includes('stays inside'));
check('an asset that is not in the topology says so', [false, 0], await ask(key, 'what_a_failure_affects', { assetId }).then((a) => [a.inTopology, a.total]));
const node = async (id, label) => (await as(operator, 'it-topology-graph/v1/initiate', { nodeType: 'ASSET', externalId: id, label, attributes: {} })).json?.id;
const [database, portal] = [await node(assetId, `db-${mark}`), await node(dependentId, `portal-${mark}`)];
check('the portal depends on the database', 201, creation(await as(operator, 'it-topology-graph/v1/edge/initiate', { sourceNodeId: portal, targetNodeId: database, relationshipType: 'DEPENDS_ON' })));
check('so its failure hits the portal', [true, 1, dependentId, 1], await ask(key, 'what_a_failure_affects', { assetId }).then((a) => [a.inTopology, a.total, a.affected?.[0]?.id, a.affected?.[0]?.hops]));
check('and the failure of the portal hits nothing', [true, 0], await ask(key, 'what_a_failure_affects', { assetId: dependentId }).then((a) => [a.inTopology, a.total]));

console.log('== 5. Every question is on the ledger');
const ledger = async (who) => (await call('GET', `${gateway}/compliance-audit-ledger/v1/retrieve?actor=${operator.id}&limit=500`, { token: who.token })).json ?? [];
const recorded = (await ledger(operator)).filter((entry) => entry.source === 'platform-mcp');
check('who asked, with which key and what about, and whether it was answered', [`key=${created.json.id} outcome=answered`, 'platform-mcp'],
  [recorded.find((entry) => entry.action === 'MCP asset_summary' && entry.resourceId === assetId)?.detail, recorded[0]?.source]);
check('both searches are there', 2, recorded.filter((entry) => entry.action === 'MCP search').length);
check('and what was typed is not', false, JSON.stringify(recorded.filter((entry) => entry.action === 'MCP search')).includes(mark));

console.log('== 6. One organisation never sees another');
check('the key of another organisation finds nothing broken', [0, 8], await ask(strangerKey, 'what_is_broken').then((a) => [a.total, a.answered?.length]));
const forged = await rpc(strangerKey, 'tools/call', { name: 'what_is_broken', arguments: {} }, { 'X-Tenant-Id': ours, 'X-Executor': operator.id, 'X-Role': 'ADMIN' });
check('headers that say otherwise count for nothing', 0, forged.json?.result?.structuredContent?.total);

check('nor its assets', [0, 0], await ask(strangerKey, 'search', { text: mark }).then((a) => [a.assets?.length, a.articles?.length]));
check('an asset of another organisation is not there', 'There is no asset with this id.', (await ask(strangerKey, 'asset_summary', { assetId })).error?.message);
check('nor in the topology', false, (await ask(strangerKey, 'what_a_failure_affects', { assetId })).inTopology);

console.log('== 7. What a key does not open');
check('no key is a 401', 401, (await rpc(undefined, 'tools/list')).status);
check('a key nobody has is a 401', 401, (await rpc(`${key}x`, 'tools/list')).status);
check('a token is not a key', 401, (await rpc(operator.token, 'tools/list')).status);
check('a page in a browser is refused', 403, (await rpc(key, 'tools/list', {}, { Origin: 'https://example.com' })).status);
check('the key alone opens no registry', 401, (await call('GET', `${gateway}/it-asset-registry/v1/retrieve`, { token: key })).status);
check('the gateway does not exchange it', 404, (await call('POST', `${auth}/token/access-key`, { body: { accessKey: key } })).status);
const exchanged = (await call('POST', `${issuer}/token/access-key`, { body: { accessKey: key } })).json?.accessToken;
check('the token of the key reads', 200, (await call('GET', `${gateway}/it-asset-registry/v1/retrieve`, { token: exchanged })).status);
check('and does not write', 403, (await call('POST', `${gateway}/it-asset-registry/v1/initiate`, { token: exchanged, body: { name: 'x', category: 'SERVER', serialNumber: 'SN-MCP' } })).status);
check('nor creates another key', 403, (await newKey({ token: exchanged }, 'x')).status);

console.log('== 8. The real Claude Code');
if (process.env.CI || spawnSync('claude', ['--version']).status === 0) {
  // A home of its own, so that nothing of whoever runs this is read or changed.
  const home = mkdtempSync(join(tmpdir(), 'mcp-smoke-'));
  const claude = (...args) => spawnSync('claude', args, { cwd: home, env: { PATH: process.env.PATH, HOME: home, CLAUDE_CONFIG_DIR: join(home, '.claude') }, encoding: 'utf8', timeout: 60_000 });
  try {
    claude('mcp', 'add', '--scope', 'user', '--transport', 'http', 'thinklab', mcpUrl, '--header', `Authorization: Bearer ${key}`);
    const list = claude('mcp', 'list');
    check('it connects', true, /thinklab.*Connected/.test(list.stdout) || `${list.stdout}${list.stderr}`.replaceAll(key, '***'));
  } finally { rmSync(home, { recursive: true, force: true }); }
} else console.log('SKIP  there is no claude on the PATH');

console.log('== 9. A key that is over');
check('its owner cancels it', 204, (await call('PUT', `${auth}/access-key/${created.json.id}/control/revoke`, { token: operator.token })).status);
check('and it is a 401', 401, (await rpc(key, 'tools/list')).status);
const second = (await newKey(operator, 'Another')).json.accessKey;
check('a new one works', 200, (await rpc(second, 'tools/list')).status);
await call('PUT', `${auth}/${operator.id}/control/suspend`, { token: service, headers: operator.tenant });
check('until its owner is suspended', 401, (await rpc(second, 'tools/list')).status);
check('and the one of the other organisation goes on', 200, (await rpc(strangerKey, 'tools/list')).status);

console.log(`\n${checks} checks, ${failed} failed`);
process.exitCode = failed ? 1 : 0;
