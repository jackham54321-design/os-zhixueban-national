from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_course_agent_service import setup_agent as setup_agent

from os_agent_system.main import create_app
from os_agent_system.modules.qa.course_agent_hybrid import (
    ScopedHybridRetriever,
    UnavailableRetriever,
)
from os_agent_system.modules.qa.course_agent_retrieval import RetrievalDocument, text_sha256
from os_agent_system.modules.qa.onnx_semantic_model import (
    EMBEDDING_DIMENSION,
    ONNX_MODEL_SHA256,
    OnnxSemanticModel,
    PrecomputedDocumentEncoder,
)


class Encoder:
    def __init__(self):
        self.calls = []

    def encode(self, texts, *, query=False, batch_size=8):
        self.calls.append((list(texts), query))
        return [(0.0, 1.0) + (0.0,) * (EMBEDDING_DIMENSION - 2)] * len(texts)


def index_file(tmp_path: Path, mutate=None):
    data = {
        "schema": "bge-document-vectors-v1", "model_sha256": ONNX_MODEL_SHA256,
        "dimension": EMBEDDING_DIMENSION,
        "vectors": {text_sha256("known document"): [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)},
    }
    if mutate:
        mutate(data)
    raw = json.dumps(data).encode()
    path = tmp_path / "index.json"
    path.write_bytes(raw)
    return path, hashlib.sha256(raw).hexdigest()


def test_exact_document_reuse_but_changed_text_and_questions_always_encode(tmp_path):
    path, digest = index_file(tmp_path)
    delegate = Encoder()
    model = PrecomputedDocumentEncoder(delegate, path, digest)
    original = path.read_bytes()
    vectors = model.encode(["known document", "known document changed", "known document"])
    assert vectors[0] == vectors[2] and vectors[0][0] == 1.0
    assert vectors[1][1] == 1.0
    assert delegate.calls == [(["known document changed"], False)]
    assert model.encode(["known document"], query=True)[0][1] == 1.0
    assert delegate.calls[-1] == (["known document"], True)
    assert path.read_bytes() == original


@pytest.mark.parametrize("mutation", [
    lambda data: data.update(model_sha256="0" * 64),
    lambda data: data.update(dimension=384),
    lambda data: data.update(schema="other"),
    lambda data: data.update(vectors={}),
    lambda data: data.update(vectors={"not-a-hash": [1.0] + [0.0] * 511}),
    lambda data: data["vectors"].update({text_sha256("other"): [float("nan")] * 512}),
    lambda data: data["vectors"].update({text_sha256("other"): [False] * 512}),
    lambda data: data["vectors"].update({text_sha256("other"): [0.0] * 512}),
])
def test_invalid_or_wrong_model_index_is_rejected_before_inference(tmp_path, mutation):
    path, digest = index_file(tmp_path, mutation)
    delegate = Encoder()
    model = PrecomputedDocumentEncoder(delegate, path, digest)
    with pytest.raises(ValueError, match="retrieval_"):
        model.encode(["known document"])
    assert delegate.calls == []


def test_modified_index_bytes_are_rejected_before_inference(tmp_path):
    path, digest = index_file(tmp_path)
    path.write_bytes(path.read_bytes() + b" ")
    delegate = Encoder()
    with pytest.raises(ValueError, match="checksum_mismatch"):
        PrecomputedDocumentEncoder(delegate, path, digest).encode(["known document"])
    assert delegate.calls == []


def test_index_cannot_add_documents_outside_authorized_inputs(tmp_path):
    path, digest = index_file(tmp_path)
    model = PrecomputedDocumentEncoder(Encoder(), path, digest)
    retriever = ScopedHybridRetriever(model, minimum_similarity=0.1)
    result = retriever.prepare("changed", [RetrievalDocument("allowed", "known document changed")],
                               scope=("approved",), limit=3)
    assert result.keys == ("allowed",)


