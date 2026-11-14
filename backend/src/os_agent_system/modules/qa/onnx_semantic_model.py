"""Pinned offline CPU inference and immutable document-only vector reuse."""
from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import re
import stat
import sys
from pathlib import Path
from typing import Protocol

ONNX_MODEL_SHA256 = "7659fee08ad3a7aad9a9a5ae9c5faa814217bfafaad7ea22e6e76e863d73b27d"
TOKENIZER_SHA256 = "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"
EMBEDDING_DIMENSION = 512


def _checked_bytes(path: Path, digest: str, maximum: int) -> bytes:
    if not path.is_absolute() or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
        raise ValueError("retrieval_artifact_configuration_invalid")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
            raise ValueError("retrieval_artifact_size_invalid")
        raw = stream.read(maximum + 1)
    if len(raw) != info.st_size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("retrieval_artifact_checksum_mismatch")
    return raw


def _vector(values: object) -> tuple[float, ...]:
    if (
        not isinstance(values, list)
        or len(values) != EMBEDDING_DIMENSION
        or any(type(value) not in (int, float) or not math.isfinite(value) for value in values)
    ):
        raise ValueError("retrieval_invalid_document_vector")
    vector = tuple(float(value) for value in values)
    norm = sum(value * value for value in vector)
    if not 0.98 <= norm <= 1.02:
        raise ValueError("retrieval_invalid_document_vector")
    return vector


class OnnxSemanticModel:
    """BGE CLS pooling/normalization exported locally from the pinned BAAI model.

    The graph preserves the original float32 weights and includes pooling and
    normalization. There are no external initializers or custom operators.
    """

    def __init__(self, model_dir: Path, *, device: str = "cpu") -> None:
        if device != "cpu":
            raise ValueError("retrieval_onnx_cpu_required")
        if not model_dir.is_absolute() or sys.platform not in {"linux", "darwin"}:
            raise ValueError("retrieval_artifact_configuration_invalid")
        # Load the same open inode that was hashed, without duplicating the
        # entire model into a Python byte string. Release files are read-only
        # to the service account; the descriptor stays open through loading.
        fd = os.open(model_dir / "model.onnx", os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= 128 * 1024**2:
                raise ValueError("retrieval_artifact_size_invalid")
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024**2), b""):
                digest.update(chunk)
            after = os.fstat(stream.fileno())
            if (
                digest.hexdigest() != ONNX_MODEL_SHA256
                or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
            ):
                raise ValueError("retrieval_artifact_checksum_mismatch")
            tokenizer = _checked_bytes(model_dir / "tokenizer.json", TOKENIZER_SHA256, 1024**2)
            # The environment switch must precede runtime initialization; the
            # API alone may be too late to suppress an initialization event.
            os.environ["ORT_DISABLE_TELEMETRY"] = "1"
            runtime = importlib.import_module("onnxruntime")
            runtime.disable_telemetry_events()
            tokenizers = importlib.import_module("tokenizers")
            self._numpy = importlib.import_module("numpy")
            options = runtime.SessionOptions()
            options.intra_op_num_threads = 1
            options.inter_op_num_threads = 1
            options.enable_cpu_mem_arena = False
            options.enable_mem_pattern = False
            options.execution_mode = runtime.ExecutionMode.ORT_SEQUENTIAL
            stream.seek(0)
            directory = "/proc/self/fd" if sys.platform == "linux" else "/dev/fd"
            self._session = runtime.InferenceSession(
                f"{directory}/{stream.fileno()}", sess_options=options,
                providers=["CPUExecutionProvider"],
            )
        self._tokenizer = tokenizers.Tokenizer.from_str(tokenizer.decode("utf-8"))
        self._tokenizer.enable_truncation(max_length=512)
        self._tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")

    def encode(
        self, texts: list[str], *, query: bool = False, batch_size: int = 8,
    ) -> list[tuple[float, ...]]:
        if batch_size < 1:
            raise ValueError("retrieval_invalid_batch_size")
        if query:
            texts = ["为这个句子生成表示以用于检索相关文章：" + text for text in texts]  # noqa: RUF001
        result: list[tuple[float, ...]] = []
        # Bound activation memory even if a caller requests a larger batch.
        bounded_batch = min(batch_size, 2)
        for start in range(0, len(texts), bounded_batch):
            items = self._tokenizer.encode_batch(texts[start:start + bounded_batch])
            feeds = {
                name: self._numpy.asarray(
                    [getattr(item, attribute) for item in items], dtype=self._numpy.int64,
                )
                for name, attribute in (
                    ("input_ids", "ids"), ("attention_mask", "attention_mask"),
                    ("token_type_ids", "type_ids"),
                )
            }
            output = self._session.run(["embeddings"], feeds)[0]
            if output.shape != (len(items), EMBEDDING_DIMENSION):
                raise ValueError("retrieval_invalid_embedding_count")
            result.extend(_vector(row) for row in output.tolist())
        return result


class Encoder(Protocol):
    def encode(
        self, texts: list[str], *, query: bool = False, batch_size: int = 8,
    ) -> list[tuple[float, ...]]: ...


class PrecomputedDocumentEncoder:
    """Reuse only exact document chunks; questions always use the live encoder."""

    def __init__(self, encoder: Encoder, path: Path, sha256: str) -> None:
        self.encoder = encoder
        self.path = path
        self.sha256 = sha256
        self._vectors: dict[str, tuple[float, ...]] | None = None

    def _load(self) -> dict[str, tuple[float, ...]]:
        if self._vectors is None:
            data = json.loads(_checked_bytes(self.path, self.sha256, 32 * 1024**2))
            if (
                not isinstance(data, dict)
                or set(data) != {"schema", "model_sha256", "dimension", "vectors"}
                or data.get("schema") != "bge-document-vectors-v1"
                or data.get("model_sha256") != ONNX_MODEL_SHA256
                or data.get("dimension") != EMBEDDING_DIMENSION
                or not isinstance(data.get("vectors"), dict)
                or not 1 <= len(data["vectors"]) <= 4096
            ):
                raise ValueError("retrieval_precomputed_index_invalid")
            vectors = {}
            for key, values in data["vectors"].items():
                if re.fullmatch(r"[0-9a-f]{64}", key) is None:
                    raise ValueError("retrieval_precomputed_index_invalid")
                vectors[key] = _vector(values)
            self._vectors = vectors
        return self._vectors

    def encode(
        self, texts: list[str], *, query: bool = False, batch_size: int = 8,
    ) -> list[tuple[float, ...]]:
        if query:
            return self.encoder.encode(texts, query=True, batch_size=batch_size)
        table = self._load()
        keys = [hashlib.sha256(text.encode("utf-8")).hexdigest() for text in texts]
        missing = [index for index, key in enumerate(keys) if key not in table]
        fresh = (
            self.encoder.encode([texts[i] for i in missing], batch_size=batch_size)
            if missing else []
        )
        if len(fresh) != len(missing):
            raise ValueError("retrieval_invalid_embedding_count")
        computed = dict(zip(missing, fresh, strict=True))
        # A changed document is computed afresh, never matched by ID or an old version.
        return [computed[i] if i in computed else table[key] for i, key in enumerate(keys)]
