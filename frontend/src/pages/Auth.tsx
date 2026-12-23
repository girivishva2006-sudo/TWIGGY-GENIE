import { Link, Navigate, useLocation } from 'react-router'
import { ArrowRight } from 'lucide-react'
import { Brand } from '../components/Brand'
import { Password, Preferences, preferences, text, useSubmit } from '../components/Fields'
import { useSession } from '../lib/session'

export function Auth({ signup }: { signup: boolean }) {
  const { profile, authenticate, expired } = useSession()
  const { submit, busy, alert } = useSubmit()
  const { state } = useLocation()
  if (profile) return <Navigate replace to={state?.from === '/profile' ? '/profile' : '/workspace'} />
  const title = signup ? 'Create account' : 'Log in'
  return <main className="auth">
    <div className="auth-form">
      <Brand />
      <div className="my-auto w-full py-10">
        <p className="eyebrow">{signup ? 'Join Twiggy Genie' : 'Your account'}</p>
        <h1>{signup ? 'A seat at the table.' : 'Welcome back.'}</h1>
        {expired && <p role="status">Your session expired. Please log in again.</p>}
        <form onSubmit={submit(async data => {
          await authenticate(signup ? 'signup' : 'login', {
            email: text(data, 'email'), password: data.get('password'), ...(signup && preferences(data)),
          })
        })}>
          <label>Email address<input name="email" type="email" autoComplete="email" required placeholder="you@example.com" /></label>
          <Password signup={signup}/>
          {signup && <Preferences/>}
          {alert}
          <button className="btn" disabled={busy}>{busy ? 'Please wait…' : title}<ArrowRight size={18}/></button>
        </form>
        <p className="text-center mt-6">{signup ? 'Already registered?' : 'New to Twiggy Genie?'}{' '}
          <Link className="link" state={state} to={signup ? '/login' : '/signup'}>{signup ? 'Log in' : 'Sign up'}</Link></p>
      </div>
    </div>
    <div className="auth-art" aria-hidden="true" />
  </main>
}
