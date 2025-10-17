from __future__ import annotations

import sys
import time
import shutil
from dataclasses import dataclass
from typing import Optional
import re
import threading


class Color:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    BLUE = "\033[34m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    MAGENTA = "\033[35m"
    WHITE = "\033[37m"
    GREY = "\033[90m"


def _supports_color() -> bool:
    return sys.stdout.isatty()


def c(text: str, color: str) -> str:
    return f"{color}{text}{Color.RESET}" if _supports_color() else text


ASCII_BANNER = r"""
██████╗ ██╗   ██╗ ██████╗  ██████╗ ██╗███╗   ██╗ ██████╗       ███████╗ █████╗  ██████╗███████╗
██╔══██╗██║   ██║██╔════╝ ██╔════╝ ██║████╗  ██║██╔════╝       ██╔════╝██╔══██╗██╔════╝██╔════╝
██████╔╝██║   ██║██║  ███╗██║  ███╗██║██╔██╗ ██║██║  ███╗      █████╗  ███████║██║     █████╗  
██╔══██╗██║   ██║██║   ██║██║   ██║██║██║╚██╗██║██║   ██║      ██╔══╝  ██╔══██║██║     ██╔══╝  
██████╔╝╚██████╔╝╚██████╔╝╚██████╔╝██║██║ ╚████║╚██████╔╝      ██║     ██║  ██║╚██████╗███████╗
╚═════╝  ╚═════╝  ╚═════╝  ╚═════╝ ╚═╝╚═╝  ╚═══╝ ╚═════╝       ╚═╝     ╚═╝  ╚═╝ ╚═════╝╚══════╝
"""


def print_banner() -> None:
    print(c(ASCII_BANNER, Color.MAGENTA))
    print()


def _format_seconds(elapsed: float) -> str:
    return f"{elapsed:.1f}s"


def _clear_current_line():
    try:
        width = shutil.get_terminal_size(fallback=(120, 24)).columns
    except Exception:
        width = 120
    sys.stdout.write("\r" + (" " * max(1, width - 1)) + "\r")
    sys.stdout.flush()


def print_replace_line(text: str):
    """Helper: replace the last printed line with the provided text.
    """
    _clear_current_line()
    if not text.endswith("\n"):
        text = text + "\n"
    sys.stdout.write(text)
    sys.stdout.flush()


class SubStep:

    def __init__(self, message: str, success_label: Optional[str] = None):
        self.message = message
        self.success_label = success_label
        self._start_time = time.time()
        # Spinner/animation internals
        self._stop_event = threading.Event()
        self._spinner_thread: Optional[threading.Thread] = None
        
        self._out = sys.stdout
        self._use_animation = getattr(self._out, "isatty", lambda: False)()
        self._frames = [
            "⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏",
        ]
        
        def _stream_color(t: str, col: str) -> str:
            try:
                if hasattr(self._out, "isatty") and self._out.isatty():
                    return f"{col}{t}{Color.RESET}"
            except Exception:
                pass
            return t
        self._c = _stream_color

        if self._use_animation:
            self._render_frame(0)
            
            self._spinner_thread = threading.Thread(target=self._animate, daemon=True)
            self._spinner_thread.start()
        else:
            # Fallback for non-interactive outputs
            self._out.write(
                f"\r  {self._c('•', Color.GREY)} {self._c(self.message, Color.GREY)} {self._c('(pending)', Color.GREY)}"
            )
            self._out.flush()

    def _animate(self):
        idx = 0
        
        while not self._stop_event.is_set():
            try:
                self._render_frame(idx)
            except Exception:
                break
            idx += 1
            time.sleep(0.08)

    def _render_frame(self, idx: int):
        frame = self._frames[idx % len(self._frames)]
        text = f"  {self._c('•', Color.GREY)} {self._c(self.message, Color.GREY)} {self._c(frame, Color.GREY)}"
        self._clear_line()
        
        self._out.write(text)
        self._out.flush()

    def _clear_line(self):
        try:
            width = shutil.get_terminal_size(fallback=(120, 24)).columns
        except Exception:
            width = 120
        self._out.write("\r" + (" " * max(1, width - 1)) + "\r")
        self._out.flush()

    def success(self, label: Optional[str] = None):
        
        if self._spinner_thread is not None:
            self._stop_event.set()
            
            try:
                self._spinner_thread.join(timeout=0.2)
            except RuntimeError:
                pass
        elapsed = time.time() - self._start_time
        text = label or self.success_label or self.message
        print_replace_line(
            f"  {c('✔', Color.GREEN)} {c(text, Color.GREEN)}  {c('(' + _format_seconds(elapsed) + ')', Color.GREEN)}"
        )

    def error(self, label: Optional[str] = None, details: Optional[str] = None):
        
        if self._spinner_thread is not None:
            self._stop_event.set()
            try:
                self._spinner_thread.join(timeout=0.2)
            except RuntimeError:
                pass
        elapsed = time.time() - self._start_time
        text = label or self.message
        print_replace_line(
            f"  {c('✖', Color.YELLOW)} {c(text, Color.YELLOW)}  {c('(' + _format_seconds(elapsed) + ')', Color.YELLOW)}"
        )
        if details:
            print(c(f"    {details}", Color.YELLOW))


def format_summary(text) -> str:
    
    if isinstance(text, (list, tuple)):
        raw = "\n".join(str(x) for x in text)
    else:
        raw = str(text or "")

    normalized_lines = []
    in_code = False
    fence_pattern = re.compile(r"^\s*(```|~~~)")
    for ln in raw.splitlines():
        if fence_pattern.match(ln):
            in_code = not in_code
            continue
        if in_code:
            continue
        normalized_lines.append(ln)

    items = []
    bullet_re = re.compile(r"^\s*(?:[-*+•]\s+|\d+[\.)]\s+|\[[xX ]\]\s+)")
    heading_re = re.compile(r"^\s*#{1,6}\s+|")
    for ln in normalized_lines:
        s = ln.strip()
        if not s:
            continue
        if s.lower().startswith("summary:"):
            continue
        if s.startswith("#"):
            continue
        s = bullet_re.sub("", s)
        if not s or set(s) <= {"-", "_", "*", "."}:
            continue
        items.append(s)

    if not items:
        return "  • (no summary)"
    return "\n".join(f"  • {ln}" for ln in items)
