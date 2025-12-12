import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Config file name - used by utils.load_config()
CONFIG_FILE_NAME: str = "config.yaml"

# Environment-based constants (from .env or environment variables)
# These remain in constants.py because they come from the environment, not config files
CODE_INTERPRETER_ID: str = os.getenv(
    "CODE_INTERPRETER_ID", ""
)  # Will be created if not provided
CODE_INTERPRETER_ROLE_ARN: str = os.getenv("CODE_INTERPRETER_ROLE_ARN", "")