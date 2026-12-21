import { it, expect } from 'vitest'
import { stringify } from 'lossless-json'
import { ComparisonReader, comparisonIds } from '../src/lab/online'
import { sampleRuns } from '../src/lab/sample'

const [a,b] = sampleRuns()
const ids = [a.trace.trace_id,b.trace.trace_id]
const route = '#/compare/' + ids.join('/')
const response = (index: number) => new Response(stringify([a,b][index]))

it('accepts only two different trace IDs and excludes credentials or query fragments', () => {
  expect(comparisonIds(route)).toEqual(ids)
  for (const hash of [route + '?x=1',route.replace(ids[1],ids[0]),route.replace(ids[0],'0'.repeat(32)),route + '/'])
    expect(comparisonIds(hash)).toBeUndefined()
})

it('performs two scoped reads and preserves the order of selection', async () => {
  const requests: RequestInit[] = []
  const reader = new ComparisonReader(async (url,init) => {
    requests.push(init!)
    return response(ids.indexOf(String(url).split('/').pop()!))
  })
  const runs = await reader.load(ids.slice().reverse(),'synthetic')
  expect(runs?.map(r => r.trace.trace_id)).toEqual(ids.slice().reverse())
  expect(requests).toHaveLength(2)
  for (const init of requests) expect(init).toMatchObject({credentials:'omit',redirect:'error',cache:'no-store',headers:{Authorization:'Bearer synthetic'}})
})

it('rejects mixed responses and does not publish a partial result on authorization failure', async () => {
  const wrong = new ComparisonReader(async () => response(0))
  await expect(wrong.load(ids,'')).rejects.toMatchObject({kind:'invalid'})
  const revoked = new ComparisonReader(async url => String(url).endsWith(ids[0]) ? response(0) : new Response('',{status:401}))
  await expect(revoked.load(ids,'')).rejects.toMatchObject({kind:'auth'})
})

it('discards late results after disconnect or replacement', async () => {
  const reader = new ComparisonReader(async url => response(String(url).endsWith(ids[0]) ? 0 : 1))
  const stale = reader.load(ids,'synthetic')
  const cancelled = reader.load(ids,'synthetic')
  reader.cancel()
  expect(await stale).toBeUndefined()
  expect(await cancelled).toBeUndefined()
  expect(await reader.load(ids,'synthetic')).toHaveLength(2)
})
