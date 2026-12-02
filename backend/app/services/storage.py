"""文件存储抽象：本地存储（兼容）与对象存储 S3 适配器。

安全约束：
- 物理存储路径从不由用户输入直接决定，统一使用随机 stored name + 受控子目录；
- 读取/删除均校验根目录边界，拒绝路径穿越；
- 对象存储通过 bucket + key 访问，key 同样由服务端生成。
"""
from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Iterable, Protocol

from app.core.config import settings

SAFE_NAME = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff]")
SAFE_SUBDIR = re.compile(r"[^A-Za-z0-9_\-/]")

# 对象不存在与存储后端不可用必须区分：前者是业务 404，后者是 503，
# 绝不能被巡检误判为“附件缺失”。
NOT_FOUND_CODES = {"404", "NoSuchKey", "NotFound", "NoSuchVersion"}
UNAVAILABLE_CODES = {
    "403", "AccessDenied", "InvalidAccessKeyId", "SignatureDoesNotMatch",
    "ExpiredToken", "InvalidToken", "RequestTimeout", "SlowDown",
    "InternalError", "ServiceUnavailable", "Throttling", "RequestTimeTooSkewed",
}


class StorageNotFound(FileNotFoundError):
    """对象不存在（HTTP 404 语义）。"""


class StorageUnavailable(RuntimeError):
    """存储后端不可用、凭据错误、超时或权限不足（HTTP 503 语义）。"""


def _raise_s3_error(exc: Exception, relative: str) -> None:
    response = getattr(exc, "response", None) or {}
    code = str((response.get("Error") or {}).get("Code") or "")
    if code in NOT_FOUND_CODES:
        raise StorageNotFound(relative) from exc
    # 其余 ClientError（403/签名/限流/5xx）以及网络/超时异常一律视为后端不可用。
    raise StorageUnavailable(f"{code or type(exc).__name__}: {relative}") from exc


def safe_filename(filename: str) -> str:
    return SAFE_NAME.sub("_", Path(filename).name)[:120]


def safe_relative(subdir: str, filename: str) -> str:
    sub = SAFE_SUBDIR.sub("", subdir or "misc").strip("/")
    return f"{sub}/{uuid.uuid4().hex}_{safe_filename(filename)}"


class StorageBackend(Protocol):
    name: str

    def save(self, content: bytes, filename: str, subdir: str = "misc") -> tuple[str, str]: ...
    def read(self, relative: str) -> bytes: ...
    def delete(self, relative: str) -> None: ...
    def exists(self, relative: str) -> bool: ...
    def size(self, relative: str) -> int: ...
    def iter_files(self) -> Iterable[str]: ...
    def path_for(self, relative: str) -> Path: ...


