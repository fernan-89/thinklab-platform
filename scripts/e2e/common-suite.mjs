// The rules that are the same for every service, checked on every route the service's own Postman suite reaches (docs/adr/002).
//
//   node common-suite.mjs SERVICE BASE_URL RUN OUT [RULES]   writes the common suite of one service
//   node common-suite.mjs --results SERVICE RUN              says what failed in a run of it, a line for each check
//
//   SERVICE   the name in scripts/stack/services.sh
//   BASE_URL  where the service answers; its OpenAPI document is read from there
//   RUN       the JSON report of newman (--reporters json): of the service's own suite, just run, or of the common one with --results
//   OUT       where to write the common suite, a Postman collection to run with newman (or to open in Postman)
//   RULES     common-suite.json, beside this file by default: who answers only to the staff, and what is an exception and why
//
// Each request the service accepted (2xx) in its own suite is repeated with one thing wrong, and has to be refused: as another organisation,
// with an id nobody has, with an id that is not one, without the organisation, without who is asking, as a requester. The requests are the ones
// newman sent, with the ids of that run, so there is no second description of the service to keep: a route that enters the suite of the service
// enters here. A route the service publishes and its suite never gets accepted is an error, unless RULES says why. So is one that needs no
// organisation. Every refusal, in the suite of the service and in this one, has to be a problem document.
import { randomUUID } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const UUIDS = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi;
const NOBODY = '00000000-0000-0000-0000-000000000000';
const INFRASTRUCTURE = new Set(['health', 'prometheus', 'swagger-ui', 'swagger']);
const PER_REQUEST = new Set(['traceparent', 'x-trace-id']);
const PROMISES_LIMITS = [['changedWithinDays', '0'], ['changedWithinDays', '366'], ['limit', '0'], ['limit', '1001']];

const header = (request, name) => request.headers.find((h) => h.key.toLowerCase() === name.toLowerCase())?.value;
const withHeader = (request, name, value) => ({
  ...request, headers: [...request.headers.filter((h) => h.key.toLowerCase() !== name.toLowerCase()), ...(value === undefined ? [] : [{ key: name, value }])],
});
const withSegment = (request, index, value) => ({ ...request, path: request.path.map((segment, i) => (i === index ? value : segment)) });
const idsOf = (request) => request.path.flatMap((segment, i) => (UUID.test(segment) ? [i] : []));
const fits = (pattern, route) => pattern.length === route.length && pattern.every((segment, i) => segment === route[i] || segment === '{}');

/** The published route a request went to: the same one or, where the address takes any word, `GET /status/{}` for `GET /status/ACTIVE`. */
const publishedFor = (route, published) => (published.includes(route) ? route : published.find((p) => fits(p.split('/'), route.split('/'))));
const because = (words) => `pm.test('It says why: ${words}', () => pm.expect(pm.response.json().detail).to.include('${words}'));`;
const NO_SUCH_ITEM = "pm.test('It is the item that is not there, not the address', () => pm.expect(pm.response.json().error_code).to.not.match(/^ERR-HTTP/));";
const templateOf = (path) => `/${path.map((segment) => (UUID.test(segment) || /^\{.*\}$/.test(segment) ? '{}' : segment)).join('/')}`;

/** The requests of a newman run that this service accepted, one per route: the one with the fewest query parameters, the first of them. */
export function acceptedRequests(run, baseUrl) {
  const { hostname, port } = new URL(baseUrl);
  const routes = new Map();
  for (const { request, response } of run.run.executions) {
    if (!response || response.code < 200 || response.code > 299) continue;
    if (request.url.host.join('.') !== hostname || (request.url.port ?? '80') !== (port || '80') || INFRASTRUCTURE.has(request.url.path[0])) continue;
    const accepted = {
      method: request.method, path: request.url.path, query: request.url.query.filter((q) => !q.disabled).map(({ key, value }) => ({ key, value })),
      headers: request.header.filter((h) => (!h.system || h.key === 'Content-Type') && !PER_REQUEST.has(h.key.toLowerCase())).map(({ key, value }) => ({ key, value })),
      body: request.body?.raw, answer: answerOf(response),
    };
    accepted.route = `${accepted.method} ${templateOf(accepted.path)}`;
    const known = routes.get(accepted.route);
    if (!known || accepted.query.length < known.query.length) routes.set(accepted.route, accepted);
  }
  return [...routes.values()];
}

