import asyncio

from fastapi.testclient import TestClient

from src.mcp.server import mcp
from tests.conftest import create_eval_headers

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def test_mcp_mounted_and_requires_bearer_jwt(client: TestClient) -> None:
    health = client.get("/health").json()
    assert health["mcp_mounted"] is True

    # Missing token rejected
    no_auth = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert no_auth.status_code == 401

    # Invalid token rejected
    bad_auth = client.post(
        "/mcp",
        headers={"Authorization": "Bearer not-a-real-jwt"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert bad_auth.status_code == 401


def test_mcp_registers_all_eight_required_tools() -> None:
    tools = asyncio.run(mcp.list_tools())
    tool_names = {t.name for t in tools}
    assert EXPECTED_TOOLS.issubset(tool_names)


def test_mcp_authenticated_initialize_succeeds(client: TestClient) -> None:
    _, headers = create_eval_headers(client, diet="veg", city="Bengaluru")
    resp = client.post(
        "/mcp",
        headers={
            **headers,
            "Accept": "application/json, text/event-stream",
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pytest-client", "version": "1.0"},
            },
        },
    )
    assert resp.status_code == 200
    assert "Twiggy Genie MCP" in resp.text
