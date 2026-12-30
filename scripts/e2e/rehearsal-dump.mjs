import { readdirSync, readFileSync } from 'node:fs';
const dir = process.argv[2];
const body = (r) => (r?.stream ? Buffer.from(r.stream.data ?? r.stream).toString('utf8') : '');
for (const f of readdirSync(dir).filter((n) => n.endsWith('.json'))) {
  const common = f.endsWith('.common.json');
  for (const { item, response, request } of JSON.parse(readFileSync(`${dir}/${f}`, 'utf8')).run.executions) {
    if (!response || (!common && response.code < 400)) continue;
    let p = {}; try { p = JSON.parse(body(response)); } catch { p = { detail: `NOT JSON ${body(response).slice(0, 80)}` }; }
    const h = response.header.find((x) => x.key.toLowerCase() === 'content-type')?.value;
    const tid = response.header.find((x) => x.key.toLowerCase() === 'x-trace-id')?.value;
    console.log('DUMP\t' + [f.replace(/^micronaut-|(-service)?(\.common)?\.json$/g, ''), common ? 'C' : 'S', response.code, p.status, p.error_code, h, ['type', 'title', 'detail', 'instance', 'timestamp', 'trace_id'].filter((k) => p?.[k] === undefined || p[k] === null).join(','), request.method, '/' + request.url.path.join('/'), String(p.detail ?? '').slice(0, 170).replace(/\s+/g, ' '), item.name.slice(0, 160), tid && p.trace_id ? tid === p.trace_id : ''].join('\t'));
  }
}
