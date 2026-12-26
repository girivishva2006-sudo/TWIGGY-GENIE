"""Short DB transactions around an unlocked, bounded orchestration turn."""
from datetime import UTC, datetime, timedelta
from time import monotonic
from uuid import UUID, uuid4

from anyio import to_thread
from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from ..core import database
from ..models.conversation import Conversation, Message
from ..models.user import User
from ..schemas.agent import ChatRequest, ChatResponse
from ..schemas.commerce import Basket
from ..schemas.stream import Status
from ..services.cart import view_cart
from . import approval
from .context import CART_READ, record_results, resolve
from .graph import run_turn
from .memory import (
    Clarify, Memory, Pending, overrides_account_allergy, public_response, remember, sanitize_response, visible,
)
from .policy import Policy
from .progress import Progress
from .provider import Call, Provider


def owned(owner, cid):
    return (Conversation.id == cid, Conversation.user_id == owner)


def available():
    return or_(Conversation.turn_id.is_(None), Conversation.reserved_until <= func.now())


def unavailable(db, owner, cid):
    if db.scalar(select(Conversation.id).where(*owned(owner, cid))) is None:
        raise HTTPException(404, "Conversation not found")
    raise HTTPException(409, "Conversation busy; refresh history before continuing")


def delete_conversation(db, owner, cid):
    state = db.scalar(delete(Conversation).where(*owned(owner, cid), available()).returning(Conversation.state))
    if state is None:
        unavailable(db, owner, cid)
    if state.get("checkout"):
        checkout = approval.CheckoutState.model_validate(state["checkout"])
        if checkout.pending:
            approval.retire(db, owner, checkout)
    db.commit()


def pack(memory, checkout):
    state = memory.model_dump(mode="json")
    if checkout:
        state["checkout"] = checkout.model_dump(mode="json")
    return state


def claim(db, owner, data, cid, token):
    until = datetime.now(UTC) + timedelta(minutes=5)
    if data.conversation_id:
        row = db.scalar(update(Conversation).where(*owned(owner, cid), available())
                        .values(turn_id=token, reserved_until=until).returning(Conversation))
        if not row:
            unavailable(db, owner, cid)
        return row
    row = Conversation(id=cid, user_id=owner, title=" ".join(visible(data.message).split())[:100],
                       state={}, turn_id=token, reserved_until=until)
    db.add(row)
    db.flush()
    return row


def reserve_stream(owner, data, events):
    # Ownership/conflict errors must precede the HTTP 200, but a reservation
    # must not itself dispatch a tool or approve an order.
    with database.SessionLocal.begin() as db:
        claim(db, owner, data, events.cid, events.token)


def release_stream(owner, events):
    """Only an unfinished turn can match. Never overwrite a completed receipt."""
    with database.SessionLocal.begin() as db:
        row = db.scalar(select(Conversation).where(*owned(owner, events.cid),
                        Conversation.turn_id == events.token).with_for_update())
        if not row:
            return
        private = row.state.get("checkout")
        if private:
            checkout = approval.CheckoutState.model_validate(private)
            if checkout.pending:
                retired = approval.retire(db, owner, checkout)
                row.state = {**row.state, "checkout": retired.model_dump(mode="json")}
        row.turn_id = row.reserved_until = None


