"""Bounded, non-persistent LangGraph with request-local state and a shared RPM gate."""
import asyncio
from collections import deque
from dataclasses import dataclass, field, replace
from threading import Lock
from time import monotonic
from typing import TypedDict
from uuid import UUID

import httpx
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context

from ..core.database import settings
from ..schemas.agent import ChatResponse, ToolTrace, Usage
from ..schemas.commerce import Basket
from ..schemas.stream import CartUpdated, Status, ToolCompleted, ToolStarted
from .progress import Progress
from .provider import Call, Exchange, Provider, ProviderError, Reply
from .policy import CART_WRITES, READS, Policy
from .render import ERRORS, PROMPTS, describe, discovery_answer
from .tools import DECLARATIONS, dispatch, for_provider, prepare


class RateGate:
    """Fail fast; no queue, no shared credentials, and retries count as requests."""

    def __init__(self):
        self.starts = deque()
        self.lock = Lock()

    def take(self) -> bool:
        with self.lock:
            now = monotonic()
            while self.starts and self.starts[0] <= now - 60:
                self.starts.popleft()
            if len(self.starts) >= settings.agent_rpm:
                return False
            self.starts.append(now)
            return True


gate = RateGate()


@dataclass
class Turn:
    subject: UUID
    provider: Provider
    policy: Policy
    events: Progress | None = None
    started: float = field(default_factory=monotonic)
    requests: int = 0
    writes: set[tuple] = field(default_factory=set)
    traces: list[ToolTrace] = field(default_factory=list)
    results: list[dict] = field(default_factory=list)
    usage: Usage | None = None

    def remaining(self):
        return settings.agent_turn_timeout - (monotonic() - self.started)


class State(TypedDict, total=False):
    message: str
    history: list[Exchange]
    reply: Reply
    error: str


async def model(state: State, runtime: Runtime[Turn]):
    turn = runtime.context
    if turn.policy.plan:
        if not state["history"]:
            return {"reply": Reply(calls=(turn.policy.plan,))}
        if (turn.policy.food_query and turn.policy.plan.name == "search_restaurants"
                and len(state["history"]) == 1):
            # One bounded batch of menus from the verified, already-filtered search.
            rows = turn.results[0]["data"]["restaurants"]
            if rows:
                if len(state["history"]) >= settings.agent_max_iterations:
                    return {"error": "iteration_limit"}
                count = min(4, settings.agent_max_tools - len(turn.traces))
                if count <= 0:
                    return {"error": "tool_limit"}
                return {"reply": Reply(calls=tuple(Call("get_menu", {"restaurant_id": r["id"]})
                                                   for r in rows[:count]))}
        return {"reply": Reply(text="DONE")}
    if len(state["history"]) >= settings.agent_max_iterations:
        return {"error": "iteration_limit"}
    for attempt in range(2):
        if turn.remaining() <= 0:
            return {"error": "turn_timeout"}
        wait_before_request = getattr(turn.provider, "wait_before_request", None)
        if callable(wait_before_request):
            try:
                async with asyncio.timeout(turn.remaining()):
                    await wait_before_request()
            except TimeoutError:
                return {"error": "turn_timeout"}
        if turn.remaining() <= 0:
            return {"error": "turn_timeout"}
        if not gate.take():
            return {"error": "rate_limited"}
        if turn.events:
            await turn.events.emit(Status(phase="generating"))
        turn.requests += 1
        delay = 1.0
        try:
            async with asyncio.timeout(min(settings.agent_request_timeout, turn.remaining())):
                allowed = turn.policy.offered_tools()
                declarations = [t for t in DECLARATIONS if t["name"] in allowed]
                reply = await turn.provider.generate(state["message"], state["history"], declarations)
        except (TimeoutError, httpx.TimeoutException):
            error = "provider_timeout"
        except httpx.TransportError:
            error = "provider_unavailable"
        except ProviderError as exc:
            error = "rate_limited" if exc.status == 429 else "provider_unavailable"
            if exc.status not in (408, 429, 500, 502, 503, 504):
                return {"error": error}
            delay = max(delay, exc.retry_after)
        except Exception:
            return {"error": "provider_error"}
        else:
            if reply.usage:
                turn.usage = turn.usage or Usage()
                turn.usage.input_tokens += reply.usage.input_tokens
                turn.usage.output_tokens += reply.usage.output_tokens
                turn.usage.total_tokens += reply.usage.total_tokens
            return {"reply": reply}
        if attempt or delay > 5 or delay >= turn.remaining():
            return {"error": error}
        await asyncio.sleep(delay)


