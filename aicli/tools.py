from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from smolagents import Tool


CODE_FILE_EXTS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".kt", ".go", ".rs", ".c", ".h", ".cpp", ".cc", ".hpp",
    ".cs", ".rb", ".php", ".swift", ".scala", ".m", ".mm", ".sh", ".yaml", ".yml", ".toml", ".json",
}


@dataclass
class StagedWrite:
    path: str
    content: str
    note: Optional[str] = None


@dataclass
class WriteQueue:
    repo_root: Path
    writes: List[StagedWrite] = field(default_factory=list)

    def clear(self):
        self.writes.clear()

    def add(self, rel_path: str, content: str, note: Optional[str] = None):
        normalized = Path(rel_path).as_posix().lstrip("/")
        target = (self.repo_root / normalized).resolve()
        if not str(target).startswith(str(self.repo_root.resolve())):
            raise ValueError("Invalid path outside repository root")
        self.writes.append(StagedWrite(path=normalized, content=content, note=note))

    def summary(self) -> str:
        if not self.writes:
            return "No staged writes."
        lines = ["Staged writes (not yet applied):"]
        for w in self.writes:
            lines.append(f"- {w.path} ({len(w.content)} bytes){' - ' + w.note if w.note else ''}")
        return "\n".join(lines)

    def diffs(self, max_lines: int = 2000) -> str:
        out: List[str] = []
        for w in self.writes:
            target = self.repo_root / w.path
            before = ""
            if target.exists():
                try:
                    before = target.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    before = target.read_bytes().decode("utf-8", errors="replace")
            after = w.content
            diff = difflib.unified_diff(
                before.splitlines(keepends=False),
                after.splitlines(keepends=False),
                fromfile=f"a/{w.path}",
                tofile=f"b/{w.path}",
                lineterm="",
            )
            out.append("\n".join(diff) or f"(new file) b/{w.path}\n{after}")
            if sum(len(line) for line in out) > max_lines * 80:
                out.append("\n... diff truncated ...")
                break
        return "\n\n".join(out)

    def apply(self) -> List[str]:
        applied: List[str] = []
        for w in self.writes:
            target = self.repo_root / w.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(w.content, encoding="utf-8")
            applied.append(w.path)
        self.clear()
        return applied

    def diff_stats(self, path: str) -> Optional[tuple[int, int]]:
        target_write = next((w for w in self.writes if w.path == path), None)
        if target_write is None:
            return None
        target = self.repo_root / target_write.path
        try:
            before = target.read_text(encoding="utf-8", errors="replace") if target.exists() else ""
        except Exception:
            before = ""
        after = target_write.content
        diff_lines = list(
            difflib.unified_diff(
                before.splitlines(), after.splitlines(), fromfile=f"a/{path}", tofile=f"b/{path}", lineterm=""
            )
        )
        added = 0
        deleted = 0
        for ln in diff_lines:
            if not ln:
                continue
            # skip headers and hunk markers
            if ln.startswith("+++") or ln.startswith("---") or ln.startswith("@@"):
                continue
            if ln.startswith("+"):
                added += 1
            elif ln.startswith("-"):
                deleted += 1
        return (deleted, added)


class ListFilesTool(Tool):
    name = "list_files"
    description = (
        "List code files in the repository. Useful to discover project structure. "
        "Only returns relative paths. Set `include_non_code` to true to include all files."
    )
    inputs = {
        "pattern": {
            "type": "string",
            "description": "Optional glob pattern relative to repo root, e.g., 'src/**/*.py'",
            "nullable": True,
        },
        "include_non_code": {
            "type": "boolean",
            "description": "If true, includes non-code files (like images, binaries).",
            "nullable": True,
        },
        "max_results": {
            "type": "integer",
            "description": "Max number of results to return (default 500).",
            "nullable": True,
        },
    }
    output_type = "string"

    def __init__(self, repo_root: Path):
        super().__init__()
        self.repo_root = Path(repo_root)

    def forward(self, pattern: Optional[str] = None, include_non_code: bool = False, max_results: int = 500) -> str:
        root = self.repo_root
        results: List[str] = []
        if pattern:
            for p in root.glob(pattern):
                if p.is_file():
                    rel = p.relative_to(root).as_posix()
                    if include_non_code or Path(rel).suffix.lower() in CODE_FILE_EXTS:
                        results.append(rel)
                        if len(results) >= max_results:
                            break
        else:
            for p in root.rglob("*"):
                if p.is_file():
                    rel = p.relative_to(root).as_posix()
                    if include_non_code or Path(rel).suffix.lower() in CODE_FILE_EXTS:
                        results.append(rel)
                        if len(results) >= max_results:
                            break
        return "\n".join(results)


class ReadFileTool(Tool):
    name = "read_file"
    description = (
        "Read a file from the repository and return its content. Input is a relative path. "
        "Large files are truncated to 20000 characters."
    )
    inputs = {
        "path": {"type": "string", "description": "Relative path to file from repo root"},
    }
    output_type = "string"

    def __init__(self, repo_root: Path):
        super().__init__()
        self.repo_root = Path(repo_root)

    def forward(self, path: str) -> str:
        rel = Path(path).as_posix().lstrip("/")
        target = (self.repo_root / rel).resolve()
        if not str(target).startswith(str(self.repo_root.resolve())):
            raise ValueError("Invalid path outside repository root")
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(f"File not found: {rel}")
        try:
            content = target.read_text(encoding="utf-8", errors="replace")
        except Exception:
            content = target.read_bytes().decode("utf-8", errors="replace")
        if len(content) > 20000:
            return content[:20000] + "\n\n... [truncated] ..."
        return content


class ProposeWriteFileTool(Tool):
    name = "propose_write_file"
    description = (
        "Stage a file write (create or overwrite) to the repository. "
        "Takes a relative path and full new content. The write is NOT applied immediately; "
        "it is staged for user confirmation. Returns a short diff preview."
    )
    inputs = {
        "path": {"type": "string", "description": "Relative path of the file to write"},
        "content": {"type": "string", "description": "Full file content to write"},
        "note": {"type": "string", "description": "Optional short rationale for the change", "nullable": True},
    }
    output_type = "string"

    def __init__(self, write_queue: WriteQueue):
        super().__init__()
        self.queue = write_queue

    def forward(self, path: str, content: str, note: Optional[str] = None) -> str:
        # Stage
        self.queue.add(path, content, note)
        # Build diff preview
        target = self.queue.repo_root / Path(path).as_posix().lstrip("/")
        before = ""
        if target.exists():
            try:
                before = target.read_text(encoding="utf-8", errors="replace")
            except Exception:
                before = target.read_bytes().decode("utf-8", errors="replace")
        after = content
        diff_lines = list(
            difflib.unified_diff(
                before.splitlines(), after.splitlines(), fromfile=f"a/{path}", tofile=f"b/{path}", lineterm=""
            )
        )
        preview = "\n".join(diff_lines[:200])
        if len(diff_lines) > 200:
            preview += "\n... (diff truncated) ..."
        return (
            f"Staged write for {path} ({len(content)} bytes).\n"
            f"Note: {note or '(none)'}\n"
            f"Preview:\n{preview or '(new file)'}"
        )
