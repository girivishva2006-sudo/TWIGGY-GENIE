import { Link } from 'react-router'
import { ArrowRight, ArrowDown, Plus, Leaf, ShieldCheck, Wallet, Sparkles, Sprout, Boxes } from 'lucide-react'
import { Brand, useMenu } from '../components/Brand'
import { useSession } from '../lib/session'

const cuisines = [
  ['North Indian', 'Slow-simmered gravies, toasted spices and breads blistered in a tandoor.'],
  ['South Indian', 'The gentle tang of fermented rice batter, fresh coconut and fragrant curry leaves.'],
  ['Chinese', 'Explore the Indian take on wok-tossed noodles, with ginger, garlic and a kick of chilli.'],
  ['Desserts', 'Think rose-scented syrup, a hint of cardamom and a scattering of pistachios.'],
]
const steps = [
  ['Tell Genie', 'Describe what sounds good, how much you want to spend and what to leave out.'],
  ['Find your match', 'Compare dishes, ask for a milder option or change the quantities in your cart.'],
  ['Give the go-ahead', 'Review the total, delivery address and estimated time. Nothing is ordered without your approval.'],
]

function Seal() {
  return <div className="seal" aria-hidden="true">
    <svg viewBox="0 0 120 120"><defs><path id="ring" d="M60 60m-44 0a44 44 0 1 1 88 0a44 44 0 1 1-88 0"/></defs>
      <text><textPath href="#ring" textLength="276">GOOD FOOD · GOOD MOOD · </textPath></text>
    </svg><Sprout size={44} strokeWidth={1.35} />
  </div>
}

export function Landing() {
  const { profile } = useSession()
  const { open, close, toggle } = useMenu()
  const start = profile ? '/workspace' : '/signup'
  return <>
    <header className="top"><div className="wrap flex items-center justify-between">
      <Brand />
      <nav className={open ? 'expanded' : ''} onClick={close} aria-label="Discover">
        <a href="#cuisines">Cuisines</a><a href="#how">How it works</a><a href="#preferences">Preferences</a><a href="#mcp">MCP</a>
      </nav>
      <div className="flex gap-5 items-center">
        {!profile && <Link className="login" to="/login">Log in</Link>}
        <Link className="btn small" to={start}>{profile ? 'Workspace' : 'Sign up'}<ArrowRight size={17}/></Link>
        {toggle}
      </div>
    </div></header>
    <main>
      <section className="hero">
        <div className="wrap"><div className="copy">
          <p className="eyebrow"><Sparkles size={18}/> Your personal AI food genie</p>
          <h1>Follow your<br/><em>cravings.</em></h1>
          <p className="lead">Tell Genie what you’re in the mood for. Discover food you’ll love and order in a conversation, with AI that remembers your tastes.</p>
          <div className="actions flex items-center">
            <Link to={start} className="btn">Start ordering <ArrowRight size={20}/></Link>
            <a href="#how" className="textlink">How it works <ArrowDown size={17}/></a>
          </div>
        </div></div>
        <div className="plate"><img src="/biryani.jpg" fetchPriority="high" alt="Saffron rice with paneer, toasted cashews, mint and lime" /><Seal /></div>
      </section>
      <section className="wrap section" id="cuisines">
        <div className="section-head"><h2>Explore by cuisine</h2><span className="rule" /><Leaf /></div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-x-4 md:gap-x-6 gap-y-7">
          {cuisines.map(([title, note], index) => <details key={title} className="cuisine">
            <summary><div className={'photo photo' + index} /><span>{title}<Plus size={19}/></span></summary>
            <p>{note}</p>
          </details>)}
        </div>
      </section>
      <section id="how" className="bg-beige/60"><div className="wrap section">
        <p className="eyebrow">How it works</p><h2>From a thought to your table.</h2>
        <div className="grid md:grid-cols-3 gap-8 md:gap-14 mt-10">
          {steps.map(([title, text], i) => <article key={title}><span className="step">0{i+1}</span><h3>{title}</h3><p>{text}</p></article>)}
        </div>
      </div></section>
      <section id="preferences" className="wrap section grid gap-10 md:grid-cols-2">
        <div><p className="eyebrow">Your preferences</p><h2>A little more <em>you.</em></h2>
          <Link className="textlink mt-7" to={profile ? '/profile' : '/signup'}>Set your preferences <ArrowRight size={18}/></Link></div>
        <div className="features">
          <p><Leaf/>Choose vegetarian, Jain, eggetarian or non-vegetarian food.</p>
          <p><ShieldCheck/>Exclude dishes with listed allergens. For cross-contact risks, check with the restaurant.</p>
          <p><Wallet/>Get a warning above your usual budget, or set a firm limit for a meal.</p>
        </div>
      </section>
      <section id="mcp"><div className="wrap section grid gap-8 md:grid-cols-2">
        <div><p className="eyebrow"><Boxes size={20}/> Model Context Protocol</p><h2>Beyond one assistant.</h2></div>
        <p className="self-center">Twiggy Genie’s MCP server lets compatible AI assistants search menus, manage a cart and preview orders with the same account restrictions. Your assistant needs an authenticated connection.</p>
      </div></section>
    </main>
    <footer className="wrap flex flex-wrap gap-6 justify-between items-center py-9"><Brand/><a href="#how">How it works</a>
      <Link to={profile ? '/profile' : '/login'}>{profile ? 'Profile' : 'Log in'}</Link><small>© {new Date().getFullYear()} Twiggy Genie</small>
    </footer>
  </>
}
