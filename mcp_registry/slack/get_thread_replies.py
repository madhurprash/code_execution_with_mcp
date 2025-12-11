"""Get replies in a Slack message thread using MCP."""

from typing import Dict, Any
from mcp_registry.client import call_mcp_tool


def get_thread_replies(
    channel_id: str,
    thread_ts: str,
) -> Dict[str, Any]:
    """Get all replies in a message thread via MCP.

    Args:
        channel_id: Channel ID
        thread_ts: Thread timestamp (parent message timestamp)

    Returns:
        Dict with success status and replies list
    """
    return call_mcp_tool(
        tool_name="slack__get_thread_replies",
        arguments={
            "channel_id": channel_id,
            "thread_ts": thread_ts,
        },
    )
