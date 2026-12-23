import { Link } from 'react-router'
import { useEffect, useRef, useState } from 'react'
import { Menu, X } from 'lucide-react'

export function Brand() {
  return <Link className="brand" to="/" aria-label="Twiggy Genie home">
    <img width="43" height="43" src="/sprout.svg" alt="" />
    <span>Twiggy <i>Genie</i></span>
  </Link>
}

export function useMenu() {
  const [open, set] = useState(false)
  const button = useRef<HTMLButtonElement>(null)
  const close = () => set(false)
  useEffect(() => {
    if (!open) return
    document.querySelector<HTMLAnchorElement>('nav.expanded a')?.focus()
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape') { set(false); button.current?.focus() }
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [open])
  const toggle = <button ref={button} className="toggle" aria-label={open ? 'Close menu' : 'Open menu'}
    aria-expanded={open} onClick={() => set(!open)}>{open ? <X /> : <Menu />}</button>
  return { open, close, toggle }
}
