import { useEffect, useRef, useState } from 'react'
import { approvalCommand, isApproval, type Order } from './checkout'
import { account, type Address, ApiError, fetchApi, session } from './api'
import { readTurn, type Cart, type Commerce } from './stream'
import { watchOrders, type OrderStatus } from './orderStream'


type Summary = { id: string; title: string }
type Step = { name: string; ok?: boolean }
type Message = { role: 'user' | 'assistant'; content: string; steps?: Step[] }
const path = '/agent/conversations'
const phases = { processing: 'Reading your request…', generating: 'Working on your reply…', saving: 'Saving conversation…' }
const failures = new Map([
  ['maximum_exceeded', 'That would exceed your conversation budget.'],
  ['unsafe_dish', 'This cart conflicts with your diet or allergen restrictions.'],
  ['closed', 'The restaurant is closed.'],
  ['expired_confirmation', 'This preview expired. Request a fresh preview.'],
  ['invalid_confirmation', 'This preview is no longer valid. Request a fresh preview.'],
  ['rate_limited', 'Request limit reached. Please wait a minute.'],
  ['provider_timeout', 'Genie took too long to respond.'],
  ['turn_timeout', 'This request timed out.'],
  ['turn_conflict', 'Another request is in progress. Reopen this chat shortly.'],
])

// Mirror the server's privacy filter for optimistic user messages.
const privateText = /\b(?:bearer|authorization|passw(?:or)?d|jwt|(?:gemini[_ -]?|x-goog-)?api[_ -]?key|confirmation[_ -]?id|credentials?|private[_ -]?key|(?:migration_)?(?:database|db)[_ -]?url|connection[_ -]?string|(?:jwt|client|app|api|auth|session|private|access|refresh|id)[_ -]?(?:secret|token|key))\b|\b(?:secret|token)\s*[:=]|eyJ[\w-]+\.[\w-]+\.[\w-]+|AIza[\w-]+|sk-[\w-]{8,}|gh[pousr]_\w{20,}|AKIA[0-9A-Z]{16}|[a-f0-9]{8}(?:-?[a-f0-9]{4}){3}-?[a-f0-9]{12}|postgres(?:ql)?:\/\/|:\/\/\S+:\S+@|\x00/i
const isPrivateText = (value: string) => privateText.test(value) ||
  (value.match(/[A-Za-z0-9_+/=-]{32,}/g) ?? []).some(part => !/^[a-z]+(?:-[a-z]+)+$/.test(part))

