const statuses = [
  'PLACED', 'ACCEPTED', 'PREPARING',
  'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED',
] as const

export type OrderStatus = {
  order_id: string
  status: typeof statuses[number]
}

export function valid(value: unknown): value is OrderStatus {
  if (!value || typeof value !== 'object') return false
  const row = value as OrderStatus
  return typeof row.order_id === 'string' &&
    /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(row.order_id) &&
    statuses.includes(row.status)
}


export function createOrderTracker(onUpdate: (row: OrderStatus) => void) {
  const seen = new Map<string, string>()
  let initialized = false

  function update(row: OrderStatus, notify: boolean) {
    const previous = seen.get(row.order_id)
    seen.set(row.order_id, row.status)
    if (notify && previous !== row.status) onUpdate(row)
  }

  return {
    snapshot(data: unknown) {
      if (!Array.isArray(data) || !data.every(valid)) {
        throw new Error('Invalid snapshot')
      }
      for (const row of data) update(row, initialized)
      initialized = true
    },
    status(data: unknown) {
      if (!valid(data)) throw new Error('Invalid order update')
      update(data, true)
    },
  }
}
