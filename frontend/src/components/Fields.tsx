import { useState, type FormEvent } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import { allergies, diets, errorText, type Profile } from '../lib/api'

export function useSubmit() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  function submit(action: (data: FormData) => Promise<void>) {
    return async (e: FormEvent<HTMLFormElement>) => {
      e.preventDefault()
      if (busy) return
      const data = new FormData(e.currentTarget)
      setBusy(true)
      setError('')
      try { await action(data) }
      catch (err) { setError(errorText(err)) }
      finally { setBusy(false) }
    }
  }
  return { submit, busy, alert: error && <p role="alert">{error}</p> }
}

export const text = (data: FormData, key: string) => String(data.get(key) ?? '').trim()
export const numeric = (data: FormData, key: string) => text(data,key) ? Number(text(data,key)) : null

export function preferences(data: FormData) {
  return { name: text(data,'name'), city: text(data,'city'), diet: text(data,'diet'),
    allergens: data.getAll('allergens'), budget: numeric(data,'budget') }
}

export function City({ value }: { value?: string }) {
  return <label>City<input name="city" required defaultValue={value} maxLength={80} minLength={2}
    pattern={String.raw`\s*\p{L}[\p{L}\p{M} .'\-]+`} title="Enter a city name using letters, spaces, periods, apostrophes or hyphens."
    placeholder="Bengaluru" autoComplete="address-level2" /></label>
}

export function Preferences({ profile }: { profile?: Profile }) {
  return <>
    <div className="pair">
      <label>Name<input name="name" autoComplete="name" required maxLength={100} pattern=".*\S.*"
        defaultValue={profile?.name} placeholder="Your name" /></label>
      <City value={profile?.city}/>
    </div>
    <div className="pair">
      <label>Diet<select name="diet" required defaultValue={profile?.diet ?? ''}>
        <option value="" disabled>Choose a diet</option>
        {Object.entries(diets).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
      </select></label>
      <label>Budget (₹) <small>Optional</small><input type="number" name="budget" min="1" max="2147483647"
        step="1" defaultValue={profile?.budget ?? ''} placeholder="Per order" /></label>
    </div>
    <fieldset><legend>Allergens to avoid <small>Optional</small></legend>
      <div className="flex flex-wrap gap-2">{Object.entries(allergies).map(([key, label]) =>
        <label className="chip" key={key}><input type="checkbox" name="allergens" value={key}
          defaultChecked={profile?.allergens.some(item => item === key)} />{label}</label>)}</div>
    </fieldset>
  </>
}

export function Password({ signup }: { signup: boolean }) {
  const [show, toggle] = useState(false)
  return <div><label htmlFor="password">Password</label>
    <div className="relative">
      <input id="password" name="password" type={show ? 'text' : 'password'} minLength={signup ? 8 : 1}
        autoComplete={signup ? 'new-password' : 'current-password'} required maxLength={256}
        placeholder={signup ? 'At least 8 characters' : 'Enter your password'} />
      <button className="eye" type="button" aria-label={show ? 'Hide password' : 'Show password'}
        onClick={() => toggle(!show)}>{show ? <EyeOff size={19}/> : <Eye size={19}/>}</button>
    </div>
  </div>
}
