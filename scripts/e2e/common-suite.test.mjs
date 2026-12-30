// node --test scripts/e2e/common-suite.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { acceptedRequests, applyExceptions, build, checksOf, collectionOf, deletesOf, failuresOf, malformedRefusals, publishedRoutes } from './common-suite.mjs';

const BASE = 'http://localhost:8108';
const ITEM = '11111111-1111-4111-8111-111111111111', PART = '22222222-2222-4222-8222-222222222222', OURS = '33333333-3333-4333-8333-333333333333';
const stream = (text) => ({ type: 'Buffer', data: [...Buffer.from(text)] });
const sent = (method, path, { headers = { 'X-Tenant-Id': OURS, 'X-Executor': 'me' }, query = [], code = 200, answer = '{}', body, port = '8108', name = path } = {}) => ({
  item: { name },
  request: {
    method, url: { host: ['localhost'], port, path: path.slice(1).split('/'), query }, body: body && { mode: 'raw', raw: body },
    header: [...Object.entries(headers).map(([key, value]) => ({ key, value })), { key: 'traceparent', value: 'x' }, { key: 'Host', value: 'localhost', system: true }],
  },
  response: { code, stream: stream(answer) },
});
const run = (...executions) => ({ run: { executions } });
const rules = (more = {}) => ({ staffOnly: [], exceptions: [], notReached: [], ...more });
const yaml = (...paths) => `openapi: 3.0.1\npaths:\n${paths.map(([path, method]) => `  ${path}:\n    ${method}:\n      tags: x\n`).join('')}components:\n  /not/a/path:\n    get:\n`;
const summary = (checks) => checks.map((c) => `${c.rule} ${c.expect}`);

test('takes the accepted requests of the service, one for each route, without what belongs to one request', () => {
  const requests = acceptedRequests(run(
    sent('GET', '/health'),
    sent('POST', '/r/v1/initiate', { code: 201, body: '{"a":1}' }),
    sent('POST', '/r/v1/initiate', { code: 400 }),
    sent('GET', '/r/v1/retrieve', { query: [{ key: 'status', value: 'ACTIVE' }] }),
    sent('GET', '/r/v1/retrieve', { answer: 'plain' }),
    sent('GET', `/r/v1/${ITEM}/retrieve`), sent('GET', `/r/v1/${PART}/retrieve`),
    sent('POST', '/other/v1/initiate', { port: '8093' }),
    { ...sent('GET', '/r/v1/lost'), response: undefined },
  ), BASE);
  assert.deepEqual(requests.map((r) => r.route), ['POST /r/v1/initiate', 'GET /r/v1/retrieve', 'GET /r/v1/{}/retrieve']);
  assert.deepEqual(requests[0].headers.map((h) => h.key), ['X-Tenant-Id', 'X-Executor']);
  assert.equal(requests[0].body, '{"a":1}');
  assert.equal(requests[1].answer, 'plain');
  assert.equal(requests[2].path[2], ITEM);
});

test('a read of one item is refused to another organisation, for an id nobody has and for one that is not an id', () => {
  const [read] = acceptedRequests(run(sent('GET', `/r/v1/${ITEM}/part/${PART}/retrieve`)), BASE);
  const checks = checksOf(read, false, 'stranger');
  assert.deepEqual(summary(checks), ['other-organisation 404', 'unknown-id 404', 'malformed-id 400', 'unknown-id 404', 'malformed-id 400', 'no-organisation 400', 'malformed-organisation 400']);
  assert.equal(checks[0].request.headers.find((h) => h.key === 'X-Tenant-Id').value, 'stranger');
  assert.deepEqual(checks[3].request.path, ['r', 'v1', ITEM, 'part', '00000000-0000-0000-0000-000000000000', 'retrieve']);
  assert.equal(checks[5].request.headers.some((h) => h.key === 'X-Tenant-Id'), false);
  assert.equal(read.path[2], ITEM, 'the accepted request is left alone');
});

test('a list shows another organisation nothing of ours', () => {
  const [list] = acceptedRequests(run(sent('GET', '/r/v1/retrieve', { answer: JSON.stringify([{ id: ITEM }, { id: ITEM }]) })), BASE);
  const [check] = checksOf(list, false);
  assert.deepEqual(check.expect, [200, 404]);
  assert.ok(check.test[0].includes(`["${ITEM}"]`));
});