export function useChat() {
  const [threads, setThreads] = useState<Summary[]>([])
  const [more, setMore] = useState(false)
  const [listError, setListError] = useState(false)
  const [id, select] = useState<string>()
  const [messages, setMessages] = useState<Message[]>([])
  const [draft, write] = useState('')
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [commerce, setCommerce] = useState<Commerce>({})
  const [orders, setOrders] = useState<Order[]>([])
  const [orderUpdates, setOrderUpdates] = useState<OrderStatus[]>([])
  const [trackingConnected, setTrackingConnected] = useState(false)

  useEffect(() => watchOrders(
    row => setOrderUpdates(old => [...old, row].slice(-30)),
    setTrackingConnected,
  ), [])

  const [addresses, setAddresses] = useState<Address[]>([])
  const [ready, setReady] = useState(false)
  const [syncError, setSyncError] = useState(false)
  const active = useRef<AbortController | null>(null)
  const listVersion = useRef(0)

  async function refresh(offset = 0) {
    const version = ++listVersion.current
    setListError(false)
    try {
      const rows = await account<Summary[]>(path + '?limit=20&offset=' + offset)
      if (version !== listVersion.current) return
      setThreads(old => offset ? [...old, ...rows.filter(r => !old.some(o => o.id === r.id))] : rows)
      setMore(rows.length === 20)
    } catch { if (version === listVersion.current) setListError(true) }
  }

  useEffect(() => {
    void refresh()
    void reload()
    return () => { listVersion.current++; active.current?.abort() }
  }, [])

  // Serialize navigation, deletion and turns. Unmount aborts the stream, never retries it.
  async function run(label: string, action?: (signal: AbortSignal) => Promise<void>) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setStatus(label)
    setError('')
    try { await action?.(controller.signal) }
    catch (e) { setError(e instanceof ApiError ? e.message : 'Unable to load conversation. Please reopen it.') }
    finally {
      if (!controller.signal.aborted && session.read()) {
        try {
          const [cart, list, saved] = await Promise.all([
            account<Cart>('/cart'), account<Order[]>('/orders'), account<Address[]>('/addresses'),
          ])
          setCommerce(old => ({ ...old, cart }))
          setOrders(list)
          setAddresses(saved)
          setReady(true)
          setSyncError(false)
        } catch {
          setReady(false)
          setSyncError(true)
          setCommerce({})
        }
      }
      active.current = null
      setStatus('')
    }
  }

  function reload() {
    return run('Refreshing cart and orders…')
  }

  function mutate(path: string, quantity?: number) {
    if (!ready) return
    return run('Updating cart…', async () => {
      setCommerce(old => ({ cart: old.cart }))
      const cart = await account<Cart>(path, quantity ? 'PATCH' : 'DELETE', quantity ? { quantity } : undefined)
      setCommerce({ cart })
    })
  }

  function cancelOrder(key: string) {
    if (!ready || !window.confirm('Cancel this order? This cannot be undone.')) return
    return run('Checking cancellation…', async () => {
      const result = await account<Order>('/orders/' + key + '/cancel', 'POST')
      setOrders(rows => rows.map(o => o.id === result.id ? result : o))
    })
  }

  async function history(key: string, signal: AbortSignal) {
    const all: Message[] = []
    while (!signal.aborted) {
      const page = await account<{ id: string; messages: Message[] }>(path + '/' + key + '?limit=100&offset=' + all.length)
      if (page.id !== key || signal.aborted) throw new Error()
      all.push(...page.messages)
      if (page.messages.length < 100) break
    }
    return all
  }

  function reset(key?: string, rows: Message[] = []) {
    select(key); setMessages(rows); write(''); setCommerce(old => ({ cart: old.cart })); setError('')
  }

  function open(key?: string) {
    if (!key) return run('Starting chat…', async () => reset())
    return run('Loading conversation…', async signal => reset(key, await history(key, signal)))
  }

  function remove(key: string) {
    if (!window.confirm('Permanently delete this conversation?')) return
    return run('Deleting conversation…', async () => {
      await account(path + '/' + key, 'DELETE')
      if (id === key) reset()
      void refresh()
    })
  }

  function send(command?: string) {
    const text = (command ?? draft).trim()
    if (!ready || active.current) return
    if (isApproval(text) && !approvalCommand(commerce.approval, commerce.cart)) {
      setError('Request a fresh checkout preview before confirming.')
      return
    }
    const token = session.read()
    if (!text || !token) return
    return run('Connecting…', async signal => {
      let key = id
      let started = false
      const steps: Step[] = []
      let content = ''
      const past: Message[] = [...messages, { role: 'user', content: command?.startsWith('Preview at address ') ? 'Preview order at selected address' : isPrivateText(text) ? '[private content omitted]' : text }]
      const render = () => setMessages([...past, { role: 'assistant', content, steps: [...steps] }])
      if (!command) write('')
      setCommerce(old => ({ cart: old.cart }))
      setMessages(past)
      try {
        const response = await fetchApi('/agent/chat/stream', 'POST', { message: text, conversation_id: id },
          token, AbortSignal.any([signal, AbortSignal.timeout(180000)]))
        await readTurn(response, id, (cid, data) => {
          if (signal.aborted || session.read() !== token) throw new Error()
          switch (data.type) {
            case 'conversation_started': started = true; key = cid; select(cid); break
            case 'status': setStatus(phases[data.phase]); break
            case 'tool_started': steps.push({ name: data.tool }); render(); break
            case 'tool_completed': {
              const step = steps.find(s => s.name === data.trace.tool && s.ok === undefined)
              if (step) step.ok = data.trace.ok
              else steps.push({ name: data.trace.tool, ok: data.trace.ok })
              render(); break
            }
            case 'cart_updated': setCommerce({ cart: data.cart }); break
            case 'approval_required': setCommerce(old => ({ ...old, approval: data.approval })); break
            case 'response_delta': content += data.text; render(); break
            case 'completed':
            case 'error': {
              if (data.type === 'error' && !data.result) throw new ApiError(failures.get(data.code) ?? 'The request was interrupted.')
              content = data.result!.response
              const approval = data.result!.approval
              if (data.type === 'completed' && approval && command &&
                (isApproval(draft) || draft.trim().toLowerCase() === 'no')) write('')
              setCommerce(old => ({ ...old, approval }))
              if (data.type === 'error') setError(failures.get(data.code) ?? 'Genie could not complete that request.')
              render()
            }
          }
        })
      } catch (e) {
        if (signal.aborted || session.read() !== token) return
        setCommerce(old => ({ cart: old.cart }))
        setMessages(messages)
        const reason = e instanceof ApiError ? e.message : 'Connection interrupted.'
        setStatus('Checking saved messages…')
        if (key) {
          try { setMessages(await history(key, signal)) }
          catch { setError(reason + ' Could not refresh. Reopen this chat before trying again.'); return }
        }
        setError(reason + (started || !(e instanceof ApiError) ? ' Changes may have been saved. Check history before repeating.' : ''))
      } finally {
        if (!signal.aborted && token === session.read()) void refresh()
      }
    })
  }

  return { orderUpdates, trackingConnected, orders, addresses, ready, syncError, reload, mutate, cancelOrder, threads, more, listError, refresh, id, open, remove, messages, draft, write, send, status, error, commerce }
}
