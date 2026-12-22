"""Short DB transactions around an unlocked, bounded orchestration turn."""
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from anyio import to_thread
from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError

from ..core import database
from ..models.commerce import Order
from ..models.conversation import Conversation, Message
from ..models.user import Address, User
from ..schemas.agent import ChatRequest, ChatResponse
from ..services.cart import view_cart
from .context import record_results, resolve
from .graph import run_turn
from .memory import Clarify, Memory, Pending, remember, visible
from .policy import Policy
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
    removed = db.scalar(delete(Conversation).where(*owned(owner, cid), available()).returning(Conversation.id))
    if not removed:
        unavailable(db, owner, cid)
    db.commit()


def private_reference(db, owner, text):
    # An order/address UUID may be used for this call only after ownership lookup.
    # Unknown UUIDs (including checkout capabilities) never reach model or memory.
    match = re.fullmatch(r"(track|preview)(?: order)?(?: at)?(?: address)? ([0-9a-f-]{36})[.!?]?",
                         text.casefold())
    if not match:
        return None
    try:
        key = UUID(match[2])
    except ValueError:
        return None
    model = Order if match[1] == "track" else Address
    if db.scalar(select(model.id).where(model.id == key, model.user_id == owner)):
        return (Call("track_order", {"order_id": str(key)}) if model is Order
                else Call("preview_order", {"address_id": str(key)}))


def begin(owner: UUID, data: ChatRequest):
    text = visible(data.message)
    token = uuid4()
    until = datetime.now(UTC) + timedelta(minutes=5)
    with database.SessionLocal.begin() as db:
        if data.conversation_id:
            row = db.scalar(update(Conversation).where(*owned(owner, data.conversation_id), available())
                            .values(turn_id=token, reserved_until=until).returning(Conversation))
            if not row:
                unavailable(db, owner, data.conversation_id)
        else:
            row = Conversation(id=uuid4(), user_id=owner, title=" ".join(text.split())[:100],
                               state={}, turn_id=token, reserved_until=until)
            db.add(row)
            db.flush()
        recent = db.scalars(select(Message).where(Message.conversation_id == row.id)
                            .order_by(Message.sequence.desc()).limit(6)).all()
        memory = Memory.model_validate(row.state)
        user = db.get(User, owner)
        policy = Policy(row.id, token, memory, view_cart(db, user), bool(data.conversation_id), text)
        pending = memory.pending
        original = (memory.hard.model_copy(), memory.preferences.model_copy())
        if text != data.message:
            policy.plan = private_reference(db, owner, data.message)
            message = text
            question = None if policy.plan else "Please resend without credentials or private identifiers."
            if pending and pending.action == "constraint":
                question = pending.question
        else:
            try:
                if pending and pending.action == "constraint" and text.casefold() != "keep existing constraints":
                    explicit = Memory()
                    remember(text, explicit)
                    if pending.constraint not in explicit.hard.model_fields_set:
                        raise Clarify(pending.question, pending.constraint)
                remember(text, memory)
                message, question = resolve(db, user, policy, recent)
                policy.preferences_changed = original != (memory.hard, memory.preferences)
            except Clarify as exc:
                message, question = text, str(exc)
                memory.pending = Pending(action="constraint", question=question, constraint=exc.field)
        # Persist hard limits before any commerce write, even if the worker crashes.
        row.state = memory.model_dump(mode="json")
        return policy, message, question


def finish(owner, policy, result):
    record_results(policy.memory, result)
    cid = policy.conversation_id
    with database.SessionLocal.begin() as db:
        saved = db.scalar(update(Conversation).where(*owned(owner, cid), Conversation.turn_id == policy.turn_id)
                          .values(state=policy.memory.model_dump(mode="json"), turn_id=None,
                                  reserved_until=None, updated_at=datetime.now(UTC)).returning(Conversation.id))
        if not saved:
            raise HTTPException(409, "Turn superseded; check history and cart before continuing")
        last = db.scalar(select(func.max(Message.sequence)).where(Message.conversation_id == cid)) or 0
        for n, (role, content) in enumerate([("user", policy.message), ("assistant", result.response)], 1):
            db.add(Message(conversation_id=cid, sequence=last + n, role=role, content=visible(content)))


async def converse(owner: UUID, data: ChatRequest, provider: Provider):
    try:
        policy, message, question = await to_thread.run_sync(begin, owner, data)
        if question:
            result = ChatResponse(conversation_id=policy.conversation_id, response=question, results=[],
                                  traces=[], usage=None, provider_requests=0, latency_ms=0)
        else:
            result = await run_turn(owner, message, provider, policy)
        await to_thread.run_sync(finish, owner, policy, result)
        return result
    except SQLAlchemyError:
        raise HTTPException(503, "Conversation storage unavailable; check cart before retrying") from None