test('a write needs who is asking, and is not repeated as another organisation when it names no item', () => {
  const [create] = acceptedRequests(run(sent('POST', '/r/v1/initiate', { code: 201 })), BASE);
  assert.deepEqual(summary(checksOf(create, false)), ['no-organisation 400', 'malformed-organisation 400', 'no-executor 400']);
});

test('a route that is accepted without an organisation is checked too, so it fails until it is an exception', () => {
  const [open] = acceptedRequests(run(sent('POST', '/r/v1/login', { headers: {} })), BASE);
  assert.deepEqual(summary(checksOf(open, false)), ['no-organisation 400']);
});

test('a service of the staff refuses a requester on every route, and the promises have limits', () => {
  const [promises] = acceptedRequests(run(sent('GET', '/r/v1/promises/retrieve')), BASE);
  const checks = checksOf(promises, true);
  assert.equal(checks.find((c) => c.rule === 'requester').expect, 403);
  assert.deepEqual(checks.filter((c) => c.rule === 'promises-limits').map((c) => c.request.query[0]),
    [{ key: 'changedWithinDays', value: '0' }, { key: 'changedWithinDays', value: '366' }, { key: 'limit', value: '0' }, { key: 'limit', value: '1001' }]);
});

test('one DELETE for each kind of item', () => {
  const requests = acceptedRequests(run(sent('GET', `/r/v1/${ITEM}/retrieve`), sent('PUT', `/r/v1/${ITEM}/update`), sent('GET', `/r/v1/${ITEM}/part/${PART}/retrieve`)), BASE);
  assert.deepEqual(deletesOf(requests).map((c) => c.route), ['DELETE /r/v1/{}', 'DELETE /r/v1/{}/part/{}']);
});

test('an exception says what the service answers instead, or leaves the check out, and one that applies to nothing is told', () => {
  const checks = checksOf(acceptedRequests(run(sent('GET', `/r/v1/${ITEM}/retrieve`)), BASE)[0], false);
  const route = 'GET /r/v1/{}/retrieve';
  const { checks: left, unused } = applyExceptions(checks, [
    { rule: 'no-organisation', routes: [route], answers: 200, why: 'public' }, { rule: 'other-organisation', routes: [route, 'GET /r/v1/gone'], why: 'shared' },
  ]);
  assert.deepEqual(summary(left), ['unknown-id 404', 'malformed-id 400', 'no-organisation 200', 'malformed-organisation 400']);
  assert.match(left[2].name, /exception: public/);
  assert.deepEqual(left[2].test, []);
  assert.deepEqual(unused, ['other-organisation on GET /r/v1/gone']);
});

test('reads the routes of an OpenAPI document', () => {
  assert.deepEqual(publishedRoutes(yaml(['/r/v1/initiate', 'post'], ['/r/v1/{id}/part/{partId}/retrieve', 'get'])), ['POST /r/v1/initiate', 'GET /r/v1/{}/part/{}/retrieve']);
});

test('a published route that is never accepted is a problem, unless the rules say why, and a reason that is out of date is told', async () => {
  const builtWith = (notReached, exceptions = []) => build('it-r', BASE, run(sent('GET', '/r/v1/status/ACTIVE/retrieve')), rules({ notReached, exceptions }),
    async () => yaml(['/r/v1/status/{status}/retrieve', 'get'], ['/r/v1/{id}/close', 'put']));
  const known = (...routes) => ({ service: 'it-r', routes, why: 'needs a day to pass' });
  assert.match((await builtWith([])).problems[0], /no request to PUT \/r\/v1\/\{\}\/close is accepted/);
  const { problems, notes, reached, published } = await builtWith([known('PUT /r/v1/{}/close')]);
  assert.deepEqual([problems, notes, reached, published], [[], [], 1, 2]);
  assert.match((await builtWith([known('PUT /r/v1/{}/close', 'GET /r/v1/status/{}/retrieve')])).notes[0], /is reached now/);
  const list = await build('it-r', BASE, run(sent('GET', '/r/v1/rule/retrieve')), rules(), async () => yaml(['/r/v1/{id}/retrieve', 'get'], ['/r/v1/rule/retrieve', 'get']));
  assert.match(list.problems[0], /no request to GET \/r\/v1\/\{\}\/retrieve is accepted/, 'a word of the address is not an id');
  assert.match((await builtWith([known('PUT /r/v1/{}/close', 'GET /r/v1/gone')])).problems[0], /does not publish GET \/r\/v1\/gone/);
  assert.match((await builtWith([known('PUT /r/v1/{}/close')], [{ service: 'it-r', rule: 'requester', routes: ['GET /x'], why: '' }])).problems[0], /requester on GET \/x applies to nothing/);
  assert.deepEqual((await builtWith([known('PUT /r/v1/{}/close'), { service: 'another', routes: ['GET /x'], why: '' }])).problems, []);
});

