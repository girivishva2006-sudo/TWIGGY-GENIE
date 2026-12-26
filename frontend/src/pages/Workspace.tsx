import { McpConnection } from '../components/McpConnection'
import { Cart } from './Cart'
import { useEffect, useRef } from 'react'
import { NavLink, Outlet } from 'react-router'
import { LayoutGrid, UserRound, LogOut, Sprout, ArrowUp, Plus, Trash2, Check, Clock, CircleAlert, Mic, MicOff, Volume2, VolumeX } from 'lucide-react'
import { Brand, useMenu } from '../components/Brand'
import { useSession } from '../lib/session'
import { useChat } from '../lib/useChat'
import { useVoice } from '../lib/useVoice'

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

const orderLabels = {
  PLACED: 'Your order has been placed.',
  ACCEPTED: 'The restaurant has accepted your order.',
  PREPARING: 'The restaurant is preparing your food.',
  OUT_FOR_DELIVERY: 'Your food is out for delivery!',
  DELIVERED: 'Your order has been delivered. Enjoy your meal!',
  CANCELLED: 'Your order has been cancelled.',
}

export function Workspace() {
  const chat = useChat()
  const voice = useVoice()
  const log = useRef<HTMLDivElement>(null)
  const busy = !!chat.status

  useEffect(() => {
    voice.stopListening()
    voice.stopSpeaking()
  }, [chat.id, busy])
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [chat.messages, chat.status, chat.error, chat.orderUpdates])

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
            {m.role === 'assistant' && m.content.trim() &&
              voice.canSpeak && !busy && (
              <button type="button" className="voice-play"
                aria-label="Read Genie response aloud"
                onClick={() => voice.speaking
                  ? voice.stopSpeaking()
                  : voice.speak(m.content)}>
                {voice.speaking ? <VolumeX size={18}/> : <Volume2 size={18}/>}
                {voice.speaking ? 'Stop playback' : 'Listen'}
              </button>
            )}
          </article>)}
          {chat.orderUpdates.map((update, i) =>
            <article className="assistant order-notification"
              key={update.order_id + '-' + update.status + '-' + i}>
              <strong>Genie - Live order update</strong>
              <small>Order #{update.order_id.slice(0, 8)}</small>
              <p>{orderLabels[update.status]}</p>
            </article>
          )}
          {busy && <p role="status">{chat.status}</p>}
          {chat.syncError && <p role="alert">Refresh cart and orders to continue.</p>}
          {chat.error && <p role="alert">{chat.error}</p>}
        </div>
        <div className="tracking-connection">
          {chat.trackingConnected
            ? 'Live order tracking connected'
            : 'Connecting to live order tracking...'}
        </div>
        {voice.error && <p className="voice-status" role="alert">{voice.error}</p>}
        {voice.listening && <p className="voice-status" role="status">
          Listening... Review your message before sending.
        </p>}
        <form className="composer" onSubmit={e => {
          e.preventDefault()
          if (!voice.listening) chat.send()
        }}>
          <textarea aria-label="Message Genie" placeholder="Ask Genie about food…" rows={2} maxLength={4000}
            value={chat.draft} readOnly={busy || voice.listening} onChange={e => chat.write(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                if (!e.repeat) e.currentTarget.form?.requestSubmit()
              }
            }}/>
          {voice.canListen && <button type="button"
            className="voice-mic"
            aria-label={voice.listening ? 'Stop listening' : 'Start voice input'}
            aria-pressed={voice.listening}
            title="Speech recognition may use your browser provider's online service"
            disabled={busy || !chat.ready}
            onClick={() => voice.listening
              ? voice.stopListening()
              : voice.listen(text => chat.write(
                  (chat.draft + ' ' + text).trim().slice(0, 4000)
                ))}>
            {voice.listening ? <MicOff/> : <Mic/>}
          </button>}
          <button aria-label="Send message"
            disabled={busy || voice.listening || !chat.ready || !chat.draft.trim()}>
            <ArrowUp/>
          </button>
        </form>
      </section>
      <Cart chat={chat}/>
    </main>
  </div>
}
