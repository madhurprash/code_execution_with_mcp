"""
Regular MCP Agent - LangChain Agent with Direct MCP Server Connection

This module implements a LangChain agent that connects directly to MCP servers
(GitHub) using the langchain-mcp-adapters library. Unlike code_exec_with_mcp_agent.py,
this agent does not use Amazon Bedrock Code Interpreter or code execution tools.
Instead, it connects directly to MCP servers and uses their tools natively.

Key Features:
- Direct MCP server connection via langchain-mcp-adapters
- No code execution sandbox
- Simple LangChain ReAct agent pattern
- Support for GitHub MCP server tools

Based on:
- LangChain MCP Integration: https://docs.langchain.com/oss/python/langchain/mcp
"""

import os
import sys
import json
import yaml
import logging
import argparse
import asyncio
from pathlib import Path
from dotenv import load_dotenv
from typing import Any, Dict, Optional

from langsmith import traceable
from langchain.agents import create_agent
from langchain_aws import ChatBedrockConverse
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langsmith.run_helpers import get_current_run_tree

# LangChain MCP adapters
try:
    from langchain_mcp_adapters.client import MultiServerMCPClient
except ImportError:
    print("\nError: langchain-mcp-adapters is not installed.")
    print("Please install it with: uv add langchain-mcp-adapters")
    sys.exit(1)

from utils import load_config, calculate_cost

# Load environment variables from .env file
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s,p%(process)s,{%(filename)s:%(lineno)d},%(levelname)s,%(message)s",
)
logger = logging.getLogger(__name__)


def _create_mcp_client() -> MultiServerMCPClient:
    """Create and configure MCP client with GitHub server.

    Returns:
        Configured MultiServerMCPClient instance
    """
    logger.info("Creating MCP client with GitHub server")

    # Check for GitHub token
    github_token = os.getenv("GITHUB_TOKEN")
    if not github_token:
        logger.warning("GITHUB_TOKEN not set - GitHub tools may not work properly")

    # Configure MCP servers
    mcp_config = {
        "github": {
            "transport": "stdio",
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-github"],
            "env": {
                "GITHUB_TOKEN": github_token or "",
            }
        }
    }

    logger.debug(f"MCP client config: {json.dumps({k: {**v, 'env': {'GITHUB_TOKEN': '***'}} for k, v in mcp_config.items()}, indent=2)}")

    # Create client
    client = MultiServerMCPClient(mcp_config)
    logger.info("MCP client created successfully")

    return client


async def _load_mcp_tools(
    client: MultiServerMCPClient,
):
    """Load tools from MCP servers.

    Args:
        client: Configured MCP client

    Returns:
        List of LangChain tools from MCP servers
    """
    logger.info("Loading tools from MCP servers")

    try:
        # Get tools from all configured servers
        tools = await client.get_tools()
        logger.info(f"Loaded {len(tools)} tools from MCP servers")

        # Log available tools
        tool_names = [tool.name for tool in tools]
        logger.debug(f"Available tools: {', '.join(tool_names)}")

        return tools
    except Exception as e:
        logger.error(f"Failed to load MCP tools: {e}", exc_info=True)
        raise


def _build_system_prompt() -> str:
    """Build the system prompt for the agent.

    Returns:
        System prompt string
    """
    return """You are a helpful AI assistant with access to GitHub tools via MCP servers.

You can help users with GitHub operations like:
- Creating and managing issues
- Searching repositories, code, and users
- Creating and forking repositories
- Managing branches and pull requests
- Reading and updating files

When using tools:
1. Always check what arguments a tool needs before calling it
2. Provide clear, specific responses
3. If a tool fails, explain what went wrong and suggest alternatives
4. Use the tools efficiently to accomplish user requests

Be concise but helpful in your responses."""


