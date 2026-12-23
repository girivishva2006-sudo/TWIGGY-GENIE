import { Link, NavLink, Outlet } from 'react-router'
import { LayoutGrid, UserRound, LogOut, ShoppingBag, Sprout, ArrowRight } from 'lucide-react'
import { Brand, useMenu } from '../components/Brand'
import { useSession } from '../lib/session'

export function Shell() {
  const { logout } = useSession()
  const { open, close, toggle } = useMenu()
  return <div className="shell">
    <aside className="sidebar">
      <div className="flex justify-between items-center"><Brand/>{toggle}</div>
      <nav aria-label="Account" onClick={close} className={open ? 'expanded' : ''}>
        <NavLink to="/workspace"><LayoutGrid/> Workspace</NavLink>
        <NavLink to="/profile"><UserRound/> My profile</NavLink>
        <button onClick={logout}><LogOut/> Log out</button>
      </nav>
    </aside>
    <Outlet/>
  </div>
}

export function Workspace() {
  const { profile } = useSession()
  return <main className="workspace">
    <section className="center">
      <Sprout size={60} strokeWidth={1.2} className="text-dark-olive"/>
      <h1>Welcome, <em>{profile!.name}.</em></h1>
      <p>Your ordering space is coming soon. For now, make Genie yours with food preferences and delivery addresses.</p>
      <Link className="btn" to="/profile">Manage profile <ArrowRight size={18}/></Link>
    </section>
    <aside className="cart"><h2><ShoppingBag/> Your cart</h2>
      <p>Cart details will appear here when ordering is available.</p></aside>
  </main>
}
