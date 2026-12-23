import { useEffect, useState } from 'react'
import { MapPin, Plus } from 'lucide-react'
import { City, numeric, preferences, Preferences, text, useSubmit } from '../components/Fields'
import { useSession } from '../lib/session'
import { account, errorText, type Address, type Profile } from '../lib/api'

function AddressForm({ current, saved, cancel }: {
  current?: Address; saved: (a: Address) => void; cancel: () => void
}) {
  const { submit, busy, alert } = useSubmit()
  return <form onSubmit={submit(async data => {
    saved(await account<Address>(current ? '/addresses/' + current.id : '/addresses', current ? 'PATCH' : 'POST', {
      address: text(data, 'address'), city: text(data, 'city'),
      latitude: numeric(data, 'latitude'), longitude: numeric(data, 'longitude'),
    }))
  })}>
    <label>Street address<input autoFocus name="address" autoComplete="street-address" required
      pattern=".*\S.+\S.*" minLength={3} maxLength={500} defaultValue={current?.address}/></label>
    <City value={current?.city}/>
    <div className="pair">{(['latitude', 'longitude'] as const).map(key => {
      const max = key === 'latitude' ? 90 : 180
      return <label key={key} className="capitalize">{key} <small>Optional</small>
        <input name={key} type="number" step="any" min={-max} max={max} defaultValue={current?.[key] ?? ''} /></label>
    })}</div>
    {alert}
    <div className="flex gap-5"><button className="btn small" disabled={busy}>{busy ? 'Saving…' : 'Save address'}</button>
      <button type="button" disabled={busy} onClick={cancel}>Cancel</button></div>
  </form>
}

function Addresses() {
  const [rows, setRows] = useState<Address[]>([])
  const [editing, edit] = useState<Address | 'new' | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [deleting, setDeleting] = useState(false)
  useEffect(() => {
    let active = true
    account<Address[]>('/addresses').then(list => { if (active) setRows(list) })
      .catch(e => { if (active) setError(errorText(e)) })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [])
  async function remove(a: Address) {
    if (!window.confirm('Delete this delivery address?')) return
    setDeleting(true)
    setError('')
    try {
      await account('/addresses/' + a.id, 'DELETE')
      setRows(rows.filter(row => row.id !== a.id))
    } catch (e) { setError(errorText(e)) }
    finally { setDeleting(false) }
  }
  return <section className="panel">
    <h2>Delivery addresses</h2>
    {loading && <p role="status">Loading addresses…</p>}
    {error && <p role="alert">{error}</p>}
    {!loading && !error && !rows.length && !editing && <p>No saved addresses yet.</p>}
    {rows.map(a => <div className="address" key={a.id}>
      <MapPin size={19}/><div className="flex-1"><strong>{a.address}</strong><p>{a.city}</p>
        {a.latitude != null && a.longitude != null && <small>{a.latitude}, {a.longitude}</small>}</div>
      {!editing && <div className="flex gap-4"><button className="link" disabled={deleting} onClick={() => edit(a)}>Edit</button>
        <button className="link" disabled={deleting} onClick={() => remove(a)}>Delete</button></div>}
    </div>)}
    {editing ? <AddressForm current={editing === 'new' ? undefined : editing} cancel={() => edit(null)}
      saved={a => {
        setRows(editing === 'new' ? [...rows, a] : rows.map(row => row.id === a.id ? a : row))
        edit(null)
      }}/> : <button disabled={loading || deleting} className="textlink mt-5" onClick={() => edit('new')}><Plus size={18}/> Add address</button>}
  </section>
}

export function ProfilePage() {
  const { profile, update } = useSession()
  const { submit, busy, alert } = useSubmit()
  const [saved, setSaved] = useState(false)
  return <main className="profile">
    <p className="eyebrow">Account settings</p><h1>My profile</h1>
    <p>{profile!.email}</p>
    <section className="panel">
      <h2>Food preferences</h2>
      <form onChange={() => setSaved(false)} onSubmit={submit(async data => {
        setSaved(false)
        update(await account<Profile>('/profile', 'PATCH', preferences(data)))
        setSaved(true)
      })}>
        <Preferences profile={profile!}/>
        {alert}
        <div className="flex items-center gap-4"><button className="btn small" disabled={busy}>{busy ? 'Saving…' : 'Save changes'}</button>
          {saved && <span role="status">Changes saved.</span>}</div>
      </form>
    </section>
    <Addresses/>
  </main>
}
