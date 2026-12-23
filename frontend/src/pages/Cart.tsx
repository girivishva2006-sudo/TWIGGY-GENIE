import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { Minus, Plus, Trash2, RefreshCw, ShoppingBag, X } from 'lucide-react'
import { account } from '../lib/api'
import { approvalCommand } from '../lib/checkout'
import type { Cart as Basket } from '../lib/stream'
import type { useChat } from '../lib/useChat'
import { money, Orders } from './Orders'

type Chat = ReturnType<typeof useChat>

function Lines({ basket, chat }: { basket: Basket; chat?: Chat }) {
  return <>
    {basket.items.map(item => {
      const { dish_id: id, name, price, quantity } = item
      const path = '/cart/items/' + id
      // REST has no conversation context. Preserve active restrictions via the deterministic agent command.
      const change = (n: number) => chat?.id ? chat.send('Set ' + id + ' to ' + n) : chat?.mutate(path, n)
      return <div className="dish" key={id}>
        <div className="spread"><strong>{name}</strong><strong>{money(price * quantity)}</strong></div>
        <small>{quantity} × {money(price)}</small>
        {chat && <div className="quantity">
          <button disabled={quantity <= 1} aria-label={'Decrease ' + name} onClick={() => change(quantity - 1)}><Minus/></button>
          <span>{quantity}</span>
          <button disabled={quantity >= 50} aria-label={'Increase ' + name} onClick={() => change(quantity + 1)}><Plus/></button>
          <button aria-label={'Remove ' + name} onClick={() => chat.mutate(path)}><Trash2/></button>
        </div>}
      </div>
    })}
    <div className="spread total"><strong>Total</strong><strong>{money(basket.total)}</strong></div>
  </>
}

function BasketView({ chat }: { chat: Chat }) {
  const { cart, approval } = chat.commerce
  const [choice, choose] = useState('')
  const [restaurant, setRestaurant] = useState('')
  const rid = cart?.restaurant_id
  useEffect(() => {
    let current = true
    setRestaurant('')
    if (rid) account<{ id: string; name: string }[]>('/restaurants').then(rows => {
      if (current) setRestaurant(rows.find(r => r.id === rid)?.name ?? '')
    }).catch(() => {}) // Basket always supplies the stable ID even outside the profile city.
    return () => { current = false }
  }, [rid])

  const preview = approval?.preview
  const [, tick] = useState(0)
  useEffect(() => {
    if (!preview) return
    const timer = window.setTimeout(() => tick(n => n + 1), Math.max(0, Date.parse(preview.expires_at) - Date.now() + 10))
    return () => clearTimeout(timer)
  }, [preview])
  const command = approvalCommand(approval, cart)
  const selected = chat.addresses.length === 1 ? chat.addresses[0].id :
    chat.addresses.find(a => a.id === choice)?.id
  if (!cart) return null
  if (command && preview) return <section className="review">
    <h3>{approval?.stage === 'awaiting_high_value' ? 'Final high-value approval' : 'Review your order'}</h3>
    <strong>{preview.restaurant.name}</strong>
    <Lines basket={preview}/>
    <p>Deliver to {preview.delivery.address}, {preview.delivery.city}</p>
    <p>ETA {preview.eta_minutes} min · Expires {new Date(preview.expires_at).toLocaleTimeString()}</p>
    {preview.warnings.map((warning, i) => <p role="alert" key={i}>{warning}</p>)}
    {preview.requires_high_confirmation && approval?.stage === 'awaiting_approval' &&
      <p>A separate high-value approval will follow.</p>}
    <button className="btn" onClick={() => {
      if (approvalCommand(approval, cart) === command) chat.send(command)
    }}>{command} · {money(preview.total)}</button>
    <button className="link" onClick={() => chat.send('No')}>Reject checkout</button>
  </section>
  return <>
    {(preview || approval?.stage === 'expired' || approval?.stage === 'invalidated') &&
      <p role="alert">Preview expired or changed. Request a fresh preview.</p>}
    {approval?.stage === 'rejected' && <p>Checkout rejected.</p>}
    {!cart.items.length ? <p>Your cart is empty.</p> : <>
      <strong>{restaurant || 'Restaurant ' + rid}</strong>
      <Lines basket={cart} chat={chat}/>
      <button className="link" onClick={() => {
        if (window.confirm('Remove every dish from your cart?')) chat.mutate('/cart')
      }}>Clear cart</button>
      {chat.addresses.length ? <>
        <label>Delivery address
          <select value={selected ?? ''} onChange={e => choose(e.target.value)}>
            <option value="" disabled>Choose address</option>
            {chat.addresses.map(a => <option key={a.id} value={a.id}>{a.address}, {a.city}</option>)}
          </select>
        </label>
        {selected && <p>{chat.addresses.find(a => a.id === selected)?.address}</p>}
        <button className="btn" disabled={!selected} onClick={() => selected && chat.send('Preview at address ' + selected)}>Checkout</button>
      </> : <Link className="link" to="/profile">Add a delivery address to check out</Link>}
    </>}
  </>
}

export function Cart({ chat }: { chat: Chat }) {
  const [showOrders, orders] = useState(false)
  const [mobile, expand] = useState(false)
  const panel = useRef<HTMLElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const approval = chat.commerce.approval
  const receipt = approval?.stage === 'completed' ? approval.order_id : null
  const busy = !!chat.status
  const displayed = useRef<typeof approval>(null)
  useEffect(() => {
    if (!approval) displayed.current = null
    if (!busy && approval !== displayed.current && (receipt || approval?.required_action)) {
      displayed.current = approval
      orders(!!receipt)
      expand(true)
      panel.current?.scrollTo(0, 0)
      requestAnimationFrame(() => panel.current?.focus())
    }
  }, [approval, busy, receipt])
  useEffect(() => {
    if (mobile) panel.current?.focus()
  }, [mobile])
  function close() {
    expand(false)
    orders(false)
    requestAnimationFrame(() => trigger.current?.focus())
  }

  return <>
    <button className="bag-toggle" ref={trigger} aria-expanded={mobile} aria-controls="basket"
      onClick={() => expand(true)}><ShoppingBag size={18}/> Cart &amp; orders {chat.ready && chat.commerce.cart && money(chat.commerce.cart.total)}</button>
    <aside ref={panel} id="basket" aria-label="Cart and orders" tabIndex={-1}
      onKeyDown={e => { if (mobile && trigger.current?.offsetWidth && e.key === 'Escape') close() }}
      className={'cart' + (mobile ? ' expanded' : '')}>
      <div className="spread">
        <h2>{showOrders ? 'Orders' : 'Your cart'}</h2>
        <button aria-label="Refresh cart and orders" disabled={busy} onClick={chat.reload}><RefreshCw size={18}/></button>
        <button className="bag-close" aria-label="Back to chat" onClick={close}><X/></button>
      </div>
      <div className="switcher">
        <button aria-pressed={!showOrders} onClick={() => orders(false)}>Cart</button>
        <button aria-pressed={showOrders} onClick={() => orders(true)}>Orders</button>
      </div>
      {chat.status && <p role="status">{chat.status}</p>}
      {chat.error && <p role="alert">{chat.error}</p>}
      {chat.syncError && <p role="alert">Unable to verify your cart and orders. Refresh before continuing.</p>}
      <fieldset disabled={busy || !chat.ready}>
        {chat.ready && (showOrders ?
          <Orders key={receipt ?? 'list'} orders={chat.orders} receipt={receipt} busy={busy} cancel={chat.cancelOrder}/> :
          <BasketView chat={chat}/>)}
      </fieldset>
    </aside>
  </>
}
