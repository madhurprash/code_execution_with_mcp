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
from utils import *
from constants import *
from pathlib import Path
from dotenv import load_dotenv
# this is to provide traceability as a part of the 
# agent invocations
from langsmith import traceable
from langchain.tools import tool
from typing import Any, Dict, Optional, List
from langchain.agents import create_agent
from botocore.exceptions import ClientError
from langchain_aws import ChatBedrockConverse
from langchain_core.messages import HumanMessage
from langchain_core.prompts import PromptTemplate
from langgraph.checkpoint.memory import MemorySaver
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
# Data plane client
_dp_client = None
# Control plane client
_cp_client = None
# This is the interpreter ID and the session ID that will be used 
# in the duration of different calls to the agent. The agent will be 
# able to use a long running code execution environment and then be able
# to run and execute the MCP code there.
_interpreter_id: Optional[str] = None
_session_id: Optional[str] = None

# Global flag to track if environment is initialized in the code interpreter session
_env_initialized = False
_files_uploaded = False
_deps_installed = False
_nodejs_installed = False

# Global list to track generated code in current session
_generated_code_history: List[Dict[str, str]] = []

def _get_or_create_code_client(
    region: str,
    timeout_seconds: int = 8 * 60 * 60,  # up to 8 hours
) -> None:
    """Initialize boto3 clients and ensure an ACTIVE Code Interpreter session exists.

    Simplified approach:
    1. Create boto3 clients if needed
    2. If CODE_INTERPRETER_ID is set, use it directly
    3. Otherwise, create a new Code Interpreter (handle conflicts by listing sessions)
    4. Start or reuse an active session

    Args:
        region: AWS region for the Code Interpreter
        timeout_seconds: Session timeout in seconds (default: 8 hours)
    """
    global _dp_client, _cp_client, _interpreter_id, _session_id
    global _env_initialized, _files_uploaded, _deps_installed, _nodejs_installed

    # Load config
    config = load_config()
    code_interpreter_name = config.get("code_interpreter").get("name", "mcp_code")
    code_interpreter_description = config.get("code_interpreter").get(
        "description", "Code Interpreter for MCP tool discovery and execution"
    )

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
            logger.info(f"Using Code Interpreter from environment: {CODE_INTERPRETER_ID}")
            _interpreter_id = CODE_INTERPRETER_ID
        else:
            # Try to create new Code Interpreter or find existing one
            logger.info("Creating Code Interpreter")
            if not CODE_INTERPRETER_ROLE_ARN:
                raise ValueError(
                    "CODE_INTERPRETER_ROLE_ARN must be set in environment "
                    "to create a new Code Interpreter"
                )

            try:
                interpreter_response = _cp_client.create_code_interpreter(
                    name=code_interpreter_name,
                    description=code_interpreter_description,
                    executionRoleArn=CODE_INTERPRETER_ROLE_ARN,
                    networkConfiguration={"networkMode": "PUBLIC"},
                )
                _interpreter_id = interpreter_response["codeInterpreterId"]
                logger.info(f"Created new Code Interpreter: {_interpreter_id}")
            except ClientError as e:
                if e.response['Error']['Code'] == 'ConflictException':
                    # Interpreter already exists, find it by listing interpreters
                    logger.info("Interpreter exists, finding it by name...")
                    try:
                        list_response = _cp_client.list_code_interpreters(maxResults=100)
                        existing_interpreters = list_response.get("codeInterpreters", [])

                        for interpreter in existing_interpreters:
                            if interpreter.get("name") == code_interpreter_name:
                                _interpreter_id = interpreter["codeInterpreterId"]
                                logger.info(f"Found Code Interpreter: {_interpreter_id}")
                                break

                        if _interpreter_id is None:
                            raise ValueError(
                                f"Interpreter '{code_interpreter_name}' exists but couldn't be found. "
                                f"Set CODE_INTERPRETER_ID environment variable."
                            )
                    except Exception as list_error:
                        logger.error(f"Failed to find existing interpreter: {list_error}", exc_info=True)
                        raise ValueError(
                            f"Interpreter '{code_interpreter_name}' exists but couldn't be found. "
                            f"Set CODE_INTERPRETER_ID environment variable to the interpreter ID."
                        ) from list_error
                else:
                    logger.error(f"Failed to create Code Interpreter: {e}", exc_info=True)
                    raise

    # Now that we have the interpreter ID, check for existing active sessions
    if _session_id is None:
        logger.info("Checking for existing active sessions...")
        try:
            # List sessions for this interpreter
            sessions_response = _dp_client.list_code_interpreter_sessions(
                codeInterpreterIdentifier=_interpreter_id,
                status="READY",  # Only get READY sessions
                maxResults=10
            )
            sessions = sessions_response.get("items", [])

            if sessions:
                # Reuse the first READY session
                _session_id = sessions[0].get("sessionId")
                logger.info(f"Reusing existing READY session: {_session_id}")
                # Don't reset flags - session is already initialized
                return
            else:
                logger.info("No existing READY sessions found, starting new session")
        except Exception as e:
            logger.warning(f"Failed to list sessions: {e}, will create new session")

        # Start a new session
        try:
            session_response = _dp_client.start_code_interpreter_session(
                codeInterpreterIdentifier=_interpreter_id,
                name="mcp-session",
                sessionTimeoutSeconds=timeout_seconds,
            )
            _session_id = session_response["sessionId"]
            logger.info(f"Started new session: {_session_id}")

            # Wait for session to become READY
            import time
            max_wait = 120  # 2 minutes max
            poll_interval = 2  # seconds
            waited = 0
            while waited < max_wait:
                try:
                    resp = _dp_client.get_code_interpreter_session(
                        codeInterpreterIdentifier=_interpreter_id,
                        sessionId=_session_id,
                    )
                    status = resp.get("status")
                    logger.info(f"Session status: {status} (waited {waited}s)")
                    if status == "READY":
                        logger.info("Session is READY")
                        break
                    elif status in ["FAILED", "STOPPED", "STOPPING"]:
                        raise RuntimeError(f"Session failed to start: {status}")
                except Exception as e:
                    logger.warning(f"Error checking session status: {e}")
                time.sleep(poll_interval)
                waited += poll_interval
            else:
                raise RuntimeError(f"Session did not become READY within {max_wait}s")

            # Reset per-session flags for new session
            _env_initialized = False
            _files_uploaded = False
            _deps_installed = False
            _nodejs_installed = False
            return
        except Exception as e:
            logger.error(f"Failed to start session: {e}", exc_info=True)
            raise

    # We already have a session ID; verify it's still active
    try:
        resp = _dp_client.get_code_interpreter_session(
            codeInterpreterIdentifier=_interpreter_id,
            sessionId=_session_id,
        )
        status = resp.get("status")
        logger.debug(f"Current session status: {status}")

        if status in ["READY"]:
            # Session is still active, continue using it
            return
    except ClientError as e:
        # Treat any client error as "session is gone"
        logger.warning(f"Failed to check session status: {e}")

    # Session is not active or doesn't exist, start a new one
    logger.info("Session is not active, starting new session")
    try:
        # Try to stop old session gracefully
        try:
            _dp_client.stop_code_interpreter_session(
                codeInterpreterIdentifier=_interpreter_id,
                sessionId=_session_id,
            )
        except Exception as e:
            logger.debug(f"Error stopping old session: {e}")

        # Start new session
        session_response = _dp_client.start_code_interpreter_session(
            codeInterpreterIdentifier=_interpreter_id,
            name="mcp-session",
            sessionTimeoutSeconds=timeout_seconds,
        )
        _session_id = session_response["sessionId"]
        logger.info(f"Started new session: {_session_id}")

        # Wait for session to become READY
        import time
        max_wait = 120  # 2 minutes max
        poll_interval = 2  # seconds
        waited = 0
        while waited < max_wait:
            try:
                resp = _dp_client.get_code_interpreter_session(
                    codeInterpreterIdentifier=_interpreter_id,
                    sessionId=_session_id,
                )
                status = resp.get("status")
                logger.info(f"Session status: {status} (waited {waited}s)")
                if status == "READY":
                    logger.info("Session is READY")
                    break
                elif status in ["FAILED", "STOPPED", "STOPPING"]:
                    raise RuntimeError(f"Session failed to start: {status}")
            except Exception as e:
                logger.warning(f"Error checking session status: {e}")
            time.sleep(poll_interval)
            waited += poll_interval
        else:
            raise RuntimeError(f"Session did not become READY within {max_wait}s")

        # New sandbox → reset per-session flags
        _env_initialized = False
        _files_uploaded = False
        _deps_installed = False
        _nodejs_installed = False
    except Exception as e:
        logger.error(f"Failed to start new session: {e}", exc_info=True)
        raise


