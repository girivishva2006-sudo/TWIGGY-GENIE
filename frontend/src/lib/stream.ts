export type Cart = {
  items: { dish_id: string; name: string; price: number; quantity: number }[]
  total: number; subtotal: number; restaurant_id: string | null
}
export type Approval = {
  stage: string; required_action: string | null; order_id: string | null
  preview: null | Cart & { restaurant: { name: string; id: string }; delivery: { address: string; city: string; id: string }
    requires_high_confirmation: boolean; warnings: string[]; expires_at: string; eta_minutes: number }
}
export type Commerce = { cart?: Cart; approval?: Approval | null }
type Result = { conversation_id: string; response: string; approval: Approval | null }
type Payload =
  | { type: 'conversation_started' }
  | { type: 'status'; phase: 'processing' | 'generating' | 'saving' }
  | { type: 'tool_started'; tool: string }
  | { type: 'tool_completed'; trace: { tool: string; ok: boolean } }
  | { type: 'cart_updated'; cart: Cart }
  | { type: 'approval_required'; approval: Approval }
  | { type: 'response_delta'; text: string }
  | { type: 'completed'; result: Result }
  | { type: 'error'; code: string; result: Result | null }

// Decode bytes before splitting lines: UTF-8 characters and CRLF can span reads.
export async function readTurn(response: Response, expected: string | undefined,
  receive: (id: string, payload: Payload) => void) {
  const invalid = new Error('Interrupted chat')
  if (!response.body || response.headers.get('content-type')?.split(';')[0].trim() !== 'text/event-stream') throw invalid
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = '', event = '', sequence = 0
  let data: string[] = []
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) throw invalid
      buffer += value
      let end: number
      while ((end = buffer.search(/[\r\n]/)) >= 0) {
        if (end === buffer.length - 1 && buffer[end] === '\r') break
        const line = buffer.slice(0, end)
        buffer = buffer.slice(end + (buffer.startsWith('\r\n', end) ? 2 : 1))
        if (line.startsWith('event:')) event = line.slice(6).trim()
        if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
        if (line) continue
        if (data.length) {
          const frame = JSON.parse(data.join('\n'))
          const id = frame.conversation_id
          const payload: Payload = frame.data
          if (typeof id !== 'string' || !/^[a-f\d-]{36}$/i.test(id) || (expected && id !== expected)
            || frame.sequence !== ++sequence || event !== payload.type
            || (sequence === 1) !== (event === 'conversation_started')) throw invalid
          expected = id
          const terminal = payload.type === 'completed' || payload.type === 'error'
          if (terminal && payload.result && (payload.result.conversation_id !== id ||
            typeof payload.result.response !== 'string')) throw invalid
          if (payload.type === 'response_delta' && typeof payload.text !== 'string') throw invalid
          receive(id, payload)
          if (terminal) return
        }
        event = ''
        data = []
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}
