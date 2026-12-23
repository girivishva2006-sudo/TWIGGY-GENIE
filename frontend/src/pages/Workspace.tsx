import { McpConnection } from '../components/McpConnection'
import { Cart } from './Cart'
import { useEffect, useRef } from 'react'
import { NavLink, Outlet } from 'react-router'
import { LayoutGrid, UserRound, LogOut, Sprout, ArrowUp, Plus, Trash2, Check, Clock, CircleAlert } from 'lucide-react'
import { Brand, useMenu } from '../components/Brand'
import { useSession } from '../lib/session'
import { useChat } from '../lib/useChat'

type Chat = ReturnType<typeof useChat>

function Sidebar({ chat }: { chat?: Chat }) {
  const { logout } = useSession()
  const { open, close, toggle } = useMenu()
  return <aside className="sidebar">
    <div className="flex justify-between items-center"><Brand/>{toggle}</div>
    <nav aria-label="Account" className={open ? 'expanded' : ''}>
      <NavLink to="/profile" onClick={close}><UserRound/> My profile</NavLink>
      <McpConnection tools={Array.from(toolNames.keys())}/>
      {chat ? <>
        <button disabled={!!chat.status} onClick={() => { chat.open(); close() }}><Plus/> New chat</button>
        <section className="threads" aria-label="Conversations">
          <h2>Recent chats</h2>
          {chat.threads.map(t => <div key={t.id} className={chat.id === t.id ? 'active' : ''}>
            <button disabled={!!chat.status} aria-current={chat.id === t.id} onClick={() => { chat.open(t.id); close() }}>
              {t.title || 'Untitled chat'}
            </button>
            <button disabled={!!chat.status} aria-label={'Delete ' + t.title} onClick={() => chat.remove(t.id)}><Trash2 size={16}/></button>
          </div>)}
          {chat.listError ? <button onClick={() => chat.refresh()}>History unavailable · Retry</button>
            : chat.more && <button onClick={() => chat.refresh(chat.threads.length)}>Show more</button>}
        </section>
      </> : <NavLink to="/workspace" onClick={close}><LayoutGrid/> Workspace</NavLink>}
      <button onClick={logout}><LogOut/> Log out</button>
    </nav>
  </aside>
}

export function Shell() {
  return <div className="shell"><Sidebar/><Outlet/></div>
}

const toolNames = new Map(Object.entries({
  search_restaurants: 'Find restaurants', get_menu: 'Check menu', add_to_cart: 'Add to cart',
  view_cart: 'Check cart', update_cart_item: 'Update quantity', remove_cart_item: 'Remove item',
  clear_cart: 'Clear cart', list_addresses: 'Check addresses', add_address: 'Save address',
  preview_order: 'Preview order', confirm_high_value_order: 'Verify approval', place_order: 'Place order',
  track_order: 'Check order', cancel_order: 'Cancel order',
}))

export function Workspace() {
  const chat = useChat()
  const log = useRef<HTMLDivElement>(null)
  const busy = !!chat.status
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [chat.messages, chat.status, chat.error])

  return <div className="shell chat-shell">
    <Sidebar chat={chat}/>
    <main className="workspace">
      <section className="chat" aria-label="Chat with Genie">
        <div className="transcript" ref={log} tabIndex={0} role="log" aria-label="Messages">
          {!chat.messages.length && !busy && <div className="welcome">
            <Sprout size={48} strokeWidth={1.4}/>
            <h1>What are you <em>craving?</em></h1>
            <p>Tell me a cuisine, a budget or a dish you love.</p>
          </div>}
          {chat.messages.map((m, i) => <article key={i} className={m.role}>
            <strong>{m.role === 'user' ? 'You' : 'Genie'}</strong>
            {m.steps?.map((s, j) => <div key={j} className="step">
              {s.ok === undefined ? <Clock/> : s.ok ? <Check/> : <CircleAlert/>}
              {s.name === 'check_preview' ? 'Validate order preview' : toolNames.get(s.name) ?? 'Food service'} · {s.ok === undefined ? 'Running' : s.ok ? 'Done' : 'Failed'}
            </div>)}
            <p>{m.content}</p>
          </article>)}
          {busy && <p role="status">{chat.status}</p>}
          {chat.syncError && <p role="alert">Refresh cart and orders to continue.</p>}
          {chat.error && <p role="alert">{chat.error}</p>}
        </div>
        <form className="composer" onSubmit={e => { e.preventDefault(); chat.send() }}>
          <textarea aria-label="Message Genie" placeholder="Ask Genie about food…" rows={2} maxLength={4000}
            value={chat.draft} readOnly={busy} onChange={e => chat.write(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                if (!e.repeat) e.currentTarget.form?.requestSubmit()
              }
            }}/>
          <button aria-label="Send message" disabled={busy || !chat.ready || !chat.draft.trim()}><ArrowUp/></button>
        </form>
      </section>
      <Cart chat={chat}/>
    </main>
  </div>
}
