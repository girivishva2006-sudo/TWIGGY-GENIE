"""Direct user commands only. Never classify history, model replies, or tool output."""
import re
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..mcp.tools import Checkout, preview
from ..models.commerce import Confirmation, Order
from ..schemas.agent import Approval, ApprovalPreview, ChatResponse
from ..schemas.commerce import Confirm, Placement
from ..services import cart, orders
from ..services.catalog import CommerceError
from .memory import Constraints
from .render import ERRORS, describe


class CheckoutState(BaseModel):
    # Stored beside (never inside) Memory. Only 'public' can enter a response.
    public: Approval
    confirmation_id: UUID | None = None
    hard: Constraints | None = None
    armed: bool = False
    budget_override: bool = False

    @property
    def pending(self):
        return self.public.stage in ("awaiting_approval", "awaiting_high_value")


@dataclass(frozen=True)
class Command:
    kind: str
    resource: UUID | None = None


def command(message: str, private: bool, pending: bool):
    text = " ".join(message.casefold().replace("\u2019", "'").split())
    text = text.removeprefix("please ").rstrip(".!").removesuffix(" please")
    # Resource UUIDs are never approval tokens. The services check ownership.
    match = re.fullmatch(
        r"(?:(track|cancel)(?: my)?(?: order)?|(preview)(?: my)?(?: order)?(?: at)?(?: address)?) "
        r"([a-f0-9-]{36})", text)
    if match:
        try:
            return Command(match[1] or match[2], UUID(match[3]))
        except ValueError:
            return Command("clarify")
    if private:
        return Command("clarify")
    if text in {"checkout", "check out", "checkout my cart", "checkout the cart",
                "check out my cart", "check out the cart", "preview", "preview order", "preview my order",
                "place order", "place my order", "place the order", "order now"}:
        return Command("preview")
    if text in {"yes", "confirm", "yes confirm", "yes, confirm", "confirm order", "confirm my order"}:
        return Command("confirm")
    if text in {"confirm and override budget", "confirm and override my budget",
                "yes, confirm and override budget", "override budget and confirm"}:
        return Command("override")
    if text in {"confirm high value", "confirm high-value order", "confirm high value order"}:
        return Command("high")
    if text in {"no", "no thanks", "no, thanks", "reject", "don't place it", "no, don't place it",
                "do not place it", "no, do not place it", "cancel checkout", "stop", "nope",
                "no, don't place the order", "don't place the order", "do not place the order"}:
        return Command("reject")
    if text in {"cancel my order", "track my order", "track order", "cancel order"}:
        return Command(text.split()[0])
    if (re.search(r"\b(?:confirm\w*|approv\w*|checkout|cancel|place (?:my |the )?order|order immediately)\b", text)
            or (pending and re.match(r"^(?:yes|maybe|sure|okay|ok|go ahead|do it|yep|nope)\b", text))
            or (pending and text in {"why", "what", "proceed", "fine", "perhaps", "not sure", "hmm", "maybe later"})):
        return Command("clarify")


def retire(db, owner, state, stage="invalidated"):
    """Never retire a different conversation's newer preview."""
    cart.lock_owner(db, owner)
    db.execute(update(Confirmation).where(Confirmation.user_id == owner,
                                          Confirmation.id == state.confirmation_id).values(active=False))
    return CheckoutState(public=Approval(stage=stage))


def _reply(policy, state, text, *, error=None, tool=None, data=None):
    return ChatResponse(conversation_id=policy.conversation_id, response=text, error=error,
                        approval=state.public if state else None, provider_requests=0, usage=None,
                        traces=[], results=[{"tool": tool, "data": data}] if tool else [], latency_ms=0)


def _order_reply(policy, state, view, tool, error=None):
    text = f"Order {view.id}: {view.status}. Total: INR {view.total}."
    if error:
        text = "No new order was placed. " + text
    return _reply(policy, state, text, error=error, tool=tool, data=view.model_dump(mode="json"))


def _ask(policy, state, *, error=None):
    info = state.public
    action = info.required_action
    instruction = {
        "confirm": 'Reply "Yes, confirm" to approve this order, or "No" to reject.',
        "confirm_and_override_budget": 'Reply "Confirm and override budget" to approve this profile budget overrun, or "No".',
        "confirm_high_value": 'Separate approval required. Reply "Confirm high value" to place this order, or "No".',
    }[action]
    if info.stage == "awaiting_approval" and info.preview.requires_high_confirmation:
        instruction += " A separate high-value approval will still be required."
    data = info.preview.model_dump(mode="json")
    text = describe("preview_order", data) + "\n" + instruction
    return _reply(policy, state, text, error=error, tool="preview_order", data=data)


