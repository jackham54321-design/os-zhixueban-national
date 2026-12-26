"""Offline embedding model adapter; no remote code and no user-query persistence."""
# ruff: noqa: RUF001
from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path
from typing import Any, Literal

ModelKind = Literal[
    "bge-small-zh-v1.5", "qwen3-embedding-0.6b", "bge-small-zh-v1.5-onnx"
]

_MODEL_IDENTITIES = {
    "bge-small-zh-v1.5": (
        "BAAI/bge-small-zh-v1.5",
        "7999e1d3359715c523056ef9478215996d62a620",
        "354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026",
    ),
    "qwen3-embedding-0.6b": (
        "Qwen/Qwen3-Embedding-0.6B",
        "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd",
    ),
}
_MODEL_FILES = {
    "bge-small-zh-v1.5": {
        "config.json": "3853a7979202c348751b753e36f579c41d8da7d36af617d3d907e1fc9b441f2a",
        "tokenizer_config.json": "e6f3b96db926a37d4039995fbf5ad17de158dfb8f6343d607e4dbaad18d75f5a",
        "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
        "vocab.txt": "45bbac6b341c319adc98a532532882e91a9cefc0329aa57bac9ae761c27b291c",
        "special_tokens_map.json": (
            "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3"
        ),
        "model.safetensors": "354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026",
    },
    "qwen3-embedding-0.6b": {
        "config.json": "b5bf1f51fc45be473a54718cef92448d90a1be001bf9b9a44b8c7f10a19feaa9",
        "tokenizer_config.json": "253153d0738ceb4c668d2eff957714dd2bea0b56de772a9fdccd96cbf517e6a0",
        "tokenizer.json": "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a",
        "vocab.json": "ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
        "merges.txt": "8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5",
        "model.safetensors": "0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd",
    },
}


def document_chunks(text: str, *, size: int = 400, overlap: int = 80) -> tuple[str, ...]:
    """Bound model inputs while keeping nearby content together."""
    if size < 1 or overlap < 0 or overlap >= size:
        raise ValueError("retrieval_invalid_chunk_size")
    if not text.strip():
        raise ValueError("retrieval_empty_document")
    if len(text) <= size:
        return (text,)
    prefix = text[:80].strip()
    return tuple(
        prefix + "\n" + text[start : start + size]
        for start in range(0, len(text), size - overlap)
    )


class LocalSemanticModel:
    """Load only checked, local safetensors and built-in Transformers architectures."""

    def __init__(self, model_dir: Path, kind: ModelKind, *, device: str = "cpu") -> None:
        expected_model, expected_revision, expected_weights = _MODEL_IDENTITIES[kind]
        receipt = json.loads((model_dir / "download-receipt.json").read_text())
        if (
            not isinstance(receipt, dict)
            or receipt.get("status") != "PINNED_PUBLIC_MODEL_VERIFIED"
            or receipt.get("model") != expected_model
            or receipt.get("revision") != expected_revision
            or receipt.get("remote_model_code_downloaded") is not False
            or not isinstance(receipt.get("files"), dict)
            or set(receipt.get("files", {})) != set(_MODEL_FILES[kind])
        ):
            raise ValueError("retrieval_model_receipt_invalid")
        for name, info in receipt.get("files", {}).items():
            if not isinstance(info, dict) or type(info.get("bytes")) is not int:
                raise ValueError("retrieval_model_receipt_invalid")
            if name not in {
                "config.json", "tokenizer_config.json", "tokenizer.json", "vocab.json",
                "vocab.txt", "merges.txt", "special_tokens_map.json", "model.safetensors",
            }:
                raise ValueError("retrieval_model_file_invalid")
            path = model_dir / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("retrieval_model_file_invalid")
            digest = hashlib.sha256()
            with path.open("rb") as file:
                while chunk := file.read(1024 * 1024):
                    digest.update(chunk)
            if (
                digest.hexdigest() != _MODEL_FILES[kind][name]
                or info.get("sha256") != _MODEL_FILES[kind][name]
                or path.stat().st_size != info.get("bytes")
            ):
                raise ValueError("retrieval_model_checksum_mismatch")
        if receipt.get("files", {}).get("model.safetensors", {}).get("sha256") != expected_weights:
            raise ValueError("retrieval_model_checksum_mismatch")
        torch = importlib.import_module("torch")
        transformers = importlib.import_module("transformers")

        self.kind = kind
        self.device = device
        self._torch: Any = torch
        self.tokenizer = transformers.AutoTokenizer.from_pretrained(
            str(model_dir), local_files_only=True, trust_remote_code=False,
            padding_side="left" if kind == "qwen3-embedding-0.6b" else "right",
        )
        dtype = (
            torch.float16
            if device == "mps" and kind == "qwen3-embedding-0.6b"
            else torch.float32
        )
        self.model = transformers.AutoModel.from_pretrained(
            str(model_dir), local_files_only=True, trust_remote_code=False,
            use_safetensors=True, torch_dtype=dtype,
        ).to(device).eval()

    def encode(
        self, texts: list[str], *, query: bool = False, batch_size: int = 8
    ) -> list[tuple[float, ...]]:
        if batch_size < 1:
            raise ValueError("retrieval_invalid_batch_size")
        if query and self.kind == "bge-small-zh-v1.5":
            texts = ["为这个句子生成表示以用于检索相关文章：" + item for item in texts]
        elif query:
            instruction = "Given an operating systems question, retrieve relevant course material."
            texts = ["Instruct: " + instruction + "\nQuery:" + item for item in texts]
        vectors: list[tuple[float, ...]] = []
        for start in range(0, len(texts), batch_size):
            batch = self.tokenizer(
                texts[start : start + batch_size], padding=True, truncation=True,
                max_length=512, return_tensors="pt",
            )
            batch = {key: value.to(self.device) for key, value in batch.items()}
            with self._torch.inference_mode():
                hidden = self.model(**batch).last_hidden_state
                pooled = hidden[:, -1] if self.kind == "qwen3-embedding-0.6b" else hidden[:, 0]
                normalized = self._torch.nn.functional.normalize(pooled.float(), p=2, dim=1)
            vectors.extend(
                tuple(float(value) for value in row) for row in normalized.cpu().tolist()
            )
        return vectors


class LazyLocalSemanticModel:
    """Defer optional model import/loading until an authorized retrieval request."""

    def __init__(self, model_dir: Path | None, kind: ModelKind, *, device: str) -> None:
        self.model_dir, self.kind, self.device = model_dir, kind, device
        self._model: Any = None

    def encode(
        self, texts: list[str], *, query: bool = False, batch_size: int = 8
    ) -> list[tuple[float, ...]]:
        if self.model_dir is None or not self.model_dir.is_absolute():
            raise RuntimeError("retrieval_model_not_configured")
        if self._model is None:
            if self.kind == "bge-small-zh-v1.5-onnx":
                from os_agent_system.modules.qa.onnx_semantic_model import OnnxSemanticModel

                self._model = OnnxSemanticModel(self.model_dir, device=self.device)
            else:
                self._model = LocalSemanticModel(self.model_dir, self.kind, device=self.device)
        result: list[tuple[float, ...]] = self._model.encode(
            texts, query=query, batch_size=batch_size,
        )
        return result
