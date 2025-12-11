"""
Synthetic Test Dataset for GitHub Questions

This module contains a synthetic dataset of GitHub-related questions based on
the user's repositories:
- foundation-model-benchmarking-tool (aws-samples)
- fmbench-orchestrator (awslabs)
- madhurprash's repositories

The dataset is designed to test the agent's ability to:
- Search repositories
- Query repository information
- Search code
- List and search issues
- Get file contents
- Understand repository structure
"""

from typing import List, Dict, Any


# Synthetic test dataset with 40 GitHub questions
SYNTHETIC_GITHUB_QUESTIONS: List[Dict[str, Any]] = [
    # Repository Search Questions (10 questions)
    {
        "id": 1,
        "category": "repository_search",
        "question": "Find all repositories owned by user madhurprash",
        "difficulty": "easy",
        "expected_tools": ["search_repositories", "search_users"],
    },
    {
        "id": 2,
        "category": "repository_search",
        "question": "Search for repositories related to 'foundation model benchmarking'",
        "difficulty": "easy",
        "expected_tools": ["search_repositories"],
    },
    {
        "id": 3,
        "category": "repository_search",
        "question": "What is the description of the repository aws-samples/foundation-model-benchmarking-tool?",
        "difficulty": "medium",
        "expected_tools": ["search_repositories"],
    },
    {
        "id": 4,
        "category": "repository_search",
        "question": "How many stars does the fmbench-orchestrator repository have?",
        "difficulty": "medium",
        "expected_tools": ["search_repositories"],
    },
    {
        "id": 5,
        "category": "repository_search",
        "question": "Find repositories in the aws-samples organization that contain 'bedrock' in the name or description",
        "difficulty": "medium",
        "expected_tools": ["search_repositories"],
    },
    {
        "id": 6,
        "category": "repository_search",
        "question": "What programming languages are used in the foundation-model-benchmarking-tool repository?",
        "difficulty": "medium",
        "expected_tools": ["search_repositories"],
    },
    {
        "id": 7,
        "category": "repository_search",
        "question": "Find the most recently updated repository owned by madhurprash",
        "difficulty": "medium",
        "expected_tools": ["search_repositories"],
    },
    {
        "id": 8,
        "category": "repository_search",
        "question": "Search for all public repositories in the awslabs organization that have 'orchestrator' in the name",
        "difficulty": "medium",
        "expected_tools": ["search_repositories"],
    },
    {
        "id": 9,
        "category": "repository_search",
        "question": "What is the license type for the foundation-model-benchmarking-tool repository?",
        "difficulty": "medium",
        "expected_tools": ["search_repositories"],
    },
    {
        "id": 10,
        "category": "repository_search",
        "question": "Find all repositories that madhurprash has contributed to in aws-samples or awslabs organizations",
        "difficulty": "hard",
        "expected_tools": ["search_repositories", "search_users"],
    },
    # File and Code Search Questions (10 questions)
    {
        "id": 11,
        "category": "code_search",
        "question": "Search for Python files in the foundation-model-benchmarking-tool repository",
        "difficulty": "easy",
        "expected_tools": ["search_code", "list_repository_files"],
    },
    {
        "id": 12,
        "category": "code_search",
        "question": "Find all files that contain 'Amazon Bedrock' in the foundation-model-benchmarking-tool repository",
        "difficulty": "medium",
        "expected_tools": ["search_code"],
    },
    {
        "id": 13,
        "category": "code_search",
        "question": "What is the content of the README.md file in the fmbench-orchestrator repository?",
        "difficulty": "easy",
        "expected_tools": ["get_file_contents"],
    },
    {
        "id": 14,
        "category": "code_search",
        "question": "List all files in the root directory of the foundation-model-benchmarking-tool repository",
        "difficulty": "easy",
        "expected_tools": ["list_repository_files"],
    },
    {
        "id": 15,
        "category": "code_search",
        "question": "Search for code that uses 'boto3' in the foundation-model-benchmarking-tool repository",
        "difficulty": "medium",
        "expected_tools": ["search_code"],
    },
    {
        "id": 16,
        "category": "code_search",
        "question": "Find all configuration files (JSON, YAML, TOML) in the fmbench-orchestrator repository",
        "difficulty": "medium",
        "expected_tools": ["search_code", "list_repository_files"],
    },
    {
        "id": 17,
        "category": "code_search",
        "question": "What is the structure of the src/ directory in the foundation-model-benchmarking-tool repository?",
        "difficulty": "medium",
        "expected_tools": ["list_repository_files"],
    },
    {
        "id": 18,
        "category": "code_search",
        "question": "Search for any Dockerfile in the fmbench-orchestrator repository",
        "difficulty": "easy",
        "expected_tools": ["search_code", "list_repository_files"],
    },
    {
        "id": 19,
        "category": "code_search",
        "question": "Find all Python files that import 'langchain' in any of madhurprash's repositories",
        "difficulty": "hard",
        "expected_tools": ["search_repositories", "search_code"],
    },
    {
        "id": 20,
        "category": "code_search",
        "question": "Get the contents of the pyproject.toml file from the foundation-model-benchmarking-tool repository",
        "difficulty": "easy",
        "expected_tools": ["get_file_contents"],
    },
    # Issue Search Questions (10 questions)
    {
        "id": 21,
        "category": "issue_search",
        "question": "List all open issues in the foundation-model-benchmarking-tool repository",
        "difficulty": "easy",
        "expected_tools": ["list_issues", "search_issues"],
    },
    {
        "id": 22,
        "category": "issue_search",
        "question": "Find all closed issues in the fmbench-orchestrator repository",
        "difficulty": "easy",
        "expected_tools": ["list_issues", "search_issues"],
    },
    {
        "id": 23,
        "category": "issue_search",
        "question": "Search for issues related to 'performance' in the foundation-model-benchmarking-tool repository",
        "difficulty": "medium",
        "expected_tools": ["search_issues"],
    },
    {
        "id": 24,
        "category": "issue_search",
        "question": "How many issues are currently open in the fmbench-orchestrator repository?",
        "difficulty": "easy",
        "expected_tools": ["list_issues", "search_issues"],
    },
    {
        "id": 25,
        "category": "issue_search",
        "question": "Find issues labeled as 'bug' in the foundation-model-benchmarking-tool repository",
        "difficulty": "medium",
        "expected_tools": ["search_issues"],
    },
    {
        "id": 26,
        "category": "issue_search",
        "question": "Search for issues created by madhurprash in the aws-samples organization",
        "difficulty": "medium",
        "expected_tools": ["search_issues"],
    },
    {
        "id": 27,
        "category": "issue_search",
        "question": "What are the most recently updated issues in the foundation-model-benchmarking-tool repository?",
        "difficulty": "medium",
        "expected_tools": ["list_issues", "search_issues"],
    },
    {
        "id": 28,
        "category": "issue_search",
        "question": "Find all issues that mention 'Amazon Bedrock' in the foundation-model-benchmarking-tool repository",
        "difficulty": "medium",
        "expected_tools": ["search_issues"],
    },
    {
        "id": 29,
        "category": "issue_search",
        "question": "Search for issues with 'enhancement' label in the fmbench-orchestrator repository",
        "difficulty": "medium",
        "expected_tools": ["search_issues"],
    },
    {
        "id": 30,
        "category": "issue_search",
        "question": "List all issues assigned to madhurprash across all repositories",
        "difficulty": "hard",
        "expected_tools": ["search_issues"],
    },
    # Complex Multi-Tool Questions (10 questions)
    {
        "id": 31,
        "category": "complex",
        "question": "Find the README file in the foundation-model-benchmarking-tool repository and tell me what the project is about",
        "difficulty": "medium",
        "expected_tools": ["get_file_contents"],
    },
    {
        "id": 32,
        "category": "complex",
        "question": "What are the dependencies listed in the requirements.txt or pyproject.toml file of the fmbench-orchestrator repository?",
        "difficulty": "medium",
        "expected_tools": ["get_file_contents", "list_repository_files"],
    },
    {
        "id": 33,
        "category": "complex",
        "question": "Compare the number of open issues between foundation-model-benchmarking-tool and fmbench-orchestrator repositories",
        "difficulty": "hard",
        "expected_tools": ["list_issues", "search_issues"],
    },
    {
        "id": 34,
        "category": "complex",
        "question": "Find all repositories owned by madhurprash that have Python code and list their main features",
        "difficulty": "hard",
        "expected_tools": ["search_repositories", "get_file_contents"],
    },
    {
        "id": 35,
        "category": "complex",
        "question": "What testing frameworks are used in the foundation-model-benchmarking-tool repository?",
        "difficulty": "medium",
        "expected_tools": ["search_code", "get_file_contents"],
    },
    {
        "id": 36,
        "category": "complex",
        "question": "Find all contributors to the fmbench-orchestrator repository and their contribution count",
        "difficulty": "hard",
        "expected_tools": ["search_repositories", "search_users"],
    },
    {
        "id": 37,
        "category": "complex",
        "question": "What CI/CD tools are configured in the foundation-model-benchmarking-tool repository?",
        "difficulty": "medium",
        "expected_tools": ["list_repository_files", "search_code"],
    },
    {
        "id": 38,
        "category": "complex",
        "question": "Find all documentation files (markdown, rst) in the fmbench-orchestrator repository and list their topics",
        "difficulty": "medium",
        "expected_tools": ["list_repository_files", "search_code"],
    },
    {
        "id": 39,
        "category": "complex",
        "question": "What AWS services are mentioned in the code of the foundation-model-benchmarking-tool repository?",
        "difficulty": "hard",
        "expected_tools": ["search_code", "get_file_contents"],
    },
    {
        "id": 40,
        "category": "complex",
        "question": "Analyze the repository structure of fmbench-orchestrator and identify the main components and their purposes",
        "difficulty": "hard",
        "expected_tools": ["list_repository_files", "get_file_contents", "search_code"],
    },
]