test('the rules of the platform name each exception once, with its reason', () => {
  const { exceptions, notReached } = JSON.parse(readFileSync(new URL('./common-suite.json', import.meta.url)));
  for (const entry of [...exceptions, ...notReached]) assert.ok(entry.why && entry.service && entry.routes.length, JSON.stringify(entry));
  const keys = [...exceptions, ...notReached].flatMap((e) => e.routes.map((route) => `${e.service} ${e.rule} ${route}`));
  assert.equal(new Set(keys).size, keys.length);
});

test('writes a Postman collection', () => {
  const [create] = acceptedRequests(run(sent('POST', '/r/v1/initiate', { code: 201, body: '{}' })), BASE);
  const collection = collectionOf('it-r', BASE, [...checksOf(create, false), ...deletesOf([])]);
  const [first] = collection.item;
  assert.equal(first.name, 'POST /r/v1/initiate - without the organisation');
  assert.deepEqual(first.request.url, { protocol: 'http', host: ['localhost'], port: '8108', path: ['r', 'v1', 'initiate'], query: [] });
  assert.deepEqual(first.request.body, { mode: 'raw', raw: '{}' });
  assert.equal(first.event[0].script.exec[0], "pm.test('Status is 400', () => pm.expect([400]).to.include(pm.response.code));");
});

test('a refusal is a problem document, with the status and the code of its answer', () => {
  const problem = { type: 't', title: 'Not Found', status: 404, error_code: 'ERR-ABC-00404', detail: 'd', instance: '/r', timestamp: 'now', trace_id: 'x' };
  const refusal = (body, { code = 404, type = 'application/json', method = 'GET' } = {}) => {
    const execution = sent(method, '/r', { code, answer: typeof body === 'string' ? body : JSON.stringify(body) });
    execution.response.header = type ? [{ key: 'Content-Type', value: type }] : [];
    return malformedRefusals(run(execution));
  };
  assert.deepEqual(refusal(problem), []);
  assert.deepEqual(refusal(problem, { type: 'application/problem+json; charset=utf-8' }), []);
  assert.deepEqual(refusal('{}', { code: 200 }), []);
  assert.deepEqual(refusal('', { method: 'HEAD' }), []);
  assert.deepEqual(malformedRefusals(run({ ...sent('GET', '/r'), response: undefined })), []);
  assert.match(refusal('<html>')[0], /^\/r: it answered 404, and it is not JSON: <html>/);
  assert.match(refusal(problem, { type: 'text/html' })[0], /content type is text\/html/);
  assert.match(refusal(problem, { type: null })[0], /content type is missing/);
  assert.match(refusal(null)[0], /status is undefined/);
  assert.match(refusal(problem, { code: 409 })[0], /status is 404/);
  assert.match(refusal({ ...problem, error_code: 'ERR-ABC-00409' })[0], /error_code is ERR-ABC-00409/);
  assert.match(refusal({ ...problem, detail: '', trace_id: null })[0], /it has no detail, trace_id/);
});

test('says what failed, with the answer', () => {
  const good = { ...sent('GET', '/a'), assertions: [{ assertion: 'Status is 200' }] };
  const bad = { ...sent('GET', '/b', { code: 500, answer: 'oops' }), assertions: [{ assertion: 'Status is 404', error: {} }] };
  const lost = { ...sent('GET', '/c'), response: undefined, requestError: { code: 'ECONNREFUSED' } };
  assert.deepEqual(failuresOf(run(good, bad, lost)), ['/b: Status is 404, and it answered 500 oops', '/c: no answer (ECONNREFUSED)']);
});
