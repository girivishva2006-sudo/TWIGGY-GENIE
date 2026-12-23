import { test } from 'node:test'
import assert from 'node:assert/strict'
import { approvalCommand, isApproval, canCancel, terminal } from '../src/lib/checkout.ts'

const cart = { restaurant_id: 'R001', total: 2000, items: [{ dish_id: 'D0001', quantity: 1, price: 2000 }] }
const preview = { ...cart, expires_at: new Date(10000).toISOString(), warnings: [], requires_high_confirmation: false }
const pending = { preview, stage: 'awaiting_approval', required_action: 'confirm' }

test('ordinary and explicit override commands cannot substitute for each other', () => {
  assert.equal(approvalCommand(pending, cart, 0), 'Yes, confirm')
  const over = { ...pending, preview: { ...preview, warnings: ['Over budget'] } }
  assert.equal(approvalCommand(over, cart, 0), undefined)
  assert.equal(approvalCommand({ ...over, required_action: 'confirm_and_override_budget' }, cart, 0),
    'Confirm and override budget')
})

test('high value command only at the separate second stage', () => {
  const high = { ...cart, total: 4000, items: [{ ...cart.items[0], quantity: 2 }] }
  const first = { ...pending, preview: { ...preview, ...high, requires_high_confirmation: true } }
  assert.equal(approvalCommand(first, high, 0), 'Yes, confirm')
  const next = { ...first, required_action: 'confirm_high_value' }
  assert.equal(approvalCommand(next, high, 0), undefined)
  assert.equal(approvalCommand({ ...next, stage: 'awaiting_high_value' }, high, 0), 'Confirm high value')
})

test('expired, missing, invalidated or changed previews never authorize', () => {
  assert.equal(approvalCommand(pending, cart, 10000), undefined)
  assert.equal(approvalCommand(null, cart, 0), undefined)
  for (const stage of ['expired', 'completed', 'rejected', 'invalidated'])
    assert.equal(approvalCommand({ ...pending, stage }, cart, 0), undefined)
  assert.equal(approvalCommand(pending, { ...cart, items: [{ ...cart.items[0], dish_id: 'D0002' }] }, 0), undefined)
})

test('typed approval guard and cancellation eligibility', () => {
  for (const text of ['Yes, confirm.', 'Confirm high value', 'Confirm and override budget', 'Please confirm my order!'])
    assert.ok(isApproval(text))
  assert.equal(isApproval('Checkout'), false)
  assert.ok(canCancel('PLACED') && canCancel('ACCEPTED'))
  assert.ok(!canCancel('PREPARING') && !canCancel('OUT_FOR_DELIVERY'))
  assert.ok(terminal('CANCELLED') && terminal('DELIVERED') && !terminal('ACCEPTED'))
})
