import { createOrderTracker, type OrderStatus } from './orderTracking'
export type { OrderStatus } from './orderTracking'
import { readOrderStream } from './orderStreamParser'
import { fetchApi, session } from './api'

export function watchOrders(
  onUpdate: (row: OrderStatus) => void,
  onConnection: (connected: boolean) => void,
) {
  const controller = new AbortController()
  const token = session.read()
  const tracker = createOrderTracker(onUpdate)
  let timer: number

  const active = () =>
    !controller.signal.aborted && !!token && session.read() === token

  async function connect() {
    if (!active() || !token) return

    try {
      const response = await fetchApi(
        '/orders/stream', 'GET', undefined, token,
        AbortSignal.any([controller.signal, AbortSignal.timeout(90000)]),
      )

      await readOrderStream(response, (event, data) => {
        if (!active()) return

        if (event === 'session_expired') {
          controller.abort()
          window.dispatchEvent(new Event('twiggy:expired'))
        } else if (event === 'tracking_error') {
          throw new Error('Tracking unavailable')
        } else if (event === 'order_snapshot') {
          tracker.snapshot(data)
          onConnection(true)
        } else if (event === 'order_status') {
          tracker.status(data)
        }
      })
    } catch {
      // Reconnect only the read-only tracking stream, never checkout.
    } finally {
      if (active()) {
        onConnection(false)
        timer = window.setTimeout(connect, 5000)
      }
    }
  }

  void connect()

  return () => {
    controller.abort()
    window.clearTimeout(timer)
  }
}
