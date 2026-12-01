import hashlib
import re
import uuid
from pathlib import Path

from app.core.config import settings
from app.core.errors import err

SAFE_NAME = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff]")


class LocalStorage:
    def __init__(self):
        self.root = Path(settings.UPLOAD_DIR).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_relative(self, subdir: str, filename: str) -> tuple[str, Path]:
        sub = re.sub(r"[^A-Za-z0-9_\-/]", "", subdir or "misc").strip("/")
        clean = SAFE_NAME.sub("_", Path(filename).name)[:120]
        stored = f"{uuid.uuid4().hex}_{clean}"
        rel = f"{sub}/{stored}"
        target = (self.root / rel).resolve()
        if not str(target).startswith(str(self.root)):
            err(400, "UNSAFE_PATH", "文件路径不安全")
        return rel, target

    def save(self, content: bytes, filename: str, subdir: str = "misc") -> tuple[str, str]:
        rel, target = self._safe_relative(subdir, filename)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return rel, hashlib.sha256(content).hexdigest()

    def path_for(self, relative: str) -> Path:
        target = (self.root / relative).resolve()
        if not str(target).startswith(str(self.root)) or not target.is_file():
            err(404, "FILE_NOT_FOUND", "文件不存在")
        return target

    def read(self, relative: str) -> bytes:
        return self.path_for(relative).read_bytes()

    def delete(self, relative: str) -> None:
        p = self.path_for(relative)
        p.unlink(missing_ok=True)


storage = LocalStorage()