async def _create_agent_async(
    model_id: Optional[str] = None,
    region: Optional[str] = None,
    verbose: bool = True,
):
    """Create and configure the LangChain agent with MCP tools.

    Args:
        model_id: Amazon Bedrock model ID (uses config default if None)
        region: AWS region (uses config default if None)
        verbose: Enable verbose logging

    Returns:
        Tuple of (agent, checkpointer, mcp_client)
    """
    # Load config and use defaults if not specified
    config = load_config()
    if model_id is None:
        model_id = config.get("model_information", {}).get(
            "model_id", "us.anthropic.claude-sonnet-4-20250514-v1:0"
        )
    if region is None:
        region = config.get("model_information", {}).get("default_region", "us-west-2")

    logger.info(f"Creating agent with model {model_id} in region {region}")

    # Initialize language model
    llm = ChatBedrockConverse(
        model_id=model_id,
        region_name=region,
    )

    # Create MCP client
    mcp_client = _create_mcp_client()

    # Load tools from MCP servers
    tools = await _load_mcp_tools(mcp_client)

    if not tools:
        raise ValueError("No tools loaded from MCP servers")

    # Build system prompt
    system_prompt = _build_system_prompt()

    # Create in-memory checkpointer
    checkpointer = MemorySaver()

    # Disable parallel tool calling for Bedrock Converse API compatibility
    # Bedrock Converse API requires strict tool_use/tool_result pairing
    llm_with_config = llm.bind(parallel_tool_calls=False)

    # Create agent using same pattern as code_exec_with_mcp_agent
    agent = create_agent(
        model=llm_with_config,
        tools=tools,
        system_prompt=system_prompt,
        checkpointer=checkpointer,
    )

    logger.info("Agent created successfully with in-memory checkpointer")
    return agent, checkpointer, mcp_client


def _create_agent(
    model_id: Optional[str] = None,
    region: Optional[str] = None,
    verbose: bool = True,
):
    """Synchronous wrapper for _create_agent_async.

    Args:
        model_id: Amazon Bedrock model ID (uses config default if None)
        region: AWS region (uses config default if None)
        verbose: Enable verbose logging

    Returns:
        Tuple of (agent, checkpointer, mcp_client)
    """
    return asyncio.run(_create_agent_async(model_id, region, verbose))


@traceable(
    name="agent_query_execution",
    tags=["agent", "mcp", "github"],
)
async def _execute_agent_query(
    agent: Any,
    query: str,
    config: Dict[str, Any],
    model_id: str,
) -> Dict[str, Any]:
    """Execute a single agent query with LangSmith tracing.

    Args:
        agent: Configured agent
        query: User query
        config: LangGraph config with thread_id
        model_id: Model ID for cost calculation

    Returns:
        Dictionary with response and metrics
    """
    import time

    start_time = time.time()

    # Execute the agent (async)
    result = await agent.ainvoke(
        {"messages": [HumanMessage(content=query)]},
        config=config,
    )

    end_time = time.time()
    latency = end_time - start_time

    # Extract response text
    response_text = ""
    if "messages" in result:
        last_message = result["messages"][-1]
        if hasattr(last_message, "content"):
            response_text = last_message.content
        else:
            response_text = str(last_message)

    # Extract token usage from response
    input_tokens = 0
    output_tokens = 0

    # Try to extract token usage from result
    if "messages" in result:
        for msg in result["messages"]:
            if hasattr(msg, "usage_metadata"):
                metadata = msg.usage_metadata
                input_tokens += metadata.get("input_tokens", 0)
                output_tokens += metadata.get("output_tokens", 0)

    total_tokens = input_tokens + output_tokens

    # Calculate cost
    cost = calculate_cost(
        model_id,
        input_tokens,
        output_tokens,
    )

    # Get current run tree to add custom metadata
    run_tree = get_current_run_tree()
    if run_tree:
        run_tree.extra = {
            "model_id": model_id,
            "latency_seconds": latency,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "estimated_cost_usd": cost,
        }

    logger.debug(
        f"Query completed: latency={latency:.2f}s, "
        f"tokens={total_tokens}, cost=${cost:.6f}"
    )

    return {
        "response": response_text,
        "latency_seconds": latency,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "estimated_cost_usd": cost,
    }


async def _run_interactive_mode_async(
    agent,
    checkpointer,
    model_id: str,
) -> None:
    """Run agent in interactive mode with LangSmith tracing (async version).

    Args:
        agent: Configured agent
        checkpointer: Memory checkpointer for conversation history
        model_id: Model ID for cost calculation
    """
    logger.info("Starting interactive mode (type 'exit' to quit)")

    print("\n" + "=" * 80)
    print("Regular MCP Agent - Interactive Mode")
    print("=" * 80)
    print("\nType your queries below. The agent will use GitHub MCP tools to help you.")
    print("Type 'exit' to quit.\n")

    # Enable LangSmith tracing if API key is set
    if os.getenv("LANGSMITH_API_KEY"):
        os.environ["LANGSMITH_TRACING"] = "true"
        langsmith_project = os.getenv("LANGSMITH_PROJECT", "regular-mcp-agent")
        os.environ["LANGSMITH_PROJECT"] = langsmith_project
        logger.info(f"LangSmith tracing enabled (project: {langsmith_project})")
    else:
        logger.info("LangSmith tracing disabled (no API key)")

    # Thread ID for conversation history
    thread_id = "main_thread"
    config = {"configurable": {"thread_id": thread_id}}

    while True:
        try:
            # Get user input (in async context, use asyncio-compatible input)
            query = await asyncio.get_event_loop().run_in_executor(None, input, "\n>>> ")
            query = query.strip()

            if not query:
                continue

            if query.lower() in ["exit", "quit", "q"]:
                print("\nGoodbye!")
                break

            # Execute query with tracing
            logger.info(f"Processing query: {query}")

            print("\n" + "-" * 80)
            print("Response:")
            print("-" * 80)

            # Execute with tracing (async)
            result = await _execute_agent_query(agent, query, config, model_id)

            # Print response
            print(result["response"])
            print()

            # Print metrics
            if result["total_tokens"] > 0:
                print(f"\nMetrics:")
                print(f"  Latency: {result['latency_seconds']:.2f}s")
                print(f"  Tokens: {result['total_tokens']:,} "
                      f"(in: {result['input_tokens']:,}, out: {result['output_tokens']:,})")
                print(f"  Cost: ${result['estimated_cost_usd']:.6f}")

        except KeyboardInterrupt:
            print("\n\nInterrupted. Goodbye!")
            break
        except Exception as e:
            logger.error(f"Error processing query: {e}", exc_info=True)
            print(f"\nError: {e}")


