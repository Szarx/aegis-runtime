// Exercise the distributable files without importing application state.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { spawnSync } from 'node:child_process'
import { mkdtempSync, readFileSync, writeFileSync, unlinkSync, rmdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const html = readFileSync('build/aegis-lab.html','utf8')
const script = html.match(/<script>([\s\S]+)<\/script>/)[1]
assert.ok(html.includes("script-src 'sha256-" + createHash('sha256').update(script).digest('base64') + "'"))
assert.ok(html.includes("connect-src 'none'"))
assert.ok(html.includes("Third-party notices"))
assert.doesNotMatch(html, /<script[^>]+src=/i)

const folder = mkdtempSync(join(tmpdir(),'aegis-lab-'))
const path = join(folder,'synthetic.jsonl')
const data = [1,2].map(i => JSON.stringify({
  schema_version:'aegis.span.v1', trace_id:String(i).repeat(32), span_id:'1'.repeat(16), parent_span_id:null,
  name:'invoke_agent private-agent', kind:'INTERNAL', start_time_unix_nano:100, end_time_unix_nano:200 + (i-1)*25,
  status:i===1 ? 'UNSET' : 'ERROR', scope:{name:'aegis'}, resource:{'service.name':'private-service'}, events:[],
  attributes:{'gen_ai.operation.name':'invoke_agent','gen_ai.agent.name':'private-agent','aegis.mapping.version':'aegis.genai.v1'},
})).join('\n')
const run = (...args) => spawnSync(process.execPath,['build/aegis-compare.mjs',path,path,'--base-index','1','--candidate-index','2',...args],{encoding:'utf8'})
writeFileSync(path,data)
try {
  const inspect = (...args) => spawnSync(process.execPath,['build/aegis-compare.mjs','--inspect',path,'--candidate-index','2',...args],{encoding:'utf8'})
  const single = inspect('--max-repeat','2')
  assert.equal(single.status,0)
  assert.match(single.stdout,/Run diagnostics/)
  assert.doesNotMatch(single.stdout,/private|synthetic.jsonl|22222222/)
  assert.equal(inspect('--fail-on-error').status,1)
  assert.equal(inspect('--max-repeat','0').status,2)
  assert.equal(inspect('--max-slowdown','2').status,2)
  const result = run('--max-slowdown','25')
  assert.equal(result.status,0)
  assert.match(result.stdout,/\+25 ns/)
  assert.doesNotMatch(result.stdout,/private|synthetic.jsonl/)
  assert.equal(run('--max-slowdown','24').status,1)
  assert.equal(run('--fail-on-error').status,1)
  assert.equal(run('--fail-on-policy-change').status,0)
  assert.equal(run('--max-slowdown','-1').status,2)
} finally {
  unlinkSync(path)
  rmdirSync(folder)
}