def handle(outer, owner, policy, state, cmd, events=None):
    """The conversation reservation UPDATE already holds the row lock.

    Existing commerce services commit their own sessions. Join the reservation
    transaction via SAVEPOINT so those commits cannot publish an order without
    its durable conversation receipt. No provider runs inside this transaction.
    """
    def service(name, function, *args, **kwargs):
        if events:
            return events.service(name, function, *args, **kwargs)
        return function(*args, **kwargs)

    kind = cmd.kind
    pending = state and state.pending
    if pending and (not state.armed or state.hard != policy.memory.hard):
        state = retire(outer, owner, state)
        pending = False
    if pending and kind in ("reject", "clarify", "track", "cancel", "preview"):
        state = retire(outer, owner, state, "rejected" if kind == "reject" else "invalidated")
    if kind == "reject":
        return state, _reply(policy, state, "Checkout rejected." if pending else "There is no pending checkout.")
    if kind == "clarify":
        return state, _reply(policy, state, 'No order action taken. Would you like a fresh preview? Say "Checkout".',
                             error="clarification_required")

    try:
        with Session(bind=outer.connection(), join_transaction_mode="create_savepoint",
                     expire_on_commit=False) as db:
            user = cart.lock_owner(db, owner)
            if kind in ("track", "cancel"):
                key = cmd.resource or (state.public.order_id if state else None)
                if kind == "cancel" and not cmd.resource and key:
                    other = db.scalar(select(Order.id).where(Order.user_id == owner, Order.id != key).limit(1))
                    if other:
                        key = None  # Never guess among multiple orders.
                if not key:
                    return state, _reply(policy, state, "Which order ID?", error="order_required")
                run = orders.cancel_order if kind == "cancel" else orders.track_order
                view = service(kind + "_order", run, db, user, key)
                return state, _order_reply(policy, state, view, kind + "_order")

            if kind == "preview":
                inputs = Checkout(address_id=cmd.resource, max_total=policy.memory.hard.max_total)
                raw = service("preview_order", preview, db, user, inputs, validate=policy.validate_cart)
                safe = ApprovalPreview.model_validate(raw, from_attributes=True)
                action = "confirm_and_override_budget" if safe.warnings else "confirm"
                state = CheckoutState(confirmation_id=raw.confirmation_id, hard=policy.memory.hard,
                                      public=Approval(stage="awaiting_approval", required_action=action,
                                                      preview=safe))
                return state, _ask(policy, state)

            if not pending:
                if state and state.public.stage == "completed":
                    view = service("track_order", orders.track_order, db, user, state.public.order_id)
                    return state, _order_reply(policy, state, view, "track_order", "already_completed")
                return state, _reply(policy, state, 'No pending approval. Say "Checkout" for a preview.',
                                     error="no_pending_approval")

            info = state.public
            token = Confirm(confirmation_id=state.confirmation_id)
            high = info.stage == "awaiting_high_value"
            override = bool(info.preview.warnings)
            required = "high" if high else "override" if override else "confirm"
            if kind != required or (not high and info.preview.requires_high_confirmation):
                service("check_preview", orders.check_preview, db, user, token, validate=policy.validate_cart)
                if kind != required:
                    code = "budget_override" if required == "override" else "clarification_required"
                    return state, _ask(policy, state, error=code)
                # The first explicit approval includes any required profile override.
                # A repeat of that message can never satisfy the next stage.
                info.stage = "awaiting_high_value"
                info.required_action = "confirm_high_value"
                state.budget_override = kind == "override"
                state.armed = False
                return state, _ask(policy, state)

            if high:
                token = service("confirm_high_value_order", orders.confirm_high_value, db, user, token)
            placement = Placement(confirmation_id=token.confirmation_id,
                                  override_budget=state.budget_override if high else kind == "override")
            placed = service("place_order", orders.place_order, db, user, placement, validate=policy.validate_cart)
            if events:
                events.cart = cart.view_cart(db, user)
            state = CheckoutState(public=Approval(stage="completed", order_id=placed.id))
            return state, _order_reply(policy, state, placed, "place_order")
    except CommerceError as exc:
        if state and state.pending:
            stage = "expired" if exc.code == "expired_confirmation" else "invalidated"
            state = retire(outer, owner, state, stage)
        text = ERRORS.get(exc.code, {
            "cannot_cancel": "Only placed or accepted orders can be cancelled.",
            "order_missing": "Order not found.",
            "address_missing": "Select one of your saved addresses.",
        }.get(exc.code, 'Checkout unavailable. Review the cart and request a fresh preview.'))
        return state, _reply(policy, state, text, error=exc.code)
