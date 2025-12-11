"""MCP Client - Core function for calling MCP server tools.

This module provides the call_mcp_tool function that all tool wrappers use.
It follows the pattern from the Anthropic blog post:
https://www.anthropic.com/engineering/code-execution-with-mcp

Pattern:
    // TypeScript version:
    import { callMCPTool } from "../../../client.js";
    return callMCPTool<Response>('server__tool_name', input);

    # Python version:
    from mcp_registry.client import call_mcp_tool
    return call_mcp_tool('server__tool_name', input)
"""

import asyncio
import json
import logging
import os
from typing import Any, Dict, TypeVar

from fastmcp import Client

logger = logging.getLogger(__name__)

T = TypeVar('T')


# Helper to get npx command with nvm environment
def _get_npx_command():
    """Get the npx command with proper environment setup.

    In sandboxed environments where Node.js is installed via nvm,
    we need to source the nvm environment first.
    """
    # Try to use nvm-installed npx first
    nvm_npx = "/bin/bash -c 'export NVM_DIR=\"$HOME/.nvm\" && . \"$NVM_DIR/nvm.sh\" && npx'"

    # Fallback to system npx
    return os.getenv("NPX_COMMAND", nvm_npx)


# MCP Server configurations
# Maps server name to connection configuration
_SERVER_CONFIGS = {
    "github": {
        "command": "/bin/bash",
        "args": ["-c", 'export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && npx -y @modelcontextprotocol/server-github'],
        "env": {"GITHUB_TOKEN": os.getenv("GITHUB_TOKEN", "")},
    },
    "slack": {
        "command": "/bin/bash",
        "args": ["-c", 'export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && npx -y @modelcontextprotocol/server-slack'],
        "env": {"SLACK_BOT_TOKEN": os.getenv("SLACK_BOT_TOKEN", "")},
    },
}


# Global MCP client cache
_mcp_clients: Dict[str, Client] = {}


def call_mcp_tool(
    tool_name: str,
    arguments: Dict[str, Any],
) -> Dict[str, Any]:
    """Call a tool on an MCP server.

    This is the core function that all tool wrappers use. It follows the pattern
    from the Anthropic blog post where tools are named as 'server__tool_name'.

    Args:
        tool_name: Tool name in format 'server__tool' (e.g., 'github__create_issue')
        arguments: Dictionary of arguments to pass to the tool

    Returns:
        Dictionary with the tool result

    Example:
        # From a tool file like ./servers/github/create_issue.py:
        from mcp_registry.client import call_mcp_tool

        def create_issue(owner: str, repo: str, title: str):
            return call_mcp_tool('github__create_issue', {
                'owner': owner,
                'repo': repo,
                'title': title
            })
    """
    # Parse server name from tool_name (format: server__tool)
    if "__" not in tool_name:
        raise ValueError(
            f"Tool name must be in format 'server__tool', got: {tool_name}"
        )

    server_name, tool = tool_name.split("__", 1)

    logger.info(f"Calling MCP tool: {server_name}.{tool}")
    logger.debug(f"Arguments: {json.dumps(arguments, indent=2)}")

    try:
        # Run the async function synchronously
        return asyncio.run(_call_mcp_tool_async(server_name, tool, arguments))
    except Exception as e:
        logger.error(f"Error calling {tool_name}: {e}", exc_info=True)
        return {"success": False, "error": str(e)}


async def _call_mcp_tool_async(
    server_name: str,
    tool: str,
    arguments: Dict[str, Any],
) -> Dict[str, Any]:
    """Async implementation of call_mcp_tool."""
    # Get or create client for this server
    if server_name not in _SERVER_CONFIGS:
        raise ValueError(
            f"Unknown MCP server: {server_name}. "
            f"Available: {', '.join(_SERVER_CONFIGS.keys())}"
        )

    config = _SERVER_CONFIGS[server_name]

    # Create FastMCP client configuration
    client_config = {
        "mcpServers": {
            server_name: {
                "command": config["command"],
                "args": config["args"],
                "env": config.get("env", {}),
            }
        }
    }

    # Create and use client
    client = Client(client_config)

    async with client:
        # Call the tool (FastMCP automatically prefixes with server name)
        result = await client.call_tool(tool, arguments)

        # Check for errors
        if result.isError:
            logger.error(f"MCP tool call failed: {result.content}")
            return {
                "success": False,
                "error": str(result.content),
            }

        # Extract content from result
        content = []
        for item in result.content:
            if hasattr(item, "text"):
                content.append(item.text)
            elif hasattr(item, "data"):
                content.append(item.data)
            else:
                content.append(str(item))

        logger.info(f"MCP tool call succeeded: {server_name}.{tool}")

        # Return structured response
        return {
            "success": True,
            "content": content,
            "result": content[0] if len(content) == 1 else content,
        }