def main() -> None:
    """Main entry point for the agent."""
    parser = argparse.ArgumentParser(
        description="Regular MCP Agent - LangChain Agent with Direct MCP Connection",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    # Interactive mode
    python regular_mcp_agent.py

    # Single query mode
    python regular_mcp_agent.py --query "Search for Python repositories with over 1000 stars"

    # With custom model
    python regular_mcp_agent.py --model us.anthropic.claude-sonnet-4-20250514-v1:0

    # Enable debug logging
    python regular_mcp_agent.py --debug

Environment Variables:
    GITHUB_TOKEN       - GitHub personal access token (required)
    AWS_REGION         - AWS region (default: us-west-2)
    AWS_PROFILE        - AWS profile to use
    LANGSMITH_API_KEY  - LangSmith API key (optional, for tracing)
""",
    )

    parser.add_argument(
        "--query",
        type=str,
        help="Single query to execute (if not provided, starts interactive mode)",
    )

    # Load config for defaults
    config = load_config()
    default_model_id = config.get("model_information", {}).get(
        "model_id", "us.anthropic.claude-sonnet-4-20250514-v1:0"
    )
    default_region = config.get("model_information", {}).get("default_region", "us-west-2")

    parser.add_argument(
        "--model",
        type=str,
        default=default_model_id,
        help=f"Amazon Bedrock model ID (default: {default_model_id})",
    )

    parser.add_argument(
        "--region",
        type=str,
        default=os.getenv("AWS_REGION", default_region),
        help=f"AWS region (default: {default_region})",
    )

    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging",
    )

    args = parser.parse_args()

    # Configure debug logging if requested
    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)
        logger.debug("Debug logging enabled")

    # Validate environment
    logger.info("Validating environment")

    # Check for required environment variables
    if not os.getenv("GITHUB_TOKEN"):
        logger.error("GITHUB_TOKEN environment variable is not set")
        print("\nError: GITHUB_TOKEN environment variable is required")
        print("Please set it in your .env file or environment")
        sys.exit(1)

    # Create agent
    try:
        logger.info("Creating agent with MCP tools...")
        agent, checkpointer, mcp_client = _create_agent(
            model_id=args.model,
            region=args.region,
            verbose=args.debug,
        )
    except Exception as e:
        logger.error(f"Failed to create agent: {e}", exc_info=True)
        print(f"\nError creating agent: {e}")
        sys.exit(1)

    # Create async wrapper function
    async def run_async():
        try:
            # Run single query or interactive mode
            if args.query:
                logger.info(f"Executing single query: {args.query}")
                # Thread ID for single query
                thread_id = "single_query_thread"
                config = {"configurable": {"thread_id": thread_id}}

                result = await _execute_agent_query(agent, args.query, config, args.model)
                print("\nResponse:")
                print("-" * 80)
                print(result["response"])
                print()
                print(f"Latency: {result['latency_seconds']:.2f}s")
                if result["total_tokens"] > 0:
                    print(f"Tokens: {result['total_tokens']:,}")
                    print(f"Cost: ${result['estimated_cost_usd']:.6f}")
            else:
                # Run in interactive mode
                await _run_interactive_mode_async(agent, checkpointer, args.model)
        finally:
            # Cleanup MCP client
            if mcp_client:
                logger.info("Cleaning up MCP client")
                # Note: MultiServerMCPClient cleanup is handled automatically

    # Run the async function
    asyncio.run(run_async())


if __name__ == "__main__":
    main()