def test_invalid_graph_is_rejected_before_optional_dependencies(tmp_path):
    (tmp_path / "model.onnx").write_bytes(b"not an executable graph")
    with pytest.raises(ValueError, match="checksum_mismatch"):
        OnnxSemanticModel(tmp_path)


def test_telemetry_is_disabled_before_runtime_import_and_session(tmp_path, monkeypatch):
    from os_agent_system.modules.qa import onnx_semantic_model as module

    graph, tokenizer = b"synthetic graph", b"{}"
    (tmp_path / "model.onnx").write_bytes(graph)
    (tmp_path / "tokenizer.json").write_bytes(tokenizer)
    monkeypatch.setattr(module, "ONNX_MODEL_SHA256", hashlib.sha256(graph).hexdigest())
    monkeypatch.setattr(module, "TOKENIZER_SHA256", hashlib.sha256(tokenizer).hexdigest())
    monkeypatch.setenv("ORT_DISABLE_TELEMETRY", "0")
    events = []

    def session(path, **_kwargs):
        assert events[:2] == ["runtime_import_disabled", "api_disabled"]
        assert Path(path).read_bytes() == graph
        events.append("session")
        return object()

    runtime = SimpleNamespace(
        SessionOptions=SimpleNamespace, ExecutionMode=SimpleNamespace(ORT_SEQUENTIAL=0),
        disable_telemetry_events=lambda: events.append("api_disabled"), InferenceSession=session,
    )
    tokens = SimpleNamespace(
        enable_truncation=lambda **_kwargs: None, enable_padding=lambda **_kwargs: None,
    )

    def load(name):
        if name == "onnxruntime":
            assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"
            events.append("runtime_import_disabled")
            return runtime
        if name == "tokenizers":
            return SimpleNamespace(Tokenizer=SimpleNamespace(from_str=lambda _: tokens))
        assert name == "numpy"
        return object()

    monkeypatch.setattr(module.importlib, "import_module", load)
    OnnxSemanticModel(tmp_path)
    assert events == ["runtime_import_disabled", "api_disabled", "session"]


@pytest.mark.parametrize("case", ["missing_digest", "missing_path", "wrong_model"])
def test_incomplete_index_configuration_fails_closed(setup_agent, database, tmp_path, case):
    service, _actor, _page, _gateway = setup_agent
    settings = service.settings.model_copy(deep=True)
    settings.global_qa_retrieval_mode = "hybrid"
    settings.global_qa_retrieval_min_similarity = 0.5
    settings.global_qa_retrieval_model_kind = "bge-small-zh-v1.5-onnx"
    settings.global_qa_retrieval_index_file = tmp_path / "index.json"
    settings.global_qa_retrieval_index_sha256 = "0" * 64
    if case == "missing_digest":
        settings.global_qa_retrieval_index_sha256 = None
    elif case == "missing_path":
        settings.global_qa_retrieval_index_file = None
    else:
        settings.global_qa_retrieval_model_kind = "bge-small-zh-v1.5"
    app = create_app(settings=settings, database=database)
    assert isinstance(app.state.course_agent_retriever, UnavailableRetriever)


@pytest.mark.parametrize("graph_enabled", [False, True])
def test_live_retrieval_configuration_attestation_keeps_the_private_boundary(
    client, database, tmp_path, monkeypatch, graph_enabled,
):
    from sqlalchemy import text

    from os_agent_system.core.config import EXPECTED_ALEMBIC_REVISION

    with database.engine.begin() as connection:
        connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        connection.execute(text("INSERT INTO alembic_version VALUES (:revision)"),
                           {"revision": EXPECTED_ALEMBIC_REVISION})
    current = client.app.state.settings
    current.global_qa_graph_enabled = graph_enabled
    current.global_qa_retrieval_mode = "hybrid"
    current.global_qa_retrieval_model_kind = "bge-small-zh-v1.5-onnx"
    current.global_qa_retrieval_index_sha256 = "a" * 64
    client.app.state.course_agent_retriever = ScopedHybridRetriever(
        PrecomputedDocumentEncoder(Encoder(), tmp_path / "unloaded.json", "a" * 64),
        minimum_similarity=0.50,
    )
    monkeypatch.setenv("ORT_DISABLE_TELEMETRY", "1")
    result = client.get("/internal/deployment-attestation")
    assert result.status_code == 200
    assert result.json()["course_retrieval"] == {
        "mode": "hybrid", "model_kind": "bge-small-zh-v1.5-onnx",
        "backend": "ScopedHybridRetriever", "document_index_configured": True,
        "configured_index_sha256": "a" * 64, "ort_telemetry_disabled": True,
        "graph_enabled": graph_enabled,
    }
    current.environment = "production"
    denied = client.get(
        "/internal/deployment-attestation", headers={"X-Forwarded-For": "127.0.0.1"},
    )
    assert denied.status_code == 404 and "course_retrieval" not in denied.text


