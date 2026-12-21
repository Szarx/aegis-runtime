import { ApiError, decodeDetail, QueryChannel } from '../api/client'
import type { TraceDetail } from '../api/types'
import { validTraceId } from '../domain'

export function comparisonIds(hash: string) {
  const ids = /^#\/compare\/([a-f0-9]{32})\/([a-f0-9]{32})$/.exec(hash)?.slice(1)
  return ids && ids[0] !== ids[1] && ids.every(validTraceId) ? ids : undefined
}

/** Only expose a pair after both authenticated reads have completed for this generation. */
export class ComparisonReader {
  private generation = 0
  private channels: QueryChannel[]

  constructor(fetcher?: typeof fetch) {
    this.channels = [new QueryChannel(fetcher), new QueryChannel(fetcher)]
  }

  cancel() {
    this.generation++
    this.channels.forEach(channel => channel.cancel())
  }

  async load(ids: string[], token: string): Promise<TraceDetail[] | undefined> {
    this.cancel()
    const current = this.generation
    if (ids.length !== 2 || ids[0] === ids[1] || !ids.every(validTraceId)) throw new ApiError('invalid')
    const results: TraceDetail[] = []
    try {
      await Promise.all(this.channels.map((channel,i) => channel.run('/api/v1/traces/' + ids[i], token, decodeDetail, value => {
        if (value.trace.trace_id !== ids[i] || value.trace.span_count !== value.spans.length || !value.spans.length ||
            value.spans.some(s => s.trace_id !== ids[i]) || new Set(value.spans.map(s => s.span_id)).size !== value.spans.length)
          throw new ApiError('invalid')
        results[i] = value
      })))
      if (current === this.generation) return results
    } catch (error) {
      if (current !== this.generation) return
      this.cancel()
      throw error
    }
  }
}