class LocalStorage:
    name = "local"

    def __init__(self, root: str | None = None):
        self.root = Path(root or settings.UPLOAD_DIR).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _target(self, relative: str) -> Path:
        target = (self.root / relative).resolve()
        if not str(target).startswith(str(self.root) + "/") and target != self.root:
            raise StorageUnavailable(f"unsafe relative path: {relative[:120]}")
        return target

    def save(self, content: bytes, filename: str, subdir: str = "misc") -> tuple[str, str]:
        import os
        rel = safe_relative(subdir, filename)
        target = self._target(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        with open(tmp, "wb") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(target)
        return rel, hashlib.sha256(content).hexdigest()

    def path_for(self, relative: str) -> Path:
        target = self._target(relative)
        if not target.is_file():
            raise StorageNotFound(relative)
        return target

    def read(self, relative: str) -> bytes:
        return self.path_for(relative).read_bytes()

    def delete(self, relative: str) -> None:
        target = self._target(relative)
        target.unlink(missing_ok=True)

    def exists(self, relative: str) -> bool:
        return self._target(relative).is_file()

    def size(self, relative: str) -> int:
        return self.path_for(relative).stat().st_size

    def iter_files(self) -> Iterable[str]:
        if not self.root.exists():
            return
        for path in self.root.rglob("*"):
            if path.is_file() and not path.name.endswith(".part"):
                yield str(path.relative_to(self.root))


class S3Storage:
    """S3/兼容对象存储适配器；依赖安装 boto3 后启用。"""

    name = "s3"

    def __init__(self):
        try:
            import boto3  # type: ignore
        except ImportError as exc:  # pragma: no cover - 未配置对象存储时不会进入
            raise RuntimeError("STORAGE_BACKEND=s3 需要安装 boto3") from exc
        self.bucket = settings.S3_BUCKET
        if not self.bucket:
            raise RuntimeError("STORAGE_BACKEND=s3 必须配置 S3_BUCKET")
        from botocore.config import Config  # type: ignore

        self.client = boto3.client(
            "s3",
            endpoint_url=settings.S3_ENDPOINT or None,
            aws_access_key_id=settings.S3_ACCESS_KEY or None,
            aws_secret_access_key=settings.S3_SECRET_KEY or None,
            region_name=settings.S3_REGION or None,
            # 有界超时 + 标准重试：存储短暂抖动时快速失败并交由调用方降级，
            # 不能让上传请求无限等待，也不能把网络异常暴露成未处理的 500。
            config=Config(
                connect_timeout=5, read_timeout=30,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    def save(self, content: bytes, filename: str, subdir: str = "misc") -> tuple[str, str]:
        import mimetypes
        rel = safe_relative(subdir, filename)
        extra = {
            "ContentType": mimetypes.guess_type(filename)[0] or "application/octet-stream",
        }
        if settings.S3_SERVER_SIDE_ENCRYPTION:
            extra["ServerSideEncryption"] = settings.S3_SERVER_SIDE_ENCRYPTION
        # boto3/botocore 自带标准重试与超时；显式元数据便于对象审计。
        try:
            self.client.put_object(
                Bucket=self.bucket, Key=rel, Body=content,
                Metadata={"sha256": hashlib.sha256(content).hexdigest()},
                **extra)
        except Exception as exc:
            # 网络中断、超时、503、权限错误统一映射为 StorageUnavailable(503 语义)，
            # 由 API 层返回可降级的 503，而不是泄漏为未处理异常。
            _raise_s3_error(exc, rel)
        return rel, hashlib.sha256(content).hexdigest()

    def read(self, relative: str) -> bytes:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=relative)["Body"].read()
        except Exception as exc:
            _raise_s3_error(exc, relative)

    def delete(self, relative: str) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=relative)
        except Exception as exc:
            _raise_s3_error(exc, relative)

    def exists(self, relative: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=relative)
            return True
        except Exception as exc:
            response = getattr(exc, "response", None) or {}
            code = str((response.get("Error") or {}).get("Code") or "")
            if code in NOT_FOUND_CODES:
                return False
            raise StorageUnavailable(f"{code or type(exc).__name__}: {relative}") from exc

    def size(self, relative: str) -> int:
        try:
            return int(self.client.head_object(
                Bucket=self.bucket, Key=relative)["ContentLength"])
        except Exception as exc:
            _raise_s3_error(exc, relative)

    def iter_files(self) -> Iterable[str]:
        token = None
        while True:
            kwargs = {"Bucket": self.bucket}
            if token:
                kwargs["ContinuationToken"] = token
            try:
                resp = self.client.list_objects_v2(**kwargs)
            except Exception as exc:
                # 巡检必须把存储不可用与“无孤儿”区分开；网络/503 不得中断成 500。
                _raise_s3_error(exc, "list_objects_v2")
            for item in resp.get("Contents", []) or []:
                yield item["Key"]
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")

    def path_for(self, relative: str) -> Path:
        """对象存储下载/导出需要本地文件：按需物化到受控临时目录。"""
        suffix = Path(relative).suffix
        fd, path = tempfile.mkstemp(prefix="zhuxu-object-", suffix=suffix)
        try:
            with open(fd, "wb") as fh:
                fh.write(self.read(relative))
        except Exception:
            Path(path).unlink(missing_ok=True)
            raise
        return Path(path)


class StorageManager:
    """统一存储门面；保持 v1.2 `storage.save/read/delete/path_for` 兼容。

    后端延迟初始化：S3 配置缺失/凭据错误不应在 import 阶段导致整个应用无法
    启动；首次使用或健康检查时再暴露可用性问题。
    """

    def __init__(self):
        backend = (settings.STORAGE_BACKEND or "local").lower()
        self._backend_name = "s3" if backend == "s3" else "local"
        self._backend: StorageBackend | None = None
        if self._backend_name == "local":
            self.root = Path(settings.UPLOAD_DIR).resolve()
            self.root.mkdir(parents=True, exist_ok=True)

    @property
    def backend(self) -> StorageBackend:
        if self._backend is None:
            self._backend = S3Storage() if self._backend_name == "s3" else LocalStorage()
            if self.name == "local":
                self.root = getattr(self._backend, "root", None)
        return self._backend

    @property
    def name(self) -> str:
        return self._backend_name

    def save(self, content: bytes, filename: str, subdir: str = "misc") -> tuple[str, str]:
        return self.backend.save(content, filename, subdir)

    def read(self, relative: str) -> bytes:
        return self.backend.read(relative)

    def delete(self, relative: str) -> None:
        self.backend.delete(relative)

    def exists(self, relative: str) -> bool:
        return self.backend.exists(relative)

    def size(self, relative: str) -> int:
        return self.backend.size(relative)

    def iter_files(self) -> Iterable[str]:
        return self.backend.iter_files()

    def path_for(self, relative: str) -> Path:
        return self.backend.path_for(relative)

    def discard_materialized(self, path: Path) -> None:
        """清理对象存储物化产生的临时文件；本地存储不删除正式文件。"""
        if self.name == "s3" and path.exists() and path.name.startswith("zhuxu-object-"):
            path.unlink(missing_ok=True)

    def healthcheck(self) -> bool:
        try:
            backend = self.backend
            if self.name == "s3":
                backend.client.head_bucket(Bucket=backend.bucket)  # type: ignore[attr-defined]
                return True
            root = getattr(backend, "root", None)
            if root is None:
                return False
            root.mkdir(parents=True, exist_ok=True)
            probe = root / ".health-probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return True
        except Exception:
            return False


storage = StorageManager()