@pytest.mark.skipif(not os.getenv("RAG_REAL_ONNX_DIR"), reason="local ONNX model not requested")
def test_real_onnx_index_http_replay_and_failure(setup_agent, database, tmp_path):
    from conftest import FIXTURE_TOKEN
    from fastapi.testclient import TestClient
    from test_course_agent_service import ask, key

    service, actor, page, gateway = setup_agent
    capture = Encoder()
    service.retriever = ScopedHybridRetriever(capture, minimum_similarity=0.1)
    service._prepare_retrieval(actor, ask(page))
    chunks = [text for texts, query in capture.calls if not query for text in texts]
    assert chunks
    directory = Path(os.environ["RAG_REAL_ONNX_DIR"])
    actual = OnnxSemanticModel(directory)
    vectors = actual.encode(chunks)
    raw = json.dumps({
        "schema": "bge-document-vectors-v1", "model_sha256": ONNX_MODEL_SHA256,
        "dimension": 512, "vectors": dict(zip(map(text_sha256, chunks), vectors, strict=True)),
    }).encode()
    path = tmp_path / "real-index.json"
    path.write_bytes(raw)
    settings = service.settings.model_copy(deep=True)
    settings.global_qa_retrieval_mode = "hybrid"
    settings.global_qa_retrieval_model_dir = directory
    settings.global_qa_retrieval_model_kind = "bge-small-zh-v1.5-onnx"
    settings.global_qa_retrieval_device = "cpu"
    settings.global_qa_retrieval_min_similarity = 0.50
    settings.global_qa_retrieval_index_file = path
    settings.global_qa_retrieval_index_sha256 = hashlib.sha256(raw).hexdigest()
    app = create_app(settings=settings, database=database)
    app.state.model_gateway = gateway
    wrapped = app.state.course_agent_retriever.encoder
    assert isinstance(wrapped, PrecomputedDocumentEncoder)
    assert wrapped.encoder._model is None
    calls = []
    encode = wrapped.encoder.encode

    def track(texts, *, query=False, batch_size=8):
        calls.append((len(texts), query))
        return encode(texts, query=query, batch_size=batch_size)

    wrapped.encoder.encode = track
    with TestClient(app) as client:
        client.headers["Authorization"] = f"Bearer {FIXTURE_TOKEN}"
        request_id = key()
        response = client.post("/api/v1/learning/global-qa/ask", json=ask(page).model_dump(),
                               headers={"Idempotency-Key": request_id})
        assert response.status_code == 200 and response.json()["citations"]
        assert calls == [(1, True)]
        app.state.course_agent_retriever = UnavailableRetriever()
        replay = client.post("/api/v1/learning/global-qa/ask", json=ask(page).model_dump(),
                             headers={"Idempotency-Key": request_id})
        assert replay.status_code == 200 and replay.json() == response.json()
        denied = client.post("/api/v1/learning/global-qa/ask", json=ask(page).model_dump(),
                             headers={"Idempotency-Key": key()})
        assert denied.status_code == 503
    assert len(gateway.requests) == 2
