import { useEffect, useState } from 'react'
import { account } from '../lib/api'
import { canCancel, terminal, type Order } from '../lib/checkout'

export const money = (n: number) => '₹' + n.toLocaleString('en-IN')
const label = (status: string) => status.replaceAll('_', ' ').toLowerCase()
const stages = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']

function Tracking({ initial, cancel, busy }: {
  initial: Order; cancel: (id: string) => void; busy: boolean
}) {
  const [order, setOrder] = useState(initial)
  const [notice, setNotice] = useState('')
  useEffect(() => {
    let live = true
    let timer: number
    let remaining = 60
    if (busy) return
    setOrder(initial)
    setNotice('')
    async function check() {
      try {
        const result = await account<Order>('/orders/' + initial.id)
        if (!live || result.id !== initial.id) return
        setOrder(result)
        if (!terminal(result.status)) {
          if (--remaining) timer = window.setTimeout(check, 15000)
          else setNotice('Automatic updates paused. Refresh for current status.')
        }
      } catch {
        if (live) setNotice('Last known status only. Refresh to check again.')
      }
    }
    if (!terminal(initial.status)) void check()
    return () => { live = false; clearTimeout(timer) }
  }, [initial, busy])

  const timeline = order.status === 'CANCELLED' ? order.history.map(h => h.status) : stages
  return <div className="tracking">
    <h3>{order.restaurant_name}</h3>
    <small>Order {order.id}</small>
    {order.items.map(i => <div className="spread" key={i.dish_id}>
      <span>{i.quantity} × {i.name}</span><span>{money(i.quantity * i.price)}</span>
    </div>)}
    <strong>Total {money(order.total)}</strong>
    <p>Original estimate: {order.eta_minutes} min</p>
    <p role="status" className="capitalize">{label(order.status)}</p>
    <ol aria-label="Delivery progress">{timeline.map(stage => {
      const entry = order.history.find(h => h.status === stage)
      return <li key={stage} aria-current={stage === order.status ? 'step' : undefined}>
        {entry ? '✓ ' : '○ '}{label(stage)} {entry && <time dateTime={entry.at}>{new Date(entry.at).toLocaleTimeString()}</time>}
      </li>
    })}</ol>
    {notice && <p role="alert">{notice}</p>}
    {canCancel(order.status) && !notice &&
      <button className="link" disabled={busy} onClick={() => cancel(order.id)}>Cancel order</button>}
  </div>
}

export function Orders({ orders, receipt, busy, cancel }: {
  orders: Order[]; receipt?: string | null; busy: boolean; cancel: (id: string) => void
}) {
  const [selected, select] = useState(receipt || orders[0]?.id)
  const order = orders.find(o => o.id === selected) ?? orders[0]
  if (!order) return <p>No orders yet.</p>
  return <>
    <label>Choose order
      <select value={order.id} onChange={e => select(e.target.value)}>
        {orders.map(o => <option key={o.id} value={o.id}>{o.restaurant_name} · {money(o.total)} · {o.id.slice(0,8)}</option>)}
      </select>
    </label>
    {receipt === order.id && <h3>Order receipt</h3>}
    <Tracking key={order.id} initial={order} busy={busy} cancel={cancel}/>
  </>
}