/** Every common rule that applies to one accepted request: [{ rule, name, request, expect, test }]. */
export function checksOf(accepted, staffOnly, stranger = randomUUID()) {
  const checks = [];
  const add = (rule, name, request, expect, test = []) => checks.push({ rule, route: accepted.route, name: `${accepted.route} - ${name}`, request, expect, test });
  const ids = idsOf(accepted);
  const organisation = header(accepted, 'X-Tenant-Id');
  const writes = accepted.method !== 'GET';

  if (organisation && ids.length) add('other-organisation', 'another organisation finds nothing', withHeader(accepted, 'X-Tenant-Id', stranger), 404, [NO_SUCH_ITEM]);
  if (organisation && !ids.length && !writes) {
    const ours = [...new Set(accepted.answer.match(UUIDS) ?? [])].slice(0, 50);
    add('other-organisation', 'another organisation sees nothing of ours', withHeader(accepted, 'X-Tenant-Id', stranger), [200, 404],
      [`pm.test('Nothing of ours', () => pm.expect(${JSON.stringify(ours)}.filter((id) => pm.response.text().includes(id))).to.be.empty);`]);
  }
  ids.forEach((index, n) => {
    const which = ids.length > 1 ? ` (id ${n + 1} of ${ids.length})` : '';
    add('unknown-id', `an id nobody has${which}`, withSegment(accepted, index, NOBODY), 404, [NO_SUCH_ITEM]);
    add('malformed-id', `an id that is not one${which}`, withSegment(accepted, index, 'not-a-uuid'), 400, [because('not in the format')]);
  });
  // Also when the accepted request had none: a route that answers without an organisation has to be an exception, with its reason.
  add('no-organisation', 'without the organisation', withHeader(accepted, 'X-Tenant-Id'), 400, [because('X-Tenant-Id')]);
  if (organisation) add('malformed-organisation', 'an organisation that is not an id', withHeader(accepted, 'X-Tenant-Id', 'not-a-uuid'), 400, [because('not in the format')]);
  if (writes && header(accepted, 'X-Executor')) add('no-executor', 'without who is asking', withHeader(accepted, 'X-Executor'), 400, [because('X-Executor')]);
  if (staffOnly) add('requester', 'a requester is refused', withHeader(accepted, 'X-Role', 'REQUESTER'), 403);
  if (accepted.path.at(-2) === 'promises') {
    for (const [key, value] of PROMISES_LIMITS) add('promises-limits', `${key}=${value}`, { ...accepted, query: [{ key, value }] }, 400);
  }
  return checks;
}

/** Nothing is deleted on this platform: one DELETE for each kind of item, on the address of an item that exists. */
export function deletesOf(requests) {
  const items = new Map();
  for (const request of requests) {
    for (const index of idsOf(request)) {
      const path = request.path.slice(0, index + 1);
      if (!items.has(templateOf(path))) items.set(templateOf(path), { ...request, method: 'DELETE', path, query: [], body: undefined });
    }
  }
  return [...items].map(([template, request]) => ({ rule: 'no-delete', route: `DELETE ${template}`, name: `DELETE ${template} - nothing is deleted`, request, expect: [404, 405], test: [] }));
}

const status = (expect) => [expect].flat();
const infrastructure = [
  ['health', ['health'], ["pm.test('It is UP', () => pm.expect(pm.response.json().status).to.eql('UP'));"]],
  ['liveness', ['health', 'liveness'], ["pm.test('It is alive (UNKNOWN when nothing takes part)', () => pm.expect(['UP', 'UNKNOWN']).to.include(pm.response.json().status));"]],
  ['readiness', ['health', 'readiness'], ["pm.test('It is ready', () => pm.expect(pm.response.json().status).to.eql('UP'));"]],
  ['metrics', ['prometheus'], ["pm.test('It has the metrics of the JVM', () => pm.expect(pm.response.text()).to.include('jvm_memory'));"]],
  ['documentation', ['swagger-ui', 'index.html'], ["pm.test('It is the page of the API', () => pm.expect(pm.response.text()).to.include('swagger-ui'));"]],
].map(([rule, path, test]) => ({ rule, route: `GET /${path.join('/')}`, name: `GET /${path.join('/')}`, request: { method: 'GET', path, query: [], headers: [] }, expect: 200, test }));