def begin(owner: UUID, data: ChatRequest, events: Progress | None = None):
    text = visible(data.message)
    with database.SessionLocal.begin() as db:
        if events:
            row = db.scalar(select(Conversation).where(*owned(owner, events.cid),
                            Conversation.turn_id == events.token).with_for_update())
            if not row:
                raise HTTPException(409, "Turn superseded")
        else:
            row = claim(db, owner, data, data.conversation_id or uuid4(), uuid4())
        token = row.turn_id
        state = dict(row.state)
        private = state.pop("checkout", None)
        checkout = approval.CheckoutState.model_validate(private) if private else None
        memory = Memory.model_validate(state)
        user = db.get(User, owner)
        policy = Policy(row.id, token, memory, view_cart(db, user), bool(data.conversation_id), text)
        pending = memory.pending
        original = (memory.hard.model_copy(), memory.preferences.model_copy())
        refusal = text == data.message and overrides_account_allergy(policy.request, user.allergens)
        cmd = None if refusal else approval.command(
            data.message, text != data.message, bool(checkout and checkout.pending))
        unresolved = pending and pending.action == "constraint"
        if cmd and cmd.kind == "clarify" and text == data.message:
            # A compound checkout request cannot approve anything. Still retain
            # explicit limits (e.g. "checkout under INR 500") for the next preview.
            try:
                proposed = memory.model_copy(deep=True)
                remember(text, proposed)
                # Unrecognized approval language must never relax an existing cap.
                for field in type(memory.hard).model_fields:
                    value = getattr(proposed.hard, field)
                    current = getattr(memory.hard, field)
                    if value == current:
                        continue
                    if field == "allergens" or current is None:
                        setattr(memory.hard, field, value)
                    elif field in ("max_total", "max_eta", "max_spice") and value is not None:
                        setattr(memory.hard, field, min(current, value))
                    else:
                        raise Clarify("State the constraint change separately before checkout.", field)
            except Clarify as exc:
                if not unresolved:
                    memory.pending = Pending(action="constraint", question=str(exc), constraint=exc.field)
                    unresolved = True
        approval_blocked = unresolved and (
            cmd and (cmd.kind == "preview" or (checkout and checkout.pending
                                              and cmd.kind in ("confirm", "override", "high")))
        )
        if cmd and not approval_blocked:
            if cmd.kind in ("track", "cancel", "preview") and cmd.resource is not None:
                policy.history_ref = (cmd.kind, cmd.resource)
            if not unresolved:
                memory.pending = None
            checkout, result = approval.handle(db, owner, policy, checkout, cmd, events)
            if events and result.approval and result.approval.preview:
                events.cart = Basket.model_validate(result.approval.preview.model_dump())
            if unresolved and (cmd.kind == "clarify" or result.error == "no_pending_approval"):
                result.response = memory.pending.question
            memory.shown_chicken = []
            row.state = pack(memory, checkout)
            return policy, text, result

        # Any intervening turn breaks adjacency to the approval question, even
        # if a later model reply asks an unrelated yes/no question.
        if checkout and checkout.pending:
            checkout = approval.retire(db, owner, checkout)
            policy.invalidated_checkout = True
        if refusal:
            message, question = "", "I can't override your account allergy restrictions. No cart change was made."
            if not unresolved:
                memory.pending = Pending(action="constraint", constraint="allergens",
                                         question="Which allergen should I exclude? Account restrictions still apply.")
        elif text != data.message:
            message, question = "", pending.question if pending else "Please rephrase without private information."
        elif unresolved and cmd:
            message, question = "", pending.question
        elif unresolved and CART_READ.fullmatch(policy.request):
            policy.plan = Call("view_cart", {})
            message, question = "", None
        else:
            try:
                keep = unresolved and policy.request == "keep existing constraints"
                if unresolved and not keep:
                    explicit = Memory()
                    remember(text, explicit)
                    if pending.constraint not in explicit.hard.model_fields_set:
                        raise Clarify(pending.question, pending.constraint)
                if not keep:
                    remember(text, memory)
                if unresolved:
                    # An answer resolves only the constraint, never a commerce action.
                    memory.pending = None
                    message = ""
                    if not keep and pending.constraint == "allergens":
                        question = f"Active conversation exclusions: {', '.join(memory.hard.allergens)}."
                    else:
                        question = "Keeping existing constraints." if keep else "I updated your conversation constraints."
                    question += " Account restrictions still apply."
                else:
                    recent = db.scalars(select(Message).where(Message.conversation_id == row.id)
                                        .order_by(Message.sequence.desc()).limit(6)).all()
                    message, question = resolve(db, user, policy, recent)
                    policy.preferences_changed = original != (memory.hard, memory.preferences)
            except Clarify as exc:
                message, question = "", pending.question if unresolved else str(exc)
                if not unresolved:
                    memory.pending = Pending(action="constraint", question=question, constraint=exc.field)
        # Persist hard limits before any commerce write, even if the worker crashes.
        memory.shown_chicken = []
        row.state = pack(memory, checkout)
        return policy, message, question