def get_questions_by_category(
    category: str,
) -> List[Dict[str, Any]]:
    """Get all questions for a specific category.

    Args:
        category: Category name (repository_search, code_search, issue_search, complex)

    Returns:
        List of questions matching the category
    """
    return [q for q in SYNTHETIC_GITHUB_QUESTIONS if q["category"] == category]


def get_questions_by_difficulty(
    difficulty: str,
) -> List[Dict[str, Any]]:
    """Get all questions for a specific difficulty level.

    Args:
        difficulty: Difficulty level (easy, medium, hard)

    Returns:
        List of questions matching the difficulty
    """
    return [q for q in SYNTHETIC_GITHUB_QUESTIONS if q["difficulty"] == difficulty]


def get_question_by_id(
    question_id: int,
) -> Dict[str, Any]:
    """Get a specific question by ID.

    Args:
        question_id: Question ID

    Returns:
        Question dictionary or None if not found
    """
    for q in SYNTHETIC_GITHUB_QUESTIONS:
        if q["id"] == question_id:
            return q
    return None


def get_all_questions() -> List[Dict[str, Any]]:
    """Get all questions in the dataset.

    Returns:
        List of all questions
    """
    return SYNTHETIC_GITHUB_QUESTIONS


def print_dataset_summary() -> None:
    """Print a summary of the dataset."""
    total = len(SYNTHETIC_GITHUB_QUESTIONS)
    categories = {}
    difficulties = {}

    for q in SYNTHETIC_GITHUB_QUESTIONS:
        cat = q["category"]
        diff = q["difficulty"]

        categories[cat] = categories.get(cat, 0) + 1
        difficulties[diff] = difficulties.get(diff, 0) + 1

    print(f"Synthetic GitHub Questions Dataset")
    print(f"=" * 60)
    print(f"Total Questions: {total}")
    print(f"\nBy Category:")
    for cat, count in sorted(categories.items()):
        print(f"  - {cat}: {count}")
    print(f"\nBy Difficulty:")
    for diff, count in sorted(difficulties.items()):
        print(f"  - {diff}: {count}")


if __name__ == "__main__":
    # Print dataset summary when run as script
    print_dataset_summary()
