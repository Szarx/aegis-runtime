import { describe, expect, it } from 'vitest'
import { ApiError, QueryChannel } from '../src/api/client'
import { decodeMaintenance, maintenancePath, storageError } from '../src/api/maintenance'

const ready = {
  status: 'ready', applied_versions: [1, 2, 3, 4, 5, 6], expected_versions: [1, 2, 3, 4, 5, 6],
  span_storage_bytes: 57344, oldest_received_at: null, restored_at: null, last_retention: null,
}

describe('maintenance summary', () => {
  it('keeps missing history and byte counts distinct and handles sealed copies', () => {
    expect(decodeMaintenance(JSON.stringify(ready))).toMatchObject({ bytes: 57344n, oldest: null, last: null })
    const copy = { ...ready, status: 'recovery_read_only', restored_at: '2026-11-21T12:00:00Z',
      last_retention: { id: '11223344-1000-4000-8000-000000000000', trace_count: 2, span_count: 3,
        cutoff: '2026-10-01T00:00:00Z', applied_at: '2026-11-01T10:00:00Z' } }
    expect(decodeMaintenance(JSON.stringify(copy))).toMatchObject({ status: 'recovery_read_only', last: { spans: 3n } })
    expect(() => decodeMaintenance(JSON.stringify({ ...copy, restored_at: null }))).toThrow(ApiError)
    expect(() => decodeMaintenance(JSON.stringify({ ...ready, span_storage_bytes: -1 }))).toThrow(ApiError)
  })

  it('uses a fixed same-origin read route and distinguishes an older Collector', async () => {
    const requests: string[] = []
    const channel = new QueryChannel(async (url, init) => {
      requests.push(String(url))
      expect(init?.credentials).toBe('omit')
      return new Response('', { status: 404 })
    })
    await expect(channel.run(maintenancePath + '?command=restore', '', decodeMaintenance, () => {})).rejects.toMatchObject({ kind: 'invalid' })
    await expect(channel.run(maintenancePath, 'synthetic-query', decodeMaintenance, () => {})).rejects.toMatchObject({ kind: 'missing' })
    expect(requests).toEqual([maintenancePath])
    expect(storageError(new ApiError('missing'))).toContain('部署版本')
  })
})
