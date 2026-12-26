import json
import os
from collections.abc import AsyncGenerator
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams
from google.genai import types

from src.agent.prompts import build_genie_instruction
from src.config import settings
from src.models import User
from src.schemas.chat import ChatSSEEvent, ToolCallTrace

APP_NAME = "twiggy_genie"
DEFAULT_MODEL = "gemini-3.5-flash-lite"  #gemini-3.5-flash

# Shared in-memory session service for multi-turn conversations
_session_service = InMemorySessionService()


def _extract_tool_payload(response: Any) -> Any:
    """Unwrap an MCP CallToolResult dict into the underlying tool JSON payload."""
    if not isinstance(response, dict):
        return response

    structured = response.get("structuredContent")
    if isinstance(structured, dict):
        return structured

    content = response.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                try:
                    parsed = json.loads(block["text"])
                except (ValueError, TypeError):
                    continue
                if isinstance(parsed, dict):
                    return parsed

    return response


def _summarize_tool_result(response: Any) -> tuple[str, str]:
    """Return (summary, status) for a tool result payload."""
    payload = _extract_tool_payload(response)
    if isinstance(payload, dict):
        if payload.get("ok") is False:
            err = payload.get("error", {})
            code = err.get("code", "ERROR")
            msg = err.get("message", str(payload))
            status = "blocked" if code in {
                "DIET_VIOLATION",
                "ALLERGEN_CONFLICT",
                "RESTAURANT_CLOSED",
                "HIGH_VALUE_CONFIRM_REQUIRED",
                "INVALID_CONFIRMATION",
                "CONFIRMATION_USED",
                "CONFIRMATION_EXPIRED",
                "CART_CHANGED",
                "DIFFERENT_RESTAURANT",
            } else "error"
            return f"{code}: {msg}", status
        if "count" in payload:
            return f"Found {payload['count']} restaurant(s).", "success"
        if "total_dishes" in payload:
            name = payload.get("restaurant", {}).get("name", "restaurant")
            return f"Loaded {payload['total_dishes']} dishes from {name}.", "success"
        if "cart" in payload:
            cart = payload["cart"]
            return (
                f"Cart: {cart.get('total_items', 0)} item(s), total ₹{cart.get('total_amount', 0)}.",
                "success",
            )
        if "preview" in payload:
            prev = payload["preview"]
            return (
                f"Preview ready: total ₹{prev.get('total_amount', 0)}, ETA {prev.get('eta_minutes', '?')} min.",
                "success",
            )
        if "order" in payload:
            order = payload["order"]
            return (
                f"Order {order.get('id', '')} is {order.get('status', '')}.",
                "success",
            )
    text = str(payload)
    return (text[:160] + "...") if len(text) > 160 else text, "success"


def build_genie_agent(
    user: User,
    jwt_token: str,
    usual_order: dict[str, Any] | None = None,
    model: str = DEFAULT_MODEL,
) -> LlmAgent:
    """Create a per-request Genie LlmAgent bound to the user's Bearer JWT on /mcp."""
    mcp_url = f"{settings.base_url.rstrip('/')}/mcp"
    toolset = McpToolset(
        connection_params=StreamableHTTPConnectionParams(
            url=mcp_url,
            headers={"Authorization": f"Bearer {jwt_token}"},
        )
    )
    return LlmAgent(
        name="twiggy_genie",
        model=model,
        description="Twiggy Genie food-ordering assistant.",
        instruction=build_genie_instruction(user, usual_order=usual_order),
        tools=[toolset],
    )


async def run_genie_stream(
    user: User,
    jwt_token: str,
    message: str,
    session_id: str,
    usual_order: dict[str, Any] | None = None,
    model: str = DEFAULT_MODEL,
) -> AsyncGenerator[ChatSSEEvent, None]:
    """Run Genie via Google ADK and yield structured SSE events for chat streaming."""
    if not settings.gemini_api_key and not os.environ.get("GOOGLE_API_KEY"):
        yield ChatSSEEvent(
            event="error",
            data={
                "code": "MISSING_API_KEY",
                "message": "GEMINI_API_KEY is not configured in .env.",
            },
        )
        yield ChatSSEEvent(event="done", data={"session_id": session_id})
        return

    if settings.gemini_api_key and not os.environ.get("GOOGLE_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = settings.gemini_api_key

    agent = build_genie_agent(
        user=user,
        jwt_token=jwt_token,
        usual_order=usual_order,
        model=model,
    )
    runner = Runner(
        agent=agent,
        app_name=APP_NAME,
        session_service=_session_service,
    )

    existing_session = await _session_service.get_session(
        app_name=APP_NAME,
        user_id=user.id,
        session_id=session_id,
    )
    if existing_session is None:
        await _session_service.create_session(
            app_name=APP_NAME,
            user_id=user.id,
            session_id=session_id,
        )

    user_content = types.Content(
        role="user",
        parts=[types.Part(text=message)],
    )

    try:
        async for adk_event in runner.run_async(
            user_id=user.id,
            session_id=session_id,
            new_message=user_content,
        ):
            if not adk_event.content or not adk_event.content.parts:
                continue

            for part in adk_event.content.parts:
                if getattr(part, "function_call", None):
                    fc = part.function_call
                    trace = ToolCallTrace(
                        tool=fc.name,
                        args=dict(fc.args or {}),
                        status="started",
                    )
                    yield ChatSSEEvent(event="tool_call", data=trace.model_dump())

                elif getattr(part, "function_response", None):
                    fr = part.function_response
                    payload = _extract_tool_payload(fr.response)
                    summary, status = _summarize_tool_result(payload)
                    trace = ToolCallTrace(
                        tool=fr.name,
                        result_summary=summary,
                        status=status,  # type: ignore[arg-type]
                    )
                    yield ChatSSEEvent(event="tool_result", data=trace.model_dump())

                    if fr.name in {"add_to_cart", "view_cart"} and status == "success":
                        cart_data = payload.get("cart") if isinstance(payload, dict) else None
                        if isinstance(cart_data, dict):
                            yield ChatSSEEvent(
                                event="cart_update",
                                data=cart_data,
                            )
                    elif fr.name in {"place_order", "cancel_order", "track_order"} and status == "success":
                        order_data = payload.get("order") if isinstance(payload, dict) else None
                        if isinstance(order_data, dict):
                            yield ChatSSEEvent(
                                event="order_update",
                                data=order_data,
                            )

                elif getattr(part, "text", None):
                    yield ChatSSEEvent(
                        event="token",
                        data={"text": part.text},
                    )
    except Exception as exc:
        yield ChatSSEEvent(
            event="error",
            data={"code": "AGENT_ERROR", "message": str(exc)},
        )
    finally:
        yield ChatSSEEvent(event="done", data={"session_id": session_id})
