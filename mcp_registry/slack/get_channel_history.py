"""Get channel message history from Slack using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def get_channel_history(
    channel_id: str,
    limit: int = 100,
) -> Dict[str, Any]:
    """Retrieve recent messages from a channel via MCP.

    Args:
        channel_id: Channel ID
        limit: Maximum number of messages (default: 100)

    Returns:
        Dict with success status and messages list
    """
    return call_mcp_tool(
        tool_name="slack__get_channel_history",
        arguments={
            "channel_id": channel_id,
            "limit": limit,
        },
    )
