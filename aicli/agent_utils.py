from __future__ import annotations

from typing import Dict, Optional

from smolagents import CodeAgent, InferenceClientModel

from .tools import ListFilesTool, ReadFileTool, ProposeWriteFileTool, WriteQueue
from pathlib import Path


def make_agent(
    repo_root: Path,
    write_queue: WriteQueue,
    model_id: str,
    provider: Optional[str],
    token: Optional[str],
    bill_to: Optional[str],
    stream_outputs: bool = False,
) -> CodeAgent:
    model_kwargs: Dict[str, str] = {}
    if bill_to:
        model_kwargs["bill_to"] = bill_to
    if provider:
        model_kwargs["provider"] = provider
    if token:
        model_kwargs["token"] = token

    model = InferenceClientModel(model_id=model_id, **model_kwargs)

    tools = [
        ListFilesTool(repo_root=repo_root),
        ReadFileTool(repo_root=repo_root),
        ProposeWriteFileTool(write_queue=write_queue),
    ]
    agent = CodeAgent(tools=tools, model=model, max_steps=60, stream_outputs=stream_outputs)
    return agent


def build_task_prompt() -> str:
    return (
        "You are a senior code reviewer and security engineer."
        "\n"
        "Task: Review the repository and propose improvements. Then WRITE the review as 'CODE_REVIEW.md' "
        "using the propose_write_file tool. The review must include:\n"
        "- A concise, actionable evaluation of code quality (architecture, readability, testing).\n"
        "- Warnings about potential security risks and unsafe patterns.\n"
        "- High-impact recommendations.\n\n"
        "Then, propose fixes by calling propose_write_file for each file you want to change.\n"
        "Guidelines:\n"
        "- Only use tools to read/write files. Do NOT output large file contents in messages.\n"
        "- For writing, ALWAYS use propose_write_file (this will stage the change).\n"
        "- Keep the final message short: list the main steps you performed.\n"
    )