async def tools(state: State, runtime: Runtime[Turn]):
    turn = runtime.context
    reply = state["reply"]
    if len(turn.traces) + len(reply.calls) > settings.agent_max_tools:
        return {"error": "tool_limit"}
    seen = {c.id for entry in state["history"] for c in entry.reply.calls if c.id is not None}
    pending = []
    writes = turn.writes.copy()
    for call in reply.calls:
        if call.id is not None:
            if call.id in seen:
                return {"error": "duplicate_call"}
            seen.add(call.id)
        prepared = prepare(call, writes)
        if isinstance(prepared, ToolTrace):
            turn.traces.append(prepared)
            return {"error": prepared.code}
        policy = turn.policy
        if not policy.plan and call.name not in policy.offered_tools():
            return {"error": "clarification_required"}
        if call.name not in READS and not policy.allows_write(call, turn.results):
            return {"error": "clarification_required"}
        pending.append(replace(prepared, policy=policy))

    responses = []
    for prepared in pending:
        if turn.remaining() <= 0:
            return {"error": "turn_timeout"}
        if turn.events:
            await turn.events.emit(ToolStarted(tool=prepared.name))
        trace, data = await dispatch(turn.subject, prepared)
        if turn.events:
            await turn.events.emit(ToolCompleted(trace=trace))
            if trace.ok and trace.tool in CART_WRITES | {"preview_order"}:
                await turn.events.emit(CartUpdated(cart=Basket.model_validate(data)))
        turn.traces.append(trace)
        if not trace.ok:
            # Never let a model "fix" a rejection by dropping a restriction or replaying a write.
            return {"error": trace.code}
        if prepared.write_key is not None:
            turn.writes.add(prepared.write_key)
        turn.results.append({"tool": trace.tool, "data": data})
        responses.append(for_provider(data))
    return {"history": [*state["history"], Exchange(reply, responses)]}


builder = StateGraph(State, context_schema=Turn)
builder.add_node("model", model)
builder.add_node("tools", tools)
builder.add_edge(START, "model")
builder.add_conditional_edges("model", lambda s: END if s.get("error") or not s["reply"].calls else "tools")
builder.add_conditional_edges("tools", lambda s: END if s.get("error") else "model")
graph = builder.compile()


async def run_turn(subject: UUID, message: str, provider: Provider, policy: Policy,
                   events: Progress | None = None) -> ChatResponse:
    turn = Turn(subject, provider, policy, events)
    # No checkpointer or external LangSmith traces containing model messages.
    with tracing_context(enabled=False):
        state = await graph.ainvoke({"message": message, "history": []}, context=turn,
                                    config={"recursion_limit": 2 * settings.agent_max_iterations + 3})
    error = state.get("error")
    if (policy.food_query is not None and error) or (policy.discovery and turn.results and
            error in (None, "iteration_limit", "tool_limit", "clarification_required", "approval_unavailable")):
        answer = discovery_answer(policy, turn.results, error)
    elif error:
        answer = ERRORS.get(error, "I stopped this request. Check the results before trying again.")
    else:
        intent = state["reply"].text
        if turn.results:
            latest = turn.results[-1]
            answer = describe(latest["tool"], latest["data"])
            if policy.selection:
                answer = "Added the lowest-priced chicken dish among the options shown.\n" + answer
            if intent.startswith("ASK_") and intent in PROMPTS:
                answer += "\n" + PROMPTS[intent]
        elif policy.preferences_changed and intent in ("DONE", "ASK_DETAILS"):
            answer = "I updated your preferences for this conversation only."
        else:
            answer = PROMPTS.get(intent, PROMPTS["ASK_DETAILS"])
    return ChatResponse(conversation_id=policy.conversation_id, response=answer, traces=turn.traces, results=turn.results,
                        usage=turn.usage, provider_requests=turn.requests,
                        latency_ms=round((monotonic() - turn.started) * 1000), error=error)
