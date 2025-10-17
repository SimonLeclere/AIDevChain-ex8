#!/usr/bin/env python3

from __future__ import annotations

import argparse
import os
import sys
import subprocess
import shutil
import json
import time
import io
from pathlib import Path
from typing import List, Optional
import smolagents

from aicli.ui import print_banner, Color, c, SubStep, format_summary
from aicli.agent_utils import make_agent, build_task_prompt
from aicli.tools import WriteQueue

def run_command(cmd: List[str], cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
	return subprocess.run(cmd, cwd=str(cwd) if cwd else None, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def clone_repo(repo_url: str, dest_dir: Path) -> Path:
	dest_dir = dest_dir.resolve()
	if dest_dir.exists():
		shutil.rmtree(dest_dir)
	dest_dir.parent.mkdir(parents=True, exist_ok=True)
	cmd = ["git", "clone", repo_url, str(dest_dir)]
	result = run_command(cmd)
	if result.returncode != 0:
		raise RuntimeError(f"git clone failed: {result.stderr.strip()}")
	return dest_dir


def confirm(prompt: str) -> bool:
	ans = input(f"{prompt} [y/N]: ").strip().lower()
	return ans in {"y", "yes"}


class _SilentIO:
	def __enter__(self):
		self._old_out = sys.stdout
		self._old_err = sys.stderr
		sys.stdout = io.StringIO()
		sys.stderr = io.StringIO()
		return self
	def __exit__(self, exc_type, exc, tb):
		sys.stdout = self._old_out
		sys.stderr = self._old_err


def _format_summary(text: str) -> str:
	from aicli.ui import format_summary as _fs
	return _fs(text)


def main(argv: Optional[List[str]] = None) -> int:
	print_banner()
	parser = argparse.ArgumentParser(description="AI-powered CLI code reviewer and fixer")
	parser.add_argument("--repo", help="GitHub repo URL (e.g., https://github.com/user/repo)")

	args = parser.parse_args(argv)

    

	repo_url = args.repo or input(c("Enter GitHub repository URL: ", Color.CYAN)).strip()
	if not repo_url:
		print("A repository URL is required.", file=sys.stderr)
		return 2

	repo_name = repo_url.rstrip("/").split("/")[-1]
	if repo_name.endswith(".git"):
		repo_name = repo_name[:-4]
	base_workspace = Path.cwd() / "_review_workspace" / repo_name

	print("")
	print(c("Step 1/5", Color.BLUE) + c(": Cloning repository…", Color.WHITE))
	if base_workspace.exists():
		ss_clean = SubStep("Cleaning existing workspace")
		shutil.rmtree(base_workspace, ignore_errors=True)
		ss_clean.success("Workspace cleaned")
	ss_clone = SubStep("Cloning repository")
	try:
		repo_root = clone_repo(repo_url, base_workspace)
		ss_clone.success(f"Cloned to: {repo_root}")
	except Exception as e:
		ss_clone.error("Clone failed", str(e))
		return 1

	print(c("Step 2/5", Color.BLUE) + c(": Initializing agent and tools…", Color.WHITE))
	token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACEHUB_API_TOKEN")
	write_queue = WriteQueue(repo_root=repo_root)
	ss_tools = SubStep("Initializing tools and model")
	agent = make_agent(
		repo_root=repo_root,
		write_queue=write_queue,
		model_id="Qwen/Qwen3-32B",
		provider="cerebras",
		token=token,
		bill_to=os.environ.get("SMOLAGENTS_BILL_TO"),
		stream_outputs=True,
	)
	ss_tools.success("Tools ready")

	print(c("Step 3/5", Color.BLUE) + c(": Reviewing and proposing fixes…", Color.WHITE))
	start = time.time()
	ss_analyze = SubStep("Analyzing repository with AI agent", success_label="Analysis complete")
	try:
		with _SilentIO():
			result = agent.run(build_task_prompt())
	except Exception as e:
		ss_analyze.error("Analysis failed", str(e))
		return 1
	ss_analyze.success()
	elapsed = time.time() - start
	print("\n\n" + c("  Summary:", Color.DIM))
	print(_format_summary(result))
	print()

	print(c("Step 4/5", Color.BLUE) + c(": Proposed changes (staged)", Color.WHITE))
	if write_queue.writes:
		print(c("  • Files staged:", Color.DIM))
		for w in write_queue.writes:
			stats = write_queue.diff_stats(w.path)
			if stats:
				deleted, added = stats
				minus = c(f"-{deleted}", Color.RED)
				plus = c(f"+{added}", Color.GREEN)
				print(f"    - {w.path} ({minus} {plus})")
			else:
				print(f"    - {w.path} ({len(w.content)} bytes)")
	else:
		print(c("  • No file changes proposed by the AI.", Color.DIM))

	applied_changes: List[str] = []
	if write_queue.writes:
		will_apply = confirm(c("Apply these staged changes to disk?", Color.CYAN))
		if will_apply:
			ss_apply = SubStep("Applying staged changes")
			applied = write_queue.apply()
			ss_apply.success("Applied changes")
			print(c("  • Files written:", Color.DIM))
			for p in applied:
				print(f"    - {p}")
			applied_changes = applied
		else:
			print(c("  • No changes applied. Staged writes discarded.", Color.DIM))
			write_queue.clear()
	else:
		print(c("Step 5/5: Nothing to apply.", Color.BLUE))

	print(c("Done.", Color.GREEN))
	return 0


if __name__ == "__main__":
	raise SystemExit(main())

