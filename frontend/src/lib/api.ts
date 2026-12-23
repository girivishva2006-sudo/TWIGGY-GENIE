export const diets = { veg: 'Vegetarian', jain: 'Jain', eggetarian: 'Eggetarian', nonveg: 'Non-vegetarian' }
export const allergies = {
  dairy: 'Dairy', gluten: 'Gluten', soy: 'Soy', peanut: 'Peanut',
  tree_nut: 'Tree nuts', egg: 'Egg', shellfish: 'Shellfish',
}
export type Profile = {
  id: string; name: string; email: string | null; city: string
  diet: keyof typeof diets; allergens: (keyof typeof allergies)[]; budget: number | null
}
export type Address = { id: string; address: string; city: string; latitude: number | null; longitude: number | null }

const base = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '')
// Vite proxies /api only. External clients need the backend's Streamable HTTP URL.
const apiRoot = import.meta.env.DEV && !import.meta.env.VITE_API_BASE_URL
  ? 'http://127.0.0.1:8000/api' : new URL(base, window.location.origin).href
export const mcpEndpoint = new URL('../mcp', apiRoot + '/').href
const sessionKey = 'twiggy-session'
export const session = {
  read: () => sessionStorage.getItem(sessionKey),
  clear: () => sessionStorage.removeItem(sessionKey),
  save: (token: string) => sessionStorage.setItem(sessionKey, token),
}

export class ApiError extends Error {}

export async function fetchApi(path: string, method: string, body?: object, token?: string, signal = AbortSignal.timeout(15000)) {
  try {
    const res = await fetch(base + path, {
      method, redirect: 'error', cache: 'no-store', credentials: 'omit',
      headers: {
        ...(body && { 'Content-Type': 'application/json' }),
        ...(token && { Authorization: 'Bearer ' + token }),
      },
      body: body && JSON.stringify(body),
      signal,
    })
    if (res.status === 401 && token) {
      if (session.read() === token) window.dispatchEvent(new Event('twiggy:expired'))
      throw new ApiError('Your session has expired. Please log in again.')
    }
    if (!res.ok) {
      if (path.startsWith('/cart') || path.startsWith('/orders')) {
        const code = (await res.json().catch(() => null))?.detail?.code
        const reason = new Map([
          ['closed', 'This restaurant is closed.'], ['unsafe_dish', 'Check your diet and allergens before changing quantities.'],
          ['cannot_cancel', 'Too late to cancel. Only placed or accepted orders can be cancelled.'],
          ['item_missing', 'This dish is no longer in your cart.'], ['quantity_limit', 'Maximum 50 per dish.'],
        ]).get(code)
        throw new ApiError(reason ?? (res.status === 422 ? 'Choose a whole quantity from 1 to 50.' : 'Could not verify the change. Check your cart and orders.'))
      }
      const messages: Record<number, string> = {
        401: 'The email or password is incorrect.',
        404: 'This record was not found. Refresh and try again.',
        409: path.startsWith('/agent/') ? 'Conversation busy. Reopen it in a moment.' : 'This email is already registered. Try logging in.',
        422: 'Check the format and length of your details and try again.',
        429: 'Too many requests. Please wait a moment.',
      }
      throw new ApiError(messages[res.status] || 'Something went wrong. Please try again later.')
    }
    return res
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError('Connection interrupted. Check your connection and refresh.')
  }
}

export async function request<T>(path: string, method = 'GET', body?: object, token?: string): Promise<T> {
  const res = await fetchApi(path, method, body, token)
  try {
    return res.status === 204 ? undefined as T : await res.json()
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError('Could not reach Twiggy Genie. Check your connection and refresh before retrying.')
  }
}

export const account = async <T,>(path: string, method?: string, body?: object) => {
  const token = session.read()
  if (!token) throw new ApiError('Please log in again.')
  const result = await request<T>(path, method, body, token)
  // A late profile save must not restore a signed-out user's session.
  if (session.read() !== token) throw new ApiError('Session changed. Refresh to continue.')
  return result
}
export const errorText = (error: unknown) => error instanceof ApiError ? error.message : 'Unable to save your changes.'