/**
 * The checks with the exceptions of RULES applied. An exception that says what the service answers instead is still checked, so it cannot
 * outlive its reason; one that says nothing leaves the check out. `unused` has a line for each route of an exception that applies to nothing.
 */
export function applyExceptions(checks, exceptions) {
  const used = new Set();
  const result = checks.map((check) => {
    const exception = exceptions.find((e) => e.rule === check.rule && e.routes.includes(check.route));
    if (!exception) return check;
    used.add(`${exception.rule} on ${check.route}`);
    return exception.answers === undefined ? null : { ...check, name: `${check.name} (exception: ${exception.why})`, expect: exception.answers, test: [] };
  }).filter(Boolean);
  return { checks: result, unused: exceptions.flatMap((e) => e.routes.map((route) => `${e.rule} on ${route}`)).filter((e) => !used.has(e)) };
}

/** The routes of an OpenAPI document as Micronaut writes it: `METHOD /path/{}`, without a YAML library. */
export function publishedRoutes(yaml) {
  const routes = [];
  let path = null, inPaths = false;
  for (const line of yaml.split(/\r?\n/)) {
    if (/^\S/.test(line)) inPaths = line.startsWith('paths:');
    if (!inPaths) continue;
    const address = /^ {2}['"]?(\/[^'"]*?)['"]?:\s*$/.exec(line);
    if (address) path = address[1];
    const method = /^ {4}(get|post|put|patch|delete):\s*$/.exec(line);
    if (method && path) routes.push(`${method[1].toUpperCase()} ${templateOf(path.split('/').slice(1))}`);
  }
  return routes;
}