def _save_generated_code(
    code: str,
    description: str = "",
) -> str:
    """Save generated code to a file for inspection.

    Saves the generated Python code to the generated_code directory with a timestamp.
    Also prints the code to the console for immediate visibility.
    Stores code in global history for retrieval.

    Args:
        code: The Python code to save
        description: Optional description of what the code does

    Returns:
        Filepath where the code was saved
    """
    from datetime import datetime
    global _generated_code_history

    try:
        # Create directory for generated code
        output_dir = Path("generated_code")
        output_dir.mkdir(exist_ok=True)

        # Create filename with timestamp
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]  # milliseconds
        filename = f"code_{timestamp}.py"
        filepath = output_dir / filename

        # Prepare code with description header
        code_with_header = ""
        if description:
            code_with_header += f'"""\n{description}\n"""\n\n'
        code_with_header += code

        # Save to file
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(code_with_header)

        logger.info(f"Generated code saved to: {filepath}")

        # Store in global history
        _generated_code_history.append({
            "timestamp": timestamp,
            "description": description,
            "code": code,
            "filepath": str(filepath)
        })

        # Print code to console with formatting
        print("\n" + "=" * 80)
        print("GENERATED CODE")
        if description:
            print(f"Description: {description}")
        print("=" * 80)
        print(code)
        print("=" * 80 + "\n")

        return str(filepath)

    except Exception as e:
        logger.warning(f"Failed to save generated code: {e}")
        return ""


