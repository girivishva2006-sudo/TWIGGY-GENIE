import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readOrderStream } from '../src/lib/orderStreamParser.ts'

const id = '00000000-0000-4000-8000-000000000001'

function response(body, contentType = 'text/event-stream') {
  const bytes = new TextEncoder().encode(body)
  let index = 0

  return new Response(new ReadableStream({
    pull(controller) {
      if (index < bytes.length) {
        controller.enqueue(bytes.slice(index, ++index))
      } else {
        controller.close()
      }
    },
  }), { headers: { 'Content-Type': contentType } })
}

function frame(event, data) {
  return `event: ${event}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`
}

test('fragmented snapshot and status updates', async () => {
  const received = []
  const placed = { order_id: id, status: 'PLACED' }
  const accepted = { order_id: id, status: 'ACCEPTED' }

  await readOrderStream(response(
    frame('order_snapshot', [placed]) +
    ': heartbeat\r\n\r\n' +
    frame('order_status', accepted)
  ), (event, data) => received.push([event, data]))

  assert.deepEqual(received, [
    ['order_snapshot', [placed]],
    ['order_status', accepted],
  ])
})

test('multiline data and UTF-8 decoding', async () => {
  const received = []
  await readOrderStream(response(
    'event: example\r\ndata: {"text":\r\ndata: "Food ready \u20b9500"}\r\n\r\n'
  ), (event, data) => received.push([event, data]))

  assert.deepEqual(received, [
    ['example', { text: 'Food ready \u20b9500' }],
  ])
})

test('session expiry and tracking error events', async () => {
  const received = []

  await readOrderStream(response(
    frame('tracking_error', { code: 'storage_unavailable' }) +
    frame('session_expired', {})
  ), (event, data) => received.push([event, data]))

  assert.deepEqual(received, [
    ['tracking_error', { code: 'storage_unavailable' }],
    ['session_expired', {}],
  ])
})

test('reject invalid JSON', async () => {
  await assert.rejects(readOrderStream(
    response('event: order_status\ndata: invalid\n\n'),
    () => {}
  ))
})

test('reject non-SSE response', async () => {
  await assert.rejects(readOrderStream(
    response('{}', 'application/json'),
    () => {}
  ))
})

test('incomplete frames do not generate notifications', async () => {
  const received = []

  await readOrderStream(
    response('event: order_status\ndata: {"status":"PLACED"}'),
    (event, data) => received.push([event, data])
  )

  assert.deepEqual(received, [])
})

import { createOrderTracker } from '../src/lib/orderTracking.ts'

test('initial snapshot does not replay historical notifications', () => {
  const updates = []
  const tracker = createOrderTracker(row => updates.push(row))
  tracker.snapshot([{ order_id: id, status: 'DELIVERED' }])
  assert.deepEqual(updates, [])
})

test('duplicate updates and reconnect snapshots are suppressed', () => {
  const updates = []
  const tracker = createOrderTracker(row => updates.push(row))
  const placed = { order_id: id, status: 'PLACED' }
  const accepted = { order_id: id, status: 'ACCEPTED' }

  tracker.snapshot([placed])
  tracker.status(accepted)
  tracker.status(accepted)
  tracker.snapshot([accepted])

  assert.deepEqual(updates, [accepted])
})

test('reconnect snapshot catches missed status changes', () => {
  const updates = []
  const tracker = createOrderTracker(row => updates.push(row))
  const delivered = { order_id: id, status: 'DELIVERED' }

  tracker.snapshot([{ order_id: id, status: 'PLACED' }])
  tracker.snapshot([delivered])

  assert.deepEqual(updates, [delivered])
})

test('invalid tracking payloads are rejected', () => {
  const tracker = createOrderTracker(() => {
    assert.fail('Unexpected notification')
  })

  assert.throws(() => tracker.snapshot(null))
  assert.throws(() => tracker.status({ order_id: id, status: 'UNKNOWN' }))
  assert.throws(() => tracker.status({
    order_id: '-'.repeat(36), status: 'PLACED'
  }))
})
