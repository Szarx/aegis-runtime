import { closeSync, fstatSync, openSync, readFileSync } from 'node:fs'
import { parseArgs } from 'node:util'
import { diagnose, inspectionReport } from './diagnostics'
import { compare, report } from './compare'
import { importRuns, maxBytes, ImportError } from './import'

function readRun(path: string, selector?: string) {
  const file = openSync(path,'r')
  try {
    const stat = fstatSync(file)
    if (!stat.isFile() || stat.size > maxBytes) throw new ImportError('Expected a regular file up to 4 MiB.')
    const runs = importRuns(readFileSync(file))
    if (!selector && runs.length !== 1) throw new ImportError('Multiple traces. Specify --base-index and/or --candidate-index (1-based, oldest first).')
    const index = selector ?? '1'
    if (!/^[1-9][0-9]*$/.test(index) || !runs[Number(index)-1]) throw new ImportError('Invalid run index.')
    return runs[Number(index)-1]
  } finally { closeSync(file) }
}

function main() {
  const { values, positionals } = parseArgs({ allowPositionals:true, options:{
    inspect: { type:'boolean' }, 'max-repeat': { type:'string' },
    'base-index': { type:'string' }, 'candidate-index': { type:'string' },
    'max-slowdown': { type:'string' }, 'fail-on-error': { type:'boolean' },
    'fail-on-policy-change': { type:'boolean' }, help:{type:'boolean'},
  } })
  if (values.help) {
    console.log('aegis-compare.mjs --inspect TRACE.jsonl [--candidate-index N] [--max-repeat N] [--fail-on-error]')
    console.log('aegis-compare.mjs BASE.jsonl CANDIDATE.jsonl [--base-index N] [--candidate-index N] [--max-slowdown PERCENT] [--fail-on-error] [--fail-on-policy-change]')
    return 0
  }
  const limit = values['max-slowdown']
  if (values.inspect) {
    const cap = values['max-repeat']
    if (positionals.length !== 1 || values['base-index'] !== undefined || limit !== undefined || values['fail-on-policy-change'] ||
        (cap !== undefined && !/^[1-9][0-9]{0,5}$/.test(cap))) throw new Error()
    const run = readRun(positionals[0], values['candidate-index'])
    const diagnostics = diagnose(run)
    console.log(inspectionReport(run, diagnostics))
    if ((cap !== undefined || values['fail-on-error']) && diagnostics.incomplete)
      throw new ImportError('Unresolved parents or cycles. Check the input before enforcing thresholds.')
    if (cap !== undefined && diagnostics.longest > Number(cap)) {
      console.error('Aegis check failed: serial tool calls')
      return 1
    }
    return values['fail-on-error'] && run.trace.status === 'ERROR' ? 1 : 0
  }
  if (values['max-repeat'] !== undefined || positionals.length !== 2 || (limit !== undefined && !/^(0|[1-9][0-9]{0,5})$/.test(limit))) throw new Error()
  const result = compare(readRun(positionals[0], values['base-index']), readRun(positionals[1], values['candidate-index']))
  console.log(report(result))
  const reasons = []
  if (limit !== undefined && result.before.time === 0n) throw new ImportError('Cannot check relative time against a zero duration.')
  if ((limit !== undefined || values['fail-on-error'] || values['fail-on-policy-change']) && result.broken)
    throw new ImportError('Unresolved parents or cycles. Check the input before enforcing thresholds.')
  if (limit !== undefined && result.delta * 100n > result.before.time * BigInt(limit)) reasons.push('duration')
  if (values['fail-on-error'] && result.after.errors) reasons.push('candidate ERROR spans')
  if (values['fail-on-policy-change'] && result.policies) reasons.push('governance change')
  if (reasons.length) console.error('Aegis check failed: ' + reasons.join(', '))
  return reasons.length ? 1 : 0
}

try { process.exitCode = main() }
catch (e) {
  console.error(e instanceof ImportError ? e.message : 'Could not compare. Check input files and --help.')
  process.exitCode = 2
}
