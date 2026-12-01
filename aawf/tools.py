"""Host-owned capabilities. No arbitrary code/shell execution is exposed."""
import inspect
import os
import stat
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from .models import positive


class Permission(str, Enum):
    AUTO = "AUTO"
    REVIEW_AFTER = "REVIEW_AFTER"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    PROHIBITED = "PROHIBITED"


class PolicyDenied(RuntimeError):
    pass


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    handler: Callable
    permission: Permission = Permission.AUTO
    risk: str = "low"
    cost: float = 0.0  # Upper bound, charged per invocation (including failures).
    parameters: dict[str, Any] | None = None

    def __post_init__(self):
        positive(self.cost, "tool cost", zero=True)
        if not isinstance(self.permission, Permission):
            raise ValueError("Tool permission must be a Permission enum")
        if self.risk not in {"low", "medium", "high", "critical"}:
            raise ValueError("Unknown tool risk")
        if self.risk in {"high", "critical"} and self.permission not in {Permission.APPROVAL_REQUIRED, Permission.PROHIBITED}:
            raise ValueError("High-impact tools require host approval")


class Registry:
    def __init__(self, tools=()):
        self._tools = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: Tool):
        if tool.name in self._tools:
            raise ValueError(f"Duplicate tool: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name):
        if name not in self._tools:
            raise PolicyDenied(f"Tool is not registered: {name}")
        return self._tools[name]

    def names(self):
        return tuple(self._tools)

    def describe(self, names):
        return [{"name": t.name, "description": t.description, "permission": t.permission.value,
                 "risk": t.risk, "parameters": t.parameters or {}} for t in (self.get(n) for n in names)]

    async def invoke(self, name, arguments):
        value = self.get(name).handler(**arguments)
        return await value if inspect.isawaitable(value) else value


class FileWorkspace:
    """Path-confined text IO, NOT an OS sandbox.

    The host must exclusively own this directory. Reject links/reparse points,
    Windows alternate streams and traversal. Host-installed tools are trusted.
    """
    def __init__(self, root: str | Path, max_bytes: int = 1_000_000):
        root = Path(root).absolute()
        # Check ancestors before resolve() can hide junctions or symlinks.
        for item in (root, *root.parents):
            self._reject_link(item)
        root.mkdir(parents=True, exist_ok=True)
        self.root = root.resolve()
        self.max_bytes = max_bytes

    @staticmethod
    def _reject_link(path):
        if path.is_symlink():
            raise PolicyDenied("Symbolic links are not allowed")
        if path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
            raise PolicyDenied("Reparse points are not allowed")

    def path(self, relative):
        if not isinstance(relative, str) or not relative or "\x00" in relative or ":" in relative or "\\" in relative:
            raise PolicyDenied("Use a relative path with forward slashes")
        path = Path(relative)
        if path.is_absolute() or any(p in {"..", "."} or p.endswith((" ", ".")) for p in relative.split("/")):
            raise PolicyDenied("Path traversal or ambiguous path")
        devices = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
        current = self.root
        self._reject_link(current)
        for part in path.parts:
            if part.split(".")[0].upper() in devices:
                raise PolicyDenied("Device paths are not allowed")
            current = current / part
            self._reject_link(current)
        if not current.resolve().is_relative_to(self.root):
            raise PolicyDenied("Path escapes workspace")
        if current.exists() and current.is_file() and current.stat().st_nlink > 1:
            raise PolicyDenied("Hard-linked files are not allowed")
        return current

    def read(self, path):
        target = self.path(path)
        try:
            with target.open("rb") as stream:
                data = stream.read(self.max_bytes + 1)
        except FileNotFoundError:
            raise ValueError("File does not exist in this workspace. Use list_files to inspect it or write_file to create the missing file.") from None
        if len(data) > self.max_bytes:
            raise ValueError("File exceeds size limit")
        return data.decode("utf-8")

    def write(self, path, content):
        if not isinstance(content, str) or len(content.encode("utf-8")) > self.max_bytes:
            raise ValueError("Text exceeds size limit")
        target = self.path(path)
        import hashlib
        data = content.encode('utf-8')
        changed = not target.is_file() or target.stat().st_size != len(data) or target.read_bytes() != data
        target.parent.mkdir(parents=True, exist_ok=True)
        # Re-check immediately before opening. This does not defeat hostile races.
        # Preserve the model's source bytes on Windows as well as Linux. Implicit
        # newline translation can double CRLFs and corrupt exact edit matches.
        if changed:
            self.path(path).write_text(content, encoding="utf-8", newline="")
        return {"path": path, "bytes": len(data), 'changed': changed,
                'sha256': hashlib.sha256(data).hexdigest()}

    def list_files(self):
        result = []
        for directory, dirs, files in os.walk(self.root, followlinks=False):
            for name in list(dirs):
                try:
                    self._reject_link(Path(directory) / name)
                except PolicyDenied:
                    dirs.remove(name)
            for name in files:
                relative = (Path(directory) / name).relative_to(self.root).as_posix()
                try:
                    self.path(relative)
                except PolicyDenied:
                    continue
                result.append(relative)
                if len(result) >= 1000:
                    return {"files": sorted(result), "truncated": True}
        return {"files": sorted(result), "truncated": False}

    @staticmethod
    def edited_content(content, old_text, new_text):
        if not isinstance(old_text, str) or not old_text or not isinstance(new_text, str):
            raise ValueError("Use nonempty old_text and a string new_text")
        content = content.replace('\r\n', '\n')
        old_text = old_text.replace('\r\n', '\n')
        new_text = new_text.replace('\r\n', '\n')
        if content.count(old_text) != 1:
            raise ValueError("old_text must match exactly once; read the file and include more surrounding text")
        return content.replace(old_text, new_text, 1)

    def edit(self, path, old_text, new_text):
        return self.write(path, self.edited_content(self.read(path), old_text, new_text))

    def tools(self):
        return [Tool("read_file", "Read UTF-8 text within the dedicated files directory", self.read,
                     parameters={"path": "relative path"}),
                Tool("write_file", "Write UTF-8 text within the dedicated files directory", self.write,
                     permission=Permission.REVIEW_AFTER, risk="medium", parameters={"path": "relative path", "content": "text"}),
                Tool("edit_file", "Replace one exact text fragment in an existing file. Rejects missing/ambiguous matches. CRLF/LF line endings are equivalent. Use for small fixes instead of rewriting a large file.", self.edit,
                     permission=Permission.REVIEW_AFTER, risk="medium", parameters={"path": "relative path", "old_text": "unique existing text", "new_text": "replacement text"}),
                Tool("list_files", "List files within the dedicated files directory", self.list_files)]