def next_activity_timestamp(db, owner):
    # Serialize completion timestamps for the same account in PostgreSQL.
    db.execute(select(User.id).where(User.id == owner).with_for_update()).scalar_one()

    latest = db.scalar(
        select(func.max(Conversation.updated_at))
        .where(Conversation.user_id == owner)
    )
    now = datetime.now(UTC)

    if latest is not None:
        if latest.tzinfo is None:
            latest = latest.replace(tzinfo=UTC)
        if now <= latest:
            now = latest + timedelta(microseconds=1)

    return now


def finish(owner, policy, result):
    record_results(policy, result)
    cid = policy.conversation_id
    with database.SessionLocal.begin() as db:
        # Arm a prompt only when its visible message is persisted. Preserve the
        # private receipt even when later turns update ordinary conversation memory.
        active = (*owned(owner, cid), Conversation.turn_id == policy.turn_id)
        state = db.scalar(select(Conversation.state).where(*active).with_for_update())
        if state is None:
            raise HTTPException(409, "Turn superseded; check history and cart before continuing")
        private = state.get("checkout")
        checkout = approval.CheckoutState.model_validate(private) if private else None
        if checkout and checkout.pending and result.approval:
            checkout.armed = True
        saved = db.scalar(update(Conversation).where(*active)
                          .values(state=pack(policy.memory, checkout), turn_id=None,
                                  reserved_until=None, updated_at=next_activity_timestamp(db, owner)).returning(Conversation.id))
        if not saved:
            raise HTTPException(409, "Turn superseded; check history and cart before continuing")
        last = db.scalar(select(func.max(Message.sequence)).where(Message.conversation_id == cid)) or 0
        reply = public_response(result)
        user_text = visible(policy.message)
        if policy.history_ref:
            kind, resource = policy.history_ref
            target = str(resource)
            if kind == "preview":
                if (result.approval and result.approval.preview
                        and str(result.approval.preview.delivery.id) == target):
                    user_text = "Preview order at selected address"
            elif any(entry.get("tool") == kind + "_order"
                     and str((entry.get("data") or {}).get("id")) == target
                     for entry in result.results):
                user_text = f"{kind.title()} order {target}"
        for n, (role, content) in enumerate([("user", user_text), ("assistant", reply)], 1):
            db.add(Message(conversation_id=cid, sequence=last + n, role=role, content=content))


async def converse(owner: UUID, data: ChatRequest, provider: Provider, events: Progress | None = None):
    started = monotonic()
    try:
        policy, message, local = await to_thread.run_sync(begin, owner, data, events)
        if events:
            await events.committed()
        if isinstance(local, ChatResponse):
            result = local
        elif local:
            result = ChatResponse(conversation_id=policy.conversation_id, response=local, results=[],
                                  traces=[], usage=None, provider_requests=0, latency_ms=0)
        else:
            result = await run_turn(owner, message, provider, policy, events)
        if policy.invalidated_checkout:
            result.approval = approval.Approval(stage="invalidated")
        if events:
            await events.emit(Status(phase="saving"))
        await to_thread.run_sync(finish, owner, policy, result)
        if local:
            result.latency_ms = round((monotonic() - started) * 1000)
        return sanitize_response(result)
    except SQLAlchemyError:
        raise HTTPException(503, "Conversation storage unavailable; check orders and cart before continuing. "
                                 "Do not repeat approval.") from None
