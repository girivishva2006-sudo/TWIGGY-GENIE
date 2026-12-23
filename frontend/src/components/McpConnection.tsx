import { createPortal } from 'react-dom'
import { useRef, useState } from 'react'
import { Cable, X } from 'lucide-react'
import { mcpEndpoint, session } from '../lib/api'

export function McpConnection({ tools }: { tools: string[] }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [notice, setNotice] = useState('')
  async function copyToken() {
    const token = session.read()
    if (!token) return setNotice('Log in again to get a valid token.')
    if (!window.confirm('Copy your private account token? Only paste it into a trusted MCP client.')) return
    try {
      await navigator.clipboard.writeText(token)
      setNotice('Token copied. Clear your clipboard after connecting.')
    } catch {
      setNotice('Clipboard unavailable. Use a secure browser context and allow clipboard access.')
    }
  }
  return <>
    <button type="button" onClick={() => { setNotice(''); dialog.current?.showModal() }}>
      <Cable/> Connect MCP
    </button>
    {createPortal(<dialog className="mcp-guide" ref={dialog} aria-labelledby="mcp-title">
      <div className="flex items-center justify-between gap-3">
        <h2 id="mcp-title">Connect MCP</h2>
        <button aria-label="Close connection guide" onClick={() => dialog.current?.close()}><X/></button>
      </div>
      <p>Only connect trusted clients. Your token grants access to your account, addresses and ordering actions.</p>
      <code>{mcpEndpoint}</code>
      <ol className="list-decimal pl-5">
        <li>In MCP Inspector choose Streamable HTTP and enter the URL above.</li>
        <li>Use the Inspector proxy. Set the Authorization header to <code>Bearer &lt;token&gt;</code> using your session token.</li>
        <li>Select Connect, then Tools → List Tools.</li>
      </ol>
      <p>The token expires with this login. After expiry, log in again and replace the token in your client. Never put it in a URL.</p>
      <button className="btn small" onClick={copyToken}>Copy session token</button>
      {notice && <p role="status">{notice}</p>}
      <details><summary>Supported tools ({tools.length})</summary>
        <ul>{tools.map(name => <li key={name}><code>{name}</code></li>)}</ul>
      </details>
    </dialog>, document.body)}
  </>
}
