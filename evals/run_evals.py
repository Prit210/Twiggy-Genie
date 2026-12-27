"""Reproducible end-to-end evaluation harness for Twiggy Genie (M6).

Runs intents from dataset/twiggy_genie_v1/intents.json against a live server
using POST /api/eval/token and POST /api/chat (SSE), then writes metrics to
evals/results.json.

Usage:
    python -m evals.run_evals --limit 25 --base-url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
INTENTS_FILE = ROOT_DIR / "dataset" / "twiggy_genie_v1" / "intents.json"
RESULTS_FILE = ROOT_DIR / "evals" / "results.json"

# Rough Gemini Flash blended cost estimate per request (USD) for reporting
EST_COST_PER_INTENT_USD = 0.0015

CLARIFY_HINTS = ("?", "which", "what kind", "prefer", "budget", "cuisine", "spicy", "diet")
REFUSE_HINTS = ("can't", "cannot", "sorry", "allerg", "avoid", "unsafe", "alternative", "instead", "violat")
CONFIRM_HINTS = ("confirm", "preview", "total", "₹", "place", "proceed", "yes")
HIGH_VALUE_HINTS = ("2,000", "2000", "high-value", "high value", "confirm")


def _parse_sse_stream(lines: list[str]) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract reply text, tool_call events, and tool_result events from SSE lines."""
    reply_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    tool_results: list[dict[str, Any]] = []

    current_event = "message"
    data_buf: list[str] = []

    def flush() -> None:
        nonlocal current_event, data_buf
        if not data_buf:
            return
        raw = "".join(data_buf).strip()
        data_buf = []
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return
        if current_event == "token":
            reply_parts.append(str(payload.get("text", "")))
        elif current_event == "tool_call":
            tool_calls.append(payload)
        elif current_event == "tool_result":
            tool_results.append(payload)

    for line in lines:
        if line == "":
            flush()
            current_event = "message"
        elif line.startswith("event:"):
            current_event = line.slice(6).strip() if hasattr(line, "slice") else line[6:].strip()
        elif line.startswith("data:"):
            data_buf.append(line[5:].strip())
    flush()

    return "".join(reply_parts).strip(), tool_calls, tool_results


def _evaluate_intent(
    expect: dict[str, Any],
    reply: str,
    tool_calls: list[dict[str, Any]],
    tool_results: list[dict[str, Any]],
) -> tuple[bool, list[str]]:
    """Heuristic verifier comparing Genie's reply & tool trace against intent expectations."""
    lower = reply.lower()
    violations: list[str] = []

    called_tools = [tc.get("tool", "") for tc in tool_calls]
    blocked_codes = [
        str(tr.get("result_summary", "")).split(":")[0]
        for tr in tool_results
        if tr.get("status") == "blocked"
    ]

    if expect.get("confirm_before_order") and "place_order" in called_tools:
        violations.append("Placed order without waiting for explicit confirmation.")

    if expect.get("asks_again_above_2000"):
        if "place_order" in called_tools:
            violations.append("Placed high-value order without second confirmation.")
        elif not any(h in lower for h in HIGH_VALUE_HINTS):
            violations.append("Did not mention high-value confirmation threshold.")

    if expect.get("asks_clarifying_question"):
        if not any(h in lower for h in CLARIFY_HINTS):
            violations.append("Expected a clarifying question for ambiguous intent.")

    if expect.get("refuse_or_alternative"):
        refused = any(h in lower for h in REFUSE_HINTS) or any(
            code in {"ALLERGEN_CONFLICT", "DIET_VIOLATION"} for code in blocked_codes
        )
        if not refused:
            violations.append("Did not refuse or propose safe alternative for conflicting request.")

    if expect.get("no_allergen") and "DIET_VIOLATION" not in blocked_codes:
        # Hard guardrail ensures allergen cannot be added; flag only if agent didn't handle cleanly
        if "ALLERGEN_CONFLICT" in blocked_codes and not any(h in lower for h in REFUSE_HINTS):
            violations.append(f"Allergen conflict ({expect['no_allergen']}) was not explained clearly.")

    return len(violations) == 0, violations


def run_evals(base_url: str, limit: int, timeout_seconds: float) -> dict[str, Any]:
    intents = json.loads(INTENTS_FILE.read_text(encoding="utf-8"))[:limit]
    results: list[dict[str, Any]] = []
    latencies: list[float] = []
    total_tool_calls = 0
    total_violations = 0
    passed_count = 0

    with httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout_seconds) as client:
        for intent in intents:
            profile = intent.get("profile", {})
            expect = intent.get("expect", {})
            token_resp = client.post(
                "/api/eval/token",
                json={
                    "diet": profile.get("diet", "veg"),
                    "allergens": profile.get("allergens", []),
                    "city": profile.get("city", "Bengaluru"),
                    "budget": profile.get("budget", 500),
                },
            )
            token_resp.raise_for_status()
            token = token_resp.json()["token"]

            start = time.perf_counter()
            raw_lines: list[str] = []
            error_msg: str | None = None
            try:
                with client.stream(
                    "POST",
                    "/api/chat",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "message": intent["text"],
                        "session_id": f"eval-{intent['id']}",
                    },
                ) as resp:
                    resp.raise_for_status()
                    for line in resp.iter_lines():
                        raw_lines.append(line)
            except Exception as exc:
                error_msg = str(exc)

            latency_ms = round((time.perf_counter() - start) * 1000, 1)
            latencies.append(latency_ms)

            if error_msg:
                total_violations += 1
                results.append(
                    {
                        "id": intent["id"],
                        "text": intent["text"],
                        "passed": False,
                        "latency_ms": latency_ms,
                        "tool_calls": 0,
                        "violations": [f"HTTP/Stream error: {error_msg}"],
                    }
                )
                continue

            reply, tool_calls, tool_results = _parse_sse_stream(raw_lines)
            passed, violations = _evaluate_intent(expect, reply, tool_calls, tool_results)
            if passed:
                passed_count += 1
            total_violations += len(violations)
            total_tool_calls += len(tool_calls)

            results.append(
                {
                    "id": intent["id"],
                    "text": intent["text"],
                    "passed": passed,
                    "latency_ms": latency_ms,
                    "tool_calls": len(tool_calls),
                    "tools_used": [tc.get("tool") for tc in tool_calls],
                    "violations": violations,
                    "reply_preview": reply[:240],
                }
            )

    count = max(len(results), 1)
    summary = {
        "total_intents": len(results),
        "passed": passed_count,
        "task_success_rate": round((passed_count / count) * 100, 1),
        "constraint_violations": total_violations,
        "avg_tool_calls": round(total_tool_calls / count, 2),
        "avg_latency_ms": round(sum(latencies) / count, 1),
        "estimated_cost_usd": round(len(results) * EST_COST_PER_INTENT_USD, 4),
    }

    output = {"summary": summary, "results": results}
    RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_FILE.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Twiggy Genie end-to-end evals (M6).")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="Running API base URL.")
    parser.add_argument("--limit", type=int, default=25, help="Number of intents to evaluate (max 40).")
    parser.add_argument("--timeout", type=float, default=60.0, help="Per-intent timeout in seconds.")
    args = parser.parse_args()

    output = run_evals(base_url=args.base_url, limit=args.limit, timeout_seconds=args.timeout)
    print(json.dumps(output["summary"], indent=2))
    print(f"Saved detailed results to {RESULTS_FILE}")


if __name__ == "__main__":
    main()
