import type { Approval, Cart } from './stream'

export type Order = Pick<Cart, 'items' | 'total'> & {
  id: string; restaurant_name: string; status: string; eta_minutes: number
  history: { status: string; at: string }[]
}

export function approvalCommand(info?: Approval | null, cart?: Cart, now = Date.now()) {
  const p = info?.preview
  if (!p || !cart || !(Date.parse(p.expires_at) > now) || cart.total !== p.total ||
    cart.restaurant_id !== p.restaurant_id || cart.items.length !== p.items.length ||
    !cart.items.length || !cart.items.every(line => p.items.some(item => item.dish_id === line.dish_id &&
      item.quantity === line.quantity && item.price === line.price))) return
  if (info.stage === 'awaiting_high_value' && info.required_action === 'confirm_high_value'
    && p.requires_high_confirmation) return 'Confirm high value'
  if (info.stage !== 'awaiting_approval') return
  if (info.required_action === 'confirm_and_override_budget' && p.warnings.length) return 'Confirm and override budget'
  if (info.required_action === 'confirm' && !p.warnings.length) return 'Yes, confirm'
}

// A restored transcript isn't an actionable preview. Guard typed approvals too.
export function isApproval(text: string) {
  return /^(?:yes|(?:yes,? )?confirm(?: (?:my )?order| and override (?:my )?budget| high[ -]value(?: order)?)?|override budget and confirm)$/
    .test(text.toLowerCase().trim().replace(/\s+/g, ' ').replace(/^please /, '').replace(/[.!]+$/, '').replace(/ please$/, ''))
}

export const canCancel = (status: string) => status === 'PLACED' || status === 'ACCEPTED'
export const terminal = (status: string) => status === 'DELIVERED' || status === 'CANCELLED'
