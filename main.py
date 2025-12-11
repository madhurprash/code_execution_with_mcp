"""
Code Execution with MCP - LangChain Agent with Filesystem Tool Discovery

This module implements an AI agent that uses Amazon Bedrock AgentCore Code Interpreter
to execute code that discovers and uses MCP tools organized in a filesystem structure.

Key Features:
- Filesystem-based tool discovery (progressive loading)
- Code execution in isolated sandbox
- MCP tool registry integration
- Token-efficient operation (98.7% reduction)

Based on:
- Anthropic: Code Execution with MCP
- LangChain: Filesystem Context Engineering
- AWS: Amazon Bedrock AgentCore Code Interpreter
"""

import os
import re
import sys
import json
import yaml
import logging
import argparse
import boto3
from constants import *
from pathlib import Path
from dotenv import load_dotenv
from typing import Any, Dict, Optional
from langchain.tools import tool
from langchain.agents import create_agent
from langchain_aws import ChatBedrockConverse
from langchain_core.prompts import PromptTemplate
from langgraph.checkpoint.memory import MemorySaver
from langchain_core.messages import HumanMessage
from botocore.exceptions import ClientError
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree

# Load environment variables from .env file
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s,p%(process)s,{%(filename)s:%(lineno)d},%(levelname)s,%(message)s",
)
logger = logging.getLogger(__name__)

# Global session state for boto3 clients
_dp_client = None  # Data plane client
_cp_client = None  # Control plane client
_interpreter_id: Optional[str] = None
_session_id: Optional[str] = None

# Global flag to track if environment is initialized in the code interpreter session
_env_initialized = False
_files_uploaded = False
_deps_installed = False
_nodejs_installed = False

# Global pricing data cache
_pricing_data: Optional[Dict[str, Any]] = None


def _load_pricing_data() -> Dict[str, Any]:
    """Load pricing data from YAML file.

    Returns:
        Dictionary with pricing data
    """
    global _pricing_data

    if _pricing_data is not None:
        return _pricing_data

    pricing_file = Path("model_pricing.yaml")
    if not pricing_file.exists():
        logger.warning("Pricing file not found, using default values")
        return {}

    try:
        with open(pricing_file, "r", encoding="utf-8") as f:
            _pricing_data = yaml.safe_load(f)
        logger.debug("Loaded pricing data from model_pricing.yaml")
        return _pricing_data
    except Exception as e:
        logger.error(f"Failed to load pricing data: {e}", exc_info=True)
        return {}