def get_and_clear_generated_code_history() -> List[Dict[str, str]]:
    """Get and clear the generated code history.

    Returns:
        List of generated code entries with timestamp, description, code, and filepath
    """
    global _generated_code_history
    history = _generated_code_history.copy()
    _generated_code_history.clear()
    return history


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

    # Save generated code to file for debugging/inspection
    _save_generated_code(code, description)
    try:
        # Load config
        config = load_config()
        default_region = config.get("model_information").get("default_region", boto3.session.Session().region_name)
        region = os.getenv("AWS_REGION", default_region)
        # Initialize Code Interpreter session
        _get_or_create_code_client(region)

        # 1) Install Node.js once per sandbox session (required for MCP servers)
        if not _nodejs_installed:
            logger.info("Installing Node.js in sandbox for MCP servers")
            try:
                # Install Node.js using nvm (Node Version Manager)
                # This is more reliable than apt-get in containerized environments
                nodejs_commands = config.get("nodejs_setup", {}).get("install_commands", [])
                for cmd in nodejs_commands:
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
            files_to_upload = collect_mcp_registry_files()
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
                mcp_dependencies = config.get("mcp_registry", {}).get("dependencies", [])
                for dep in mcp_dependencies:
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
    model_id: str = None,
    region: str = None,
    verbose: bool = True,
):
    """Create and configure the LangChain agent executor using ReAct pattern.

    Args:
        model_id: Amazon Bedrock model ID (uses config default if None)
        region: AWS region (uses config default if None)
        verbose: Enable verbose logging

    Returns:
        Tuple of (agent, checkpointer)
    """
    # Load config and use defaults if not specified
    config = load_config()
    if model_id is None:
        model_id = config.get("model_information", {}).get("model_id", "us.anthropic.claude-sonnet-4-5-20250929-v1:0")
    if region is None:
        region = config.get("model_information", {}).get("default_region", "us-east-1")

    logger.info(f"Creating agent with model {model_id} in region {region}")

    # Initialize language model
    llm = ChatBedrockConverse(
        model_id=model_id,
        region_name=region,
    )

    # Create list of tools
    tools = [execute_python, list_directory, glob_search, grep_search, read_file_tool]

    # Build custom ReAct prompt template with system prompt
    system_prompt = build_system_prompt()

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
    track_per_step: bool = True,
) -> Dict[str, Any]:
    """Execute a single agent query with LangSmith tracing and per-step token tracking.

    This function wraps the agent invocation with @traceable to automatically
    log metrics to LangSmith including input/output tokens, cost, and latency.

    It also tracks token usage at each step to help identify where tokens are being consumed.

    Args:
        agent: Configured agent executor
        query: User query
        config: LangGraph config with thread_id
        model_id: Model ID for cost calculation
        track_per_step: Enable per-step token tracking (default: True)

    Returns:
        Dictionary with response and metrics including per-step breakdown
    """
    import time

    start_time = time.time()

    # Track tokens per step
    step_tokens = []
    cumulative_input = 0
    cumulative_output = 0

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

    # Extract token usage from response with per-step tracking
    input_tokens = 0
    output_tokens = 0

    # Try to extract token usage from result with step tracking
    if "messages" in result:
        step_num = 0
        for msg in result["messages"]:
            if hasattr(msg, "usage_metadata"):
                metadata = msg.usage_metadata
                step_input = metadata.get("input_tokens", 0)
                step_output = metadata.get("output_tokens", 0)

                input_tokens += step_input
                output_tokens += step_output

                # Track per-step usage
                if track_per_step and (step_input > 0 or step_output > 0):
                    step_num += 1
                    cumulative_input += step_input
                    cumulative_output += step_output
                    step_cost = calculate_cost(model_id, step_input, step_output)

                    step_info = {
                        "step": step_num,
                        "input_tokens": step_input,
                        "output_tokens": step_output,
                        "total_tokens": step_input + step_output,
                        "cumulative_input": cumulative_input,
                        "cumulative_output": cumulative_output,
                        "cumulative_total": cumulative_input + cumulative_output,
                        "step_cost": step_cost,
                        "message_type": msg.__class__.__name__,
                    }
                    step_tokens.append(step_info)

                    # Log per-step metrics
                    logger.info(
                        f"Step {step_num}: {step_input:,} in / {step_output:,} out "
                        f"= {step_input + step_output:,} total "
                        f"(cumulative: {cumulative_input + cumulative_output:,}) "
                        f"${step_cost:.6f}"
                    )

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
            "step_breakdown": step_tokens,
        }

    logger.info(
        f"Query completed: latency={latency:.2f}s, "
        f"tokens={total_tokens:,}, cost=${cost:.6f}"
    )

    # Log token efficiency warning if tokens are high
    if total_tokens > 10000:
        logger.warning(
            f"⚠️  HIGH TOKEN USAGE: {total_tokens:,} tokens used! "
            f"Consider filtering data in code execution before returning results."
        )

    return {
        "response": response_text,
        "latency_seconds": latency,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "estimated_cost_usd": cost,
        "step_breakdown": step_tokens,
    }