export function collectionOf(service, baseUrl, checks) {
  const { protocol, hostname, port } = new URL(baseUrl);
  const items = checks.map(({ name, request, expect, test }) => ({
    name,
    event: [{ listen: 'test', script: { type: 'text/javascript', exec: [
      `pm.test('Status is ${status(expect).join(' or ')}', () => pm.expect(${JSON.stringify(status(expect))}).to.include(pm.response.code));`, ...test] } }],
    request: {
      method: request.method, header: request.headers, ...(request.body === undefined ? {} : { body: { mode: 'raw', raw: request.body } }),
      url: { protocol: protocol.slice(0, -1), host: hostname.split('.'), ...(port ? { port } : {}), path: request.path, query: request.query },
    },
  }));
  return { info: { name: `Common rules - ${service}`, schema: 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json' }, item: items };
}

async function openApiOf(baseUrl) {
  const page = await (await fetch(`${baseUrl}/swagger-ui/index.html`)).text();
  const document = /["'](\/swagger\/[^"']+\.ya?ml)["']/.exec(page)?.[1];
  if (!document) throw new Error(`${baseUrl}/swagger-ui/index.html does not name an OpenAPI document`);
  return (await fetch(baseUrl + document)).text();
}

export async function build(service, baseUrl, run, rules, readOpenApi = openApiOf) {
  const own = rules.exceptions.filter((e) => e.service === service);
  const requests = acceptedRequests(run, baseUrl);
  const all = [...infrastructure, ...requests.flatMap((r) => checksOf(r, rules.staffOnly.includes(service))), ...deletesOf(requests)];
  const { checks, unused } = applyExceptions(all, own);
  const problems = unused.map((e) => `the exception ${e} applies to nothing: take it out of common-suite.json`);

  const published = publishedRoutes(await readOpenApi(baseUrl));
  const reached = new Set(requests.map((r) => publishedFor(r.route, published)));
  const known = rules.notReached.filter((r) => r.service === service).flatMap((r) => r.routes);
  const notes = [];
  problems.push(...malformedRefusals(run));
  for (const route of published) {
    const isReached = reached.has(route);
    if (!isReached && !known.includes(route)) problems.push(`no request to ${route} is accepted in the suite of the service: add one, or say why in common-suite.json`);
    // Not a failure: the suite is in another repository, and its change arrives first.
    if (isReached && known.includes(route)) notes.push(`${route} is reached now: take it out of notReached in common-suite.json`);
  }
  for (const route of known) if (!published.includes(route)) problems.push(`the service does not publish ${route}: take it out of notReached in common-suite.json`);
  return { collection: collectionOf(service, baseUrl, checks), checks, problems, notes, reached: requests.length, published: published.length };
}

const answerOf = (response) => (response?.stream ? Buffer.from(response.stream.data ?? response.stream).toString('utf8') : '');

const PROBLEM_MEMBERS = ['type', 'title', 'detail', 'instance', 'timestamp', 'trace_id'];

/** What is wrong with a refusal as a problem document (RFC 7807, as the kit writes it), or null when nothing is. */
function malformation({ code, header: headers = [], stream }) {
  let problem;
  try { problem = JSON.parse(answerOf({ stream })); } catch { return 'it is not JSON'; }
  const type = headers.find((h) => h.key.toLowerCase() === 'content-type')?.value ?? '';
  if (!/^application\/(problem\+)?json\b/.test(type)) return `its content type is ${type || 'missing'}`;
  if (problem?.status !== code) return `its status is ${problem?.status}`;
  if (/^ERR-[A-Z]+-00(\d{3})$/.exec(problem.error_code)?.[1] !== String(code)) return `its error_code is ${problem.error_code}`;
  const missing = PROBLEM_MEMBERS.filter((member) => typeof problem[member] !== 'string' || !problem[member]);
  return missing.length ? `it has no ${missing.join(', ')}` : null;
}

/** One line for each refusal (400 and up) of a run that is not a problem document. */
export function malformedRefusals(run) {
  return run.run.executions.flatMap(({ item, request, response }) => {
    const wrong = response?.code >= 400 && request.method !== 'HEAD' ? malformation(response) : null;
    return wrong ? [`${item.name}: it answered ${response.code}, and ${wrong}: ${answerOf(response).slice(0, 300)}`] : [];
  });
}

/** One line for each request of a run with an assertion that failed, or with no answer. */
export function failuresOf(run) {
  return run.run.executions.flatMap(({ item, response, assertions = [], requestError }) => {
    const failed = assertions.filter((a) => a.error).map((a) => a.assertion);
    if (!failed.length && response) return [];
    return [`${item.name}: ${response ? `${failed.join('; ')}, and it answered ${response.code} ${answerOf(response).slice(0, 300)}` : `no answer (${requestError?.message ?? requestError?.code ?? 'unknown'})`}`];
  });
}

function results([service, runFile]) {
  const run = JSON.parse(readFileSync(runFile, 'utf8'));
  const failures = [...failuresOf(run), ...malformedRefusals(run)];
  console.log(`${service}: ${run.run.executions.length} common checks, ${failures.length} failed`);
  for (const failure of failures) console.log(`  FAILED ${service}: ${failure}`);
  if (failures.length || !run.run.executions.length) process.exitCode = 1;
}

if (process.argv[2] === '--results') results(process.argv.slice(3));
else if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [service, baseUrl, runFile, out, rulesFile = join(dirname(fileURLToPath(import.meta.url)), 'common-suite.json')] = process.argv.slice(2);
  if (!out) { console.error('usage: node common-suite.mjs SERVICE BASE_URL RUN OUT [RULES]'); process.exit(2); }
  const result = await build(service, baseUrl, JSON.parse(readFileSync(runFile, 'utf8')), JSON.parse(readFileSync(rulesFile, 'utf8')));
  writeFileSync(out, JSON.stringify(result.collection, null, 2));
  console.log(`${service}: ${result.checks.length} common checks on ${result.reached} routes (the service publishes ${result.published})`);
  for (const note of result.notes) console.log(`  note ${service}: ${note}`);
  for (const problem of result.problems) console.log(`  PROBLEM ${service}: ${problem}`);
  if (result.problems.length) process.exitCode = 1;
}