def _calculate_cost(
    model_id: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    """Calculate estimated cost based on token usage.

    Args:
        model_id: Amazon Bedrock model ID
        input_tokens: Number of input tokens
        output_tokens: Number of output tokens
        cache_read_tokens: Number of cache read tokens (prompt caching)
        cache_write_tokens: Number of cache write tokens (prompt caching)

    Returns:
        Estimated cost in dollars
    """
    pricing_data = _load_pricing_data()

    # Map Bedrock model ID to pricing model name
    model_mapping = pricing_data.get("bedrock_model_mapping", {})
    pricing_model = model_mapping.get(model_id)

    if not pricing_model:
        logger.warning(f"No pricing mapping for model {model_id}, using Sonnet 4.5 pricing")
        pricing_model = "claude-sonnet-4.5"

    # Get pricing for the model
    models_pricing = pricing_data.get("models", {})
    model_pricing = models_pricing.get(pricing_model)

    if not model_pricing:
        logger.warning(f"No pricing found for {pricing_model}, using default Sonnet 4.5 pricing")
        model_pricing = {
            "input": 0.003,
            "output": 0.015,
            "cache_read": 0.0003,
            "cache_write": 0.00375,
        }

    # Calculate costs (pricing is per 1000 tokens)
    input_cost = (input_tokens / 1000) * model_pricing.get("input", 0.003)
    output_cost = (output_tokens / 1000) * model_pricing.get("output", 0.015)
    cache_read_cost = (cache_read_tokens / 1000) * model_pricing.get("cache_read", 0.0003)
    cache_write_cost = (cache_write_tokens / 1000) * model_pricing.get("cache_write", 0.00375)

    total_cost = input_cost + output_cost + cache_read_cost + cache_write_cost

    return total_cost


def call_tool(
    tool_name: str,
    arguments: Dict[str, Any],
) -> Dict[str, Any]:
    """Call a tool on the Code Interpreter using invoke_code_interpreter API.

    This is the core helper function that wraps the boto3 invoke_code_interpreter call.
    It follows the pattern from the AWS AgentCore samples.

    Args:
        tool_name: Name of the tool to call (e.g., 'executeCommand', 'writeFiles', 'executeCode')
        arguments: Dictionary of arguments to pass to the tool

    Returns:
        Dictionary with the tool result

    Example:
        result = call_tool("executeCommand", {"command": "pip install requests"})
    """
    global _dp_client, _interpreter_id, _session_id

    if not _dp_client or not _interpreter_id or not _session_id:
        raise RuntimeError(
            "Code Interpreter not initialized. Call _get_or_create_code_client first."
        )

    logger.debug(f"Calling tool: {tool_name}")
    logger.debug(f"Arguments: {json.dumps(arguments, indent=2, default=str)}")

    try:
        response = _dp_client.invoke_code_interpreter(
            codeInterpreterIdentifier=_interpreter_id,
            sessionId=_session_id,
            name=tool_name,
            arguments=arguments,
        )

        # Process the stream and extract result
        for event in response["stream"]:
            if "result" in event:
                result = event["result"]
                logger.debug(f"Tool result: {json.dumps(result, indent=2, default=str)}")
                return result

        # If no result found in stream
        logger.warning(f"No result found in stream for tool: {tool_name}")
        return {"isError": True, "content": [{"text": "No result in response stream"}]}

    except Exception as e:
        logger.error(f"Error calling tool {tool_name}: {e}", exc_info=True)
        return {"isError": True, "content": [{"text": f"Tool execution error: {str(e)}"}]}


def _collect_mcp_registry_files() -> list[dict[str, str]]:
    """Collect all MCP registry files for upload to sandbox.

    Returns:
        List of dicts with 'path' and 'text' keys for each file
    """
    logger.info("Collecting MCP registry files for upload")

    files_to_upload = []
    mcp_path = Path(MCP_REGISTRY_PATH)

    if not mcp_path.exists():
        logger.warning(f"MCP registry path not found: {MCP_REGISTRY_PATH}")
        return []

    # Walk through all Python files in mcp_registry
    for py_file in mcp_path.rglob("*.py"):
        try:
            with open(py_file, "r", encoding="utf-8") as f:
                content = f.read()

            # Create relative path for sandbox
            # py_file is already relative to cwd, so just use it as-is
            relative_path = py_file

            files_to_upload.append(
                {
                    "path": str(relative_path),
                    "text": content,
                }
            )
            logger.debug(f"Added file: {relative_path}")

        except Exception as e:
            logger.warning(f"Failed to read {py_file}: {e}")
            continue

    logger.info(f"Collected {len(files_to_upload)} files for upload")
    return files_to_upload


def _build_system_prompt() -> str:
    """Build system prompt from file.

    Loads the system prompt from CODE_EXEC_SYSTEM_PROMPT_FPATH defined in constants.py.

    Returns:
        System prompt string
    """
    logger.info(f"Loading system prompt from {CODE_EXEC_SYSTEM_PROMPT_FPATH}")

    prompt_path = Path(CODE_EXEC_SYSTEM_PROMPT_FPATH)
    if not prompt_path.exists():
        error_msg = f"System prompt file not found at {CODE_EXEC_SYSTEM_PROMPT_FPATH}"
        logger.error(error_msg)
        raise FileNotFoundError(error_msg)

    try:
        with open(prompt_path, "r", encoding="utf-8") as f:
            system_prompt = f.read()

        logger.debug(f"Loaded system prompt ({len(system_prompt)} chars)")
        return system_prompt

    except Exception as e:
        logger.error(f"Failed to load system prompt: {e}", exc_info=True)
        raise


def _get_or_create_code_client(
    region: str,
    timeout_seconds: int = 8 * 60 * 60,  # up to 8 hours
) -> None:
    """Initialize boto3 clients and ensure an ACTIVE Code Interpreter session exists.

    If there is no session or the previous one has stopped/timed out,
    start a new session and reset the sandbox-init flags so that files,
    deps, and env vars are re-applied exactly once per session.

    Args:
        region: AWS region for the Code Interpreter
        timeout_seconds: Session timeout in seconds (default: 8 hours)
    """
    global _dp_client, _cp_client, _interpreter_id, _session_id
    global _env_initialized, _files_uploaded, _deps_installed, _nodejs_installed

    # Create boto3 clients once per process
    if _dp_client is None or _cp_client is None:
        logger.info("Creating boto3 clients for Code Interpreter")
        _dp_client = boto3.client("bedrock-agentcore", region_name=region)
        _cp_client = boto3.client("bedrock-agentcore-control", region_name=region)
        logger.info("Boto3 clients created successfully")

    # Get or create Code Interpreter
    if _interpreter_id is None:
        if CODE_INTERPRETER_ID:
            # Use existing interpreter from environment
            logger.info(f"Using existing Code Interpreter: {CODE_INTERPRETER_ID}")
            _interpreter_id = CODE_INTERPRETER_ID
        else:
            # Create new interpreter
            logger.info("Creating new Code Interpreter")
            if not CODE_INTERPRETER_ROLE_ARN:
                raise ValueError(
                    "CODE_INTERPRETER_ROLE_ARN must be set in environment "
                    "to create a new Code Interpreter"
                )

            try:
                interpreter_response = _cp_client.create_code_interpreter(
                    name=CODE_INTERPRETER_NAME,
                    description=CODE_INTERPRETER_DESCRIPTION,
                    executionRoleArn=CODE_INTERPRETER_ROLE_ARN,
                    networkConfiguration={"networkMode": "PUBLIC"},
                )
                _interpreter_id = interpreter_response["codeInterpreterId"]
                logger.info(f"Created new Code Interpreter: {_interpreter_id}")
            except Exception as e:
                logger.error(f"Failed to create Code Interpreter: {e}", exc_info=True)
                raise

    # No session yet → start a fresh one
    if _session_id is None:
        logger.info("Starting new Code Interpreter session")
        try:
            session_response = _dp_client.start_code_interpreter_session(
                codeInterpreterIdentifier=_interpreter_id,
                name="mcp-session",
                sessionTimeoutSeconds=timeout_seconds,
            )
            _session_id = session_response["sessionId"]
            logger.info(f"Started new session: {_session_id}")

            # Reset per-session flags
            _env_initialized = False
            _files_uploaded = False
            _deps_installed = False
            _nodejs_installed = False
            return
        except Exception as e:
            logger.error(f"Failed to start session: {e}", exc_info=True)
            raise

    # We *do* have a session; check if it's still ACTIVE
    try:
        resp = _dp_client.get_code_interpreter_session(
            codeInterpreterIdentifier=_interpreter_id,
            sessionId=_session_id,
        )
        status = resp.get("status")
        logger.debug(f"Current session status: {status}")
    except ClientError as e:
        # Treat any client error as "session is gone"
        logger.warning(f"Failed to check session status: {e}")
        status = "UNKNOWN"

    if status not in ["ACTIVE", "READY"]:
        # Session is STOPPING / STOPPED / unknown → start a new one
        logger.info(f"Session is {status}, starting new session")
        try:
            _dp_client.stop_code_interpreter_session(
                codeInterpreterIdentifier=_interpreter_id,
                sessionId=_session_id,
            )
        except Exception as e:
            logger.debug(f"Error stopping old session: {e}")

        try:
            session_response = _dp_client.start_code_interpreter_session(
                codeInterpreterIdentifier=_interpreter_id,
                name="mcp-session",
                sessionTimeoutSeconds=timeout_seconds,
            )
            _session_id = session_response["sessionId"]
            logger.info(f"Started new session: {_session_id}")

            # New sandbox → reset per-session flags so init runs again
            _env_initialized = False
            _files_uploaded = False
            _deps_installed = False
            _nodejs_installed = False
        except Exception as e:
            logger.error(f"Failed to start new session: {e}", exc_info=True)
            raise


@tool
def execute_python(
    code: str,
    description: str = "",
) -> str:
    """Execute Python code in Amazon Bedrock AgentCore Code Interpreter sandbox.

    This tool executes Python code in an isolated sandbox environment with:
    - Access to MCP tool registry (automatically uploaded)
    - Python 3.12 runtime
    - Common libraries (requests, pandas, numpy, etc.)
    - Environment variables for authentication
    - Persistent session state

    Args:
        code: Python code to execute
        description: Optional description of what the code does

    Returns:
        JSON string with execution results including stdout, stderr, and exitCode
    """
    global _env_initialized, _files_uploaded, _deps_installed, _nodejs_installed

    if description:
        logger.info(f"Executing code: {description}")
    else:
        logger.info("Executing code")

    try:
        region = os.getenv("AWS_REGION", DEFAULT_REGION)

        # Initialize Code Interpreter session
        _get_or_create_code_client(region)

        # 1) Install Node.js once per sandbox session (required for MCP servers)
        if not _nodejs_installed:
            logger.info("Installing Node.js in sandbox for MCP servers")
            try:
                # Install Node.js using nvm (Node Version Manager)
                # This is more reliable than apt-get in containerized environments
                nodejs_install_commands = [
                    # Install curl if not present
                    "apt-get update && apt-get install -y curl",
                    # Install nvm
                    "curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.0/install.sh | bash",
                    # Source nvm and install Node.js LTS
                    'export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && nvm install --lts && nvm use --lts',
                ]

                for cmd in nodejs_install_commands:
                    logger.info(f"Running: {cmd[:50]}...")
                    result = call_tool("executeCommand", {"command": cmd})
                    if result.get("isError"):
                        logger.warning(f"Command had issues: {result}")
                    else:
                        stdout = result.get("structuredContent", {}).get("stdout", "")
                        if stdout:
                            logger.debug(f"Output: {stdout[:200]}")

                # Verify Node.js installation
                verify_result = call_tool(
                    "executeCommand",
                    {"command": 'export NVM_DIR="$HOME/.nvm" && . "$NVM_DIR/nvm.sh" && node --version && npm --version'}
                )

                if not verify_result.get("isError"):
                    stdout = verify_result.get("structuredContent", {}).get("stdout", "")
                    logger.info(f"Node.js installed successfully: {stdout}")
                    _nodejs_installed = True
                else:
                    logger.error(f"Node.js installation verification failed: {verify_result}")

            except Exception as e:
                logger.error(f"Failed to install Node.js: {e}", exc_info=True)
                logger.warning("MCP server tools may not work without Node.js")

        # 2) Upload MCP registry files once per sandbox session
        if not _files_uploaded:
            logger.info("Uploading MCP registry files to sandbox")
            files_to_upload = _collect_mcp_registry_files()

            if files_to_upload:
                try:
                    upload_result = call_tool("writeFiles", {"content": files_to_upload})
                    if not upload_result.get("isError"):
                        logger.info(
                            f"Successfully uploaded {len(files_to_upload)} files to sandbox"
                        )
                        _files_uploaded = True
                    else:
                        logger.error(f"Failed to upload files: {upload_result}")
                except Exception as e:
                    logger.error(f"Failed to upload files: {e}", exc_info=True)
            else:
                logger.warning("No MCP registry files found to upload")

        # 3) Install Python dependencies once per sandbox session
        if not _deps_installed:
            logger.info("Installing MCP dependencies in sandbox")
            try:
                for dep in MCP_DEPENDENCIES:
                    logger.info(f"Installing {dep}...")
                    install_result = call_tool(
                        "executeCommand",
                        {"command": f"pip install {dep}"},
                    )
                    if not install_result.get("isError"):
                        stdout = install_result.get("structuredContent", {}).get(
                            "stdout", ""
                        )
                        if stdout:
                            logger.debug(f"Install output:\n{stdout}")
                    else:
                        logger.warning(f"Failed to install {dep}: {install_result}")
                _deps_installed = True
                logger.info("All dependencies installed successfully")
            except Exception as e:
                logger.error(f"Failed to install dependencies: {e}", exc_info=True)

        # 4) Initialize env vars once per sandbox session
        if not _env_initialized:
            logger.info(
                "Initializing environment variables in code interpreter session"
            )
            env_vars = {
                "SLACK_BOT_TOKEN": os.getenv("SLACK_BOT_TOKEN", ""),
                "GITHUB_TOKEN": os.getenv("GITHUB_TOKEN", ""),
            }
            env_setup = "import os\n"
            for key, value in env_vars.items():
                if value:
                    escaped_value = value.replace("'", "\\'")
                    env_setup += f"os.environ['{key}'] = '{escaped_value}'\n"

            code = env_setup + "\n" + code
            _env_initialized = True
            logger.info("Environment variables initialized")

        if description:
            code = f"# {description}\n{code}"

        logger.debug(f"Generated code:\n{code}")

        # 5) Execute code in the *same* sandbox session, keeping context
        result = call_tool(
            "executeCode",
            {
                "code": code,
                "language": "python",
                "clearContext": False,  # keep variables/imports across calls
            },
        )

        if result and not result.get("isError"):
            logger.info("Code execution completed successfully")
            return json.dumps(result, indent=2)

        logger.error(f"Code execution failed: {result}")
        return json.dumps(
            {
                "isError": True,
                "content": result.get("content", [{"text": "No result returned"}]),
            }
        )

    except Exception as e:
        logger.error(f"Code execution failed: {e}", exc_info=True)
        return json.dumps(
            {
                "isError": True,
                "content": [{"text": f"Execution error: {str(e)}"}],
            }
        )


@tool
def list_directory(
    path: str = "mcp_registry",
) -> str:
    """List contents of a directory.

    Use this tool to explore the MCP registry filesystem structure and discover
    available services and tools.

    Args:
        path: Directory path to list (default: mcp_registry)

    Returns:
        JSON string with directory contents
    """
    logger.info(f"Listing directory: {path}")

    try:
        target_path = Path(path)
        if not target_path.exists():
            return json.dumps({"error": f"Directory not found: {path}"})

        if not target_path.is_dir():
            return json.dumps({"error": f"Not a directory: {path}"})

        entries = []
        for entry in sorted(target_path.iterdir()):
            entry_info = {
                "name": entry.name,
                "type": "directory" if entry.is_dir() else "file",
                "path": str(entry),
            }
            entries.append(entry_info)

        result = {
            "path": str(target_path),
            "entries": entries,
            "count": len(entries),
        }

        logger.debug(f"Listed {len(entries)} entries in {path}")
        return json.dumps(result, indent=2)

    except Exception as e:
        logger.error(f"Failed to list directory: {e}", exc_info=True)
        return json.dumps({"error": str(e)})


@tool
def glob_search(
    pattern: str,
    base_path: str = "mcp_registry",
) -> str:
    """Search for files matching a glob pattern.

    Use this tool to find specific files or tools in the MCP registry using
    patterns like "*.py", "github/*.py", etc.

    Args:
        pattern: Glob pattern to match (e.g., "*.py", "github/*.py")
        base_path: Base directory to search from (default: mcp_registry)

    Returns:
        JSON string with matching file paths
    """
    logger.info(f"Glob search: {pattern} in {base_path}")

    try:
        search_path = Path(base_path)
        if not search_path.exists():
            return json.dumps({"error": f"Base path not found: {base_path}"})

        # Use rglob for recursive search if ** is in pattern
        if "**" in pattern:
            matches = list(search_path.rglob(pattern.replace("**/", "")))
        else:
            matches = list(search_path.glob(pattern))

        result = {
            "pattern": pattern,
            "base_path": str(search_path),
            "matches": [str(m) for m in sorted(matches)],
            "count": len(matches),
        }

        logger.debug(f"Found {len(matches)} matches for pattern: {pattern}")
        return json.dumps(result, indent=2)

    except Exception as e:
        logger.error(f"Glob search failed: {e}", exc_info=True)
        return json.dumps({"error": str(e)})


@tool
def grep_search(
    pattern: str,
    path: str = "mcp_registry",
    file_pattern: str = "*.py",
) -> str:
    """Search for text pattern in files using regex.

    Use this tool to find specific functions, classes, or text within the
    MCP registry files.

    Args:
        pattern: Regex pattern to search for
        path: Directory to search in (default: mcp_registry)
        file_pattern: File pattern to search (default: *.py)

    Returns:
        JSON string with matching files and line numbers
    """
    logger.info(f"Grep search: '{pattern}' in {path}/{file_pattern}")

    try:
        search_path = Path(path)
        if not search_path.exists():
            return json.dumps({"error": f"Path not found: {path}"})

        regex = re.compile(pattern)
        matches = []

        # Find all matching files
        if search_path.is_file():
            files_to_search = [search_path]
        else:
            files_to_search = list(search_path.rglob(file_pattern))

        # Search in each file
        for file_path in files_to_search:
            if not file_path.is_file():
                continue

            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    for line_num, line in enumerate(f, 1):
                        if regex.search(line):
                            matches.append(
                                {
                                    "file": str(file_path),
                                    "line": line_num,
                                    "content": line.strip(),
                                }
                            )
            except Exception as e:
                logger.debug(f"Skipping file {file_path}: {e}")
                continue

        result = {
            "pattern": pattern,
            "path": str(search_path),
            "matches": matches,
            "count": len(matches),
            "files_searched": len(files_to_search),
        }

        logger.debug(f"Found {len(matches)} matches across {len(files_to_search)} files")
        return json.dumps(result, indent=2)

    except Exception as e:
        logger.error(f"Grep search failed: {e}", exc_info=True)
        return json.dumps({"error": str(e)})


@tool
def read_file_tool(
    file_path: str,
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
) -> str:
    """Read contents of a file, optionally with line range.

    Use this tool to examine specific MCP tool implementations or read
    documentation files.

    Args:
        file_path: Path to file to read
        start_line: Optional starting line number (1-indexed)
        end_line: Optional ending line number (1-indexed)

    Returns:
        JSON string with file contents
    """
    logger.info(f"Reading file: {file_path}")

    try:
        target_path = Path(file_path)
        if not target_path.exists():
            return json.dumps({"error": f"File not found: {file_path}"})

        if not target_path.is_file():
            return json.dumps({"error": f"Not a file: {file_path}"})

        with open(target_path, "r", encoding="utf-8") as f:
            lines = f.readlines()

        # Apply line range if specified
        if start_line is not None or end_line is not None:
            start_idx = (start_line - 1) if start_line else 0
            end_idx = end_line if end_line else len(lines)
            selected_lines = lines[start_idx:end_idx]
        else:
            selected_lines = lines

        result = {
            "file": str(target_path),
            "total_lines": len(lines),
            "start_line": start_line or 1,
            "end_line": end_line or len(lines),
            "content": "".join(selected_lines),
        }

        logger.debug(
            f"Read {len(selected_lines)} lines from {file_path} "
            f"(total: {len(lines)} lines)"
        )
        return json.dumps(result, indent=2)

    except Exception as e:
        logger.error(f"Failed to read file: {e}", exc_info=True)
        return json.dumps({"error": str(e)})


def _create_agent_executor(
    model_id: str = DEFAULT_MODEL_ID,
    region: str = DEFAULT_REGION,
    verbose: bool = True,
):
    """Create and configure the LangChain agent executor using ReAct pattern.

    Args:
        model_id: Amazon Bedrock model ID
        region: AWS region
        verbose: Enable verbose logging

    Returns:
        Tuple of (agent, checkpointer)
    """
    logger.info(f"Creating agent with model {model_id} in region {region}")

    # Initialize language model
    llm = ChatBedrockConverse(
        model_id=model_id,
        region_name=region,
    )

    # Create list of tools
    tools = [execute_python, list_directory, glob_search, grep_search, read_file_tool]

    # Build custom ReAct prompt template with system prompt
    system_prompt = _build_system_prompt()

    # Create in-memory checkpointer
    checkpointer = MemorySaver()

    # Create ReAct agent with checkpointer
    agent = create_agent(
        model=llm,
        tools=tools,
        system_prompt=system_prompt,
        checkpointer=checkpointer,
    )
    logger.info("Agent executor created successfully with in-memory checkpointer")
    return agent, checkpointer


@traceable(
    name="agent_query_execution",
    tags=["agent", "interactive"],
)
def _execute_agent_query(
    agent: Any,
    query: str,
    config: Dict[str, Any],
    model_id: str,
) -> Dict[str, Any]:
    """Execute a single agent query with LangSmith tracing.

    This function wraps the agent invocation with @traceable to automatically
    log metrics to LangSmith including input/output tokens, cost, and latency.

    Args:
        agent: Configured agent executor
        query: User query
        config: LangGraph config with thread_id
        model_id: Model ID for cost calculation

    Returns:
        Dictionary with response and metrics
    """
    import time

    start_time = time.time()

    # Execute the agent
    result = agent.invoke(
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
    cache_read_tokens = 0
    cache_write_tokens = 0

    # Try to extract token usage from result
    if "messages" in result:
        for msg in result["messages"]:
            if hasattr(msg, "usage_metadata"):
                metadata = msg.usage_metadata
                input_tokens += metadata.get("input_tokens", 0)
                output_tokens += metadata.get("output_tokens", 0)

                # Check for cache tokens (prompt caching)
                if isinstance(metadata, dict):
                    input_token_details = metadata.get("input_token_details", {})
                    cache_read_tokens += input_token_details.get("cache_read", 0)
                    cache_write_tokens += input_token_details.get("cache_creation", 0)

    total_tokens = input_tokens + output_tokens

    # Calculate cost
    cost = _calculate_cost(
        model_id,
        input_tokens,
        output_tokens,
        cache_read_tokens,
        cache_write_tokens,
    )

    # Get current run tree to add custom metadata
    run_tree = get_current_run_tree()
    if run_tree:
        run_tree.extra = {
            "model_id": model_id,
            "latency_seconds": latency,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_write_tokens": cache_write_tokens,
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
        "cache_read_tokens": cache_read_tokens,
        "cache_write_tokens": cache_write_tokens,
        "total_tokens": total_tokens,
        "estimated_cost_usd": cost,
    }


def _run_interactive_mode(
    agent,
    checkpointer,
    model_id: str = DEFAULT_MODEL_ID,
) -> None:
    """Run agent in interactive mode with streaming and LangSmith tracing.

    Args:
        agent: Configured agent
        checkpointer: Memory checkpointer for conversation history
        model_id: Model ID for cost calculation
    """
    logger.info("Starting interactive mode (type 'exit' to quit)")

    print("\n" + "=" * 80)
    print("Code Execution with MCP - Interactive Agent")
    print("=" * 80)
    print("\nType your queries below. The agent will discover and use MCP tools as needed.")
    print("Type 'exit' to quit.\n")

    # Enable LangSmith tracing if API key is set
    if os.getenv("LANGSMITH_API_KEY"):
        os.environ["LANGSMITH_TRACING"] = "true"
        langsmith_project = os.getenv("LANGSMITH_PROJECT", "code-exec-mcp")
        os.environ["LANGSMITH_PROJECT"] = langsmith_project
        logger.info(f"LangSmith tracing enabled (project: {langsmith_project})")
    else:
        logger.info("LangSmith tracing disabled (no API key)")

    # Thread ID for conversation history
    thread_id = "main_thread"
    config = {"configurable": {"thread_id": thread_id}}

    while True:
        try:
            # Get user input
            query = input("\n>>> ").strip()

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

            # Execute with tracing
            result = _execute_agent_query(agent, query, config, model_id)

            # Print response
            print(result["response"])
            print()

            # Print metrics
            if result["total_tokens"] > 0:
                print(f"\nMetrics:")
                print(f"  Latency: {result['latency_seconds']:.2f}s")
                print(f"  Tokens: {result['total_tokens']:,} "
                      f"(in: {result['input_tokens']:,}, out: {result['output_tokens']:,})")
                if result["cache_read_tokens"] > 0 or result["cache_write_tokens"] > 0:
                    print(f"  Cache: read={result['cache_read_tokens']:,}, "
                          f"write={result['cache_write_tokens']:,}")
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
        description="Code Execution with MCP - LangChain Agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    # Interactive mode
    python main.py

    # Single query mode
    python main.py --query "Create a GitHub issue titled 'Test Issue'"

    # With custom model
    python main.py --model anthropic.claude-haiku-4-5-20251001-v1:0

    # Enable debug logging
    python main.py --debug

Environment Variables:
    GITHUB_TOKEN       - GitHub personal access token
    SLACK_BOT_TOKEN    - Slack bot token
    AWS_REGION         - AWS region (default: us-east-1)
    AWS_PROFILE        - AWS profile to use
""",
    )

    parser.add_argument(
        "--query",
        type=str,
        help="Single query to execute (if not provided, starts interactive mode)",
    )

    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL_ID,
        help=f"Amazon Bedrock model ID (default: {DEFAULT_MODEL_ID})",
    )

    parser.add_argument(
        "--region",
        type=str,
        default=os.getenv("AWS_REGION", DEFAULT_REGION),
        help=f"AWS region (default: {DEFAULT_REGION})",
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

    if not Path(MCP_REGISTRY_PATH).exists():
        logger.error(f"MCP registry not found at {MCP_REGISTRY_PATH}")
        print(f"\nError: MCP registry not found at {MCP_REGISTRY_PATH}")
        print("Please ensure the mcp_registry/ directory exists in the current directory.")
        sys.exit(1)

    # Check for required environment variables
    missing_vars = []
    if not os.getenv("GITHUB_TOKEN"):
        missing_vars.append("GITHUB_TOKEN")
    if not os.getenv("SLACK_BOT_TOKEN"):
        missing_vars.append("SLACK_BOT_TOKEN")

    if missing_vars:
        logger.warning(f"Missing environment variables: {', '.join(missing_vars)}")
        print(f"\nWarning: Missing environment variables: {', '.join(missing_vars)}")
        print("Some tools may not work without proper authentication.")
        print("")

    # Create agent executor
    try:
        agent, checkpointer = _create_agent_executor(
            model_id=args.model,
            region=args.region,
            verbose=args.debug,
        )
    except Exception as e:
        logger.error(f"Failed to create agent: {e}", exc_info=True)
        print(f"\nError creating agent: {e}")
        sys.exit(1)

    # Run agent in interactive mode
    _run_interactive_mode(agent, checkpointer, model_id=args.model)


if __name__ == "__main__":
    main()