def _run_interactive_mode(
    agent,
    checkpointer,
    model_id: str = None,
) -> None:
    """Run agent in interactive mode with streaming and LangSmith tracing.

    Args:
        agent: Configured agent
        checkpointer: Memory checkpointer for conversation history
        model_id: Model ID for cost calculation (uses config default if None)
    """
    # Load config and use default if not specified
    if model_id is None:
        config = load_config()
        model_id = config.get("model_information", {}).get("model_id", "us.anthropic.claude-sonnet-4-5-20250929-v1:0")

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
                print(f"  Cost: ${result['estimated_cost_usd']:.6f}")

                # Show per-step breakdown if available
                if result.get("step_breakdown"):
                    print(f"\n  Per-Step Breakdown:")
                    for step in result["step_breakdown"]:
                        print(f"    Step {step['step']}: "
                              f"{step['input_tokens']:,} in / {step['output_tokens']:,} out "
                              f"= {step['total_tokens']:,} total "
                              f"(cumulative: {step['cumulative_total']:,})")

                # Token efficiency warning
                if result["total_tokens"] > 10000:
                    print(f"\n  ⚠️  WARNING: High token usage ({result['total_tokens']:,} tokens)")
                    print(f"      Consider filtering data in code execution before returning results.")
                    print(f"      Target: <1,000 tokens per response for 99% cost reduction")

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

    # Load config for defaults
    config = load_config()
    default_model_id = config.get("model_information", {}).get("model_id", "us.anthropic.claude-sonnet-4-5-20250929-v1:0")
    default_region = config.get("model_information", {}).get("default_region", "us-east-1")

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

    # Get MCP registry path from config
    mcp_registry_path = config.get("mcp_registry", {}).get("registry_path", "mcp_registry")
    if not Path(mcp_registry_path).exists():
        logger.error(f"MCP registry not found at {mcp_registry_path}")
        print(f"\nError: MCP registry not found at {mcp_registry_path}")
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

    # Run agent in single query or interactive mode
    if args.query:
        # Single query mode
        logger.info(f"Running single query: {args.query}")
        thread_id = "single_query_thread"
        config = {"configurable": {"thread_id": thread_id}}

        print("\n" + "-" * 80)
        print("Response:")
        print("-" * 80)

        result = _execute_agent_query(agent, args.query, config, args.model)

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
    else:
        # Interactive mode
        _run_interactive_mode(agent, checkpointer, model_id=args.model)


if __name__ == "__main__":
    main()
