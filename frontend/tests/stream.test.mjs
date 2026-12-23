import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readTurn } from '../src/lib/stream.ts'

const id = '00000000-0000-4000-8000-000000000001'
function event(sequence, data) {
  return 'event: ' + data.type + '\r\ndata: {"sequence":' + sequence +
    ',\r\ndata: "conversation_id":"' + id + '","data":' + JSON.stringify(data) + '}\r\n\r\n'
}
const start = event(1, { type: 'conversation_started' })
function response(body) {
  const bytes = new TextEncoder().encode(body)
  let index = 0
  return new Response(new ReadableStream({
    pull(c) {
      if (index < bytes.length) c.enqueue(bytes.slice(index, ++index))
      else c.close()
    },
  }), { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } })
}

test('fragmented UTF-8, CRLF, multiline data and heartbeats', async () => {
  const events = []
  const body = start + ': heartbeat\r\n\r\n' + event(2, { type: 'response_delta', text: '₹500' }) +
    event(3, { type: 'completed', result: { conversation_id: id, response: '₹500', approval: null } })
  await readTurn(response(body), undefined, (key, data) => {
    assert.equal(key, id)
    events.push(data)
  })
  assert.deepEqual(events.map(e => e.type), ['conversation_started', 'response_delta', 'completed'])
  assert.equal(events[1].text, '₹500')
})

test('error terminates processing even without a result', async () => {
  const events = []
  await readTurn(response(start + event(2, { type: 'error', code: 'turn_timeout', result: null }) + start),
    id, (_, data) => events.push(data.type))
  assert.deepEqual(events, ['conversation_started', 'error'])
})

test('reject interrupted, out-of-sequence and cross-conversation streams', async () => {
  const terminal = { type: 'error', code: 'turn_timeout', result: null }
  await assert.rejects(readTurn(response(start), id, () => {}))
  await assert.rejects(readTurn(response(start + event(3, terminal)), id, () => {}))
  await assert.rejects(readTurn(response(start + event(2, terminal)), id.replace(/1$/, '2'), () => {}))
})
