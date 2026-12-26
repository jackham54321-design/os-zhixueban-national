import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from os_agent_system.core.database import Database
from os_agent_system.modules.content.models import (
    ContentVersion,
    CoursePathContentBinding,
    Enrollment,
    KnowledgePoint,
    TeachingContentBlock,
    User,
)
from os_agent_system.modules.learning.exam_training_models import (
    ExamPracticeAttempt,
    ExamPracticeDraftRevision,
    ExamPracticeSubmission,
)
from os_agent_system.modules.learning.models import (
    LearningEvent,
    LearningPath,
    LearningSession,
    QuestionAttempt,
    StageAttempt,
)


def _payload(database: Database, ids: dict[str, str]) -> dict[str, object]:
    with database.session_factory.begin() as db:
        point = db.scalar(select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001"))
        assert point
        binding = db.scalar(select(CoursePathContentBinding))
        assert binding
        for index, role in enumerate(("concept", "transfer", "delayed_review"), 1):
            db.add(
                TeachingContentBlock(
                    content_version_id=ids["content_version_id"],
                    knowledge_point_id=point.id,
                    source_id=f"CP-{index}",
                    block_order=index,
                    block_type="example",
                    source_reference="original fixture",
                    review_status="approved",
                    payload={
                        "kind": "checkpoint",
                        "assessment_mode": "formative_not_graded",
                        "options": ["资源管理", "应用业务"],
                        "answer_key": "A",
                        "practice_role": role,
                    },
                )
            )
        return {
            "course_id": ids["course_id"],
            "content_version_id": ids["content_version_id"],
            "course_path_binding_id": binding.id,
            "stage_source_id": "STG-01-1",
            "knowledge_point_source_id": "KP-01-001",
            "path_type": "beginner",
        }


def _numeric_payload(database: Database, ids: dict[str, str]) -> dict[str, object]:
    context = _payload(database, ids)
    with database.session_factory.begin() as db:
        point = db.scalar(select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001"))
        db.add(TeachingContentBlock(
            content_version_id=ids["content_version_id"], knowledge_point_id=point.id,
            source_id="CP-NUMERIC", block_order=10, block_type="example",
            source_reference="synthetic numeric fixture", review_status="approved",
            payload={
                "kind": "checkpoint", "assessment_mode": "formative_not_graded",
                "response_format": "numeric_fields", "practice_role": "transfer",
                "prompt": "Page size 1024 B; page table 0 to 5, 1 to 2; address 1500 B.",
                "fields": [
                    {"id":"size", "label":"Page size", "unit":"B"},
                    {"id":"starts", "label":"Page starts", "unit":"B",
                     "kind":"integer_list", "length":2},
                    {"id":"page", "label":"Page number"},
                    {"id":"physical", "label":"Physical address", "unit":"B"},
                ],
                "answer_values": {"size":1024, "starts":[5120,2048],
                                  "page":1, "physical":2524},
                "problem_identity":{"kind":"paging", "physical_memory_bytes":16384,
                    "frame_count":16,"logical_bytes":2048,"address":1500,
                    "page_table":[{"page":0,"frame":5},{"page":1,"frame":2}]},
            },
        ))
    return {**context, "block_source_id":"CP-NUMERIC",
            "client_event_id":f"checkpoint:{uuid4()}",
            "reflection":json.dumps({"size":"01024", "starts":"5120, 2048",
                                     "page":"1", "physical":"2524"})}


def test_numeric_task_grades_every_step_and_replays_without_formal_writes(
    client: TestClient, database: Database, seeded_ids: dict[str,str],
) -> None:
    body = _numeric_payload(database,seeded_ids)
    first = client.post("/api/v1/learning/checkpoint-attempts",json=body)
    assert first.status_code == 200, first.text
    assert first.json()["correct"] is True
    assert first.json()["independent"] is True
    assert first.json()["incorrect_fields"] == []
    assert client.post("/api/v1/learning/checkpoint-attempts",json=body).json() == first.json()
    wrong = {**body, "client_event_id":f"checkpoint:{uuid4()}",
             "reflection":json.dumps({"size":1024, "starts":"2048，5120",
                                      "page":1, "physical":1500})}
    second = client.post("/api/v1/learning/checkpoint-attempts",json=wrong)
    assert second.status_code == 200, second.text
    assert second.json()["correct"] is False
    assert second.json()["incorrect_fields"] == ["starts","physical"]
    # A later correct redo of the same, already-exposed problem is not a new
    # independent result. Prior wrong values remain in the append-only history.
    third = client.post("/api/v1/learning/checkpoint-attempts",json={
        **body, "client_event_id":f"checkpoint:{uuid4()}", "explanation_viewed":True,
    })
    assert third.json()["correct"] is True and third.json()["independent"] is False
    context={k:body[k] for k in ("course_id","content_version_id","course_path_binding_id",
                               "stage_source_id","knowledge_point_source_id","path_type")}
    progress=client.get("/api/v1/learning/checkpoint-progress",params=context)
    assert progress.status_code == 200,progress.text
    assert progress.json()["history_total"] == 3
    assert progress.json()["history"][1]["result"]["incorrect_fields"] == ["starts","physical"]
    with database.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(QuestionAttempt)) == 0
        assert db.scalar(select(func.count()).select_from(StageAttempt)) == 0
        assert db.scalar(select(func.count()).select_from(LearningEvent)) == 3


@pytest.mark.parametrize("values", [
    {"size":"", "starts":[5120,2048], "page":1, "physical":2524},
    {"size":1024, "starts":[5120], "page":1, "physical":2524},
    {"size":True, "starts":[5120,2048], "page":1, "physical":2524},
    {"size":1024.0, "starts":[5120,2048], "page":1, "physical":2524},
    {"size":1024, "starts":[5120,2048], "page":1, "physical":2524, "extra":0},
])
def test_numeric_incomplete_or_malformed_input_is_not_recorded_wrong(
    client:TestClient,database:Database,seeded_ids:dict[str,str],values,
) -> None:
    body=_numeric_payload(database,seeded_ids)
    response=client.post("/api/v1/learning/checkpoint-attempts",json={
        **body,"reflection":json.dumps(values),
    })
    assert response.status_code == 422,response.text
    with database.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(LearningEvent)) == 0


def test_practice_history_keeps_own_old_version_without_crossing_owner_or_scope(
    client:TestClient,database:Database,seeded_ids:dict[str,str],
) -> None:
    body=_numeric_payload(database,seeded_ids)
    saved=client.post("/api/v1/learning/checkpoint-attempts",json=body).json()
    with database.session_factory.begin() as db:
        owner=db.scalar(select(Enrollment.user_id))
        old_version=str(uuid4())
        db.add(ContentVersion(id=old_version,label="Previous synthetic lesson",
            workbook_sha256=uuid4().hex*2,assets_sha256=uuid4().hex*2,
            source_workbook="synthetic",source_assets="synthetic",status="retired"))
        other=str(uuid4())
        db.add(User(id=other,email="other-history@synthetic.invalid",status="active"))
        db.flush()
        for index, (user,course,path) in enumerate(((owner,body["course_id"],"beginner"),
                                  (other,body["course_id"],"beginner"),
                                  (owner,str(uuid4()),"beginner"),
                                  (owner,body["course_id"],"exam_408"))):
            db.add(LearningEvent(user_id=user,event_type="checkpoint_attempted",
                client_event_id=f"checkpoint:{uuid4()}",payload={
                    **body,"course_id":course,"path_type":path,
                    "content_version_id":old_version,"result":saved,
                    "numeric_question_fingerprint": f"{index+1:064x}",
                }))
    context={k:body[k] for k in ("course_id","content_version_id","course_path_binding_id",
                               "stage_source_id","knowledge_point_source_id","path_type")}
    response=client.get("/api/v1/learning/checkpoint-progress",params=context)
    assert response.status_code == 200,response.text
    result=response.json()
    assert result["history_total"] == 2
    assert {item["content_version_id"] for item in result["history"]} == {
        body["content_version_id"],old_version,
    }
    assert len(result["attempts"]) == 1
    assert set(result["seen_question_fingerprints"]) == {
        saved["question_fingerprint"], f"{1:064x}",
    }
    client.headers.pop("Authorization")
    assert client.get("/api/v1/learning/checkpoint-progress",params=context).status_code == 401


@pytest.mark.parametrize("change", ["alias", "republish", "new_givens"])
def test_numeric_first_submission_uses_givens_across_copies_and_versions(
    client:TestClient,database:Database,seeded_ids:dict[str,str],change:str,
) -> None:
    body=_numeric_payload(database,seeded_ids)
    initial=client.post("/api/v1/learning/checkpoint-attempts",json=body)
    assert initial.status_code == 200,initial.text
    assert initial.json()["independent"] is True
    second={**body,"client_event_id":f"checkpoint:{uuid4()}"}
    with database.session_factory.begin() as db:
        block=db.scalar(select(TeachingContentBlock).where(
            TeachingContentBlock.source_id=="CP-NUMERIC"))
        if change=="republish":
            previous=str(uuid4())
            db.add(ContentVersion(id=previous,label="Previous synthetic revision",
                workbook_sha256=uuid4().hex*2,assets_sha256=uuid4().hex*2,
                source_workbook="synthetic",source_assets="synthetic",status="retired"))
            db.flush()
            event=db.scalar(select(LearningEvent))
            event.payload={**event.payload,"content_version_id":previous,
                "course_path_binding_id":str(uuid4())}
        else:
            data=deepcopy(block.payload)
            if change=="alias":
                data["fields"][0]["id"]="bytes_per_page"
                data["answer_values"]["bytes_per_page"]=data["answer_values"].pop("size")
                values=json.loads(second["reflection"])
                values["bytes_per_page"]=values.pop("size")
                second["reflection"]=json.dumps(values)
            else:
                data["problem_identity"]["physical_memory_bytes"]*=2
                data["problem_identity"]["frame_count"]*=2
                data["prompt"] = (
                    "Memory 32768 B, 32 equal frames; table 0 to 5, 1 to 2; address 1500 B."
                )
            second["block_source_id"]="CP-NUMERIC-COPY"
            db.add(TeachingContentBlock(content_version_id=block.content_version_id,
                knowledge_point_id=block.knowledge_point_id,source_id="CP-NUMERIC-COPY",
                block_order=11,block_type="example",source_reference="synthetic copy",
                review_status="approved",payload=data))
    result=client.post("/api/v1/learning/checkpoint-attempts",json=second)
    assert result.status_code == 200,result.text
    assert result.json()["correct"] is True
    assert result.json()["independent"] is (change=="new_givens")
    assert (result.json()["question_fingerprint"] != initial.json()["question_fingerprint"]) is (
        change=="new_givens"
    )


def test_deeply_nested_numeric_input_returns_422_without_a_record(
    client:TestClient,database:Database,seeded_ids:dict[str,str],
) -> None:
    body=_numeric_payload(database,seeded_ids)
    result=client.post("/api/v1/learning/checkpoint-attempts",json={
        **body,"reflection":"["*1200+"0"+"]"*1200,
    })
    assert result.status_code==422,result.text
    with database.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(LearningEvent))==0


def test_history_is_bounded_and_incompatible_old_version_does_not_block_current_progress(
    client:TestClient,database:Database,seeded_ids:dict[str,str],
) -> None:
    body=_numeric_payload(database,seeded_ids)
    saved=client.post("/api/v1/learning/checkpoint-attempts",json=body).json()
    with database.session_factory.begin() as db:
        original=db.scalar(select(LearningEvent))
        old=str(uuid4())
        db.add(ContentVersion(id=old,label="Old incompatible fixture",
            workbook_sha256=uuid4().hex*2,assets_sha256=uuid4().hex*2,
            source_workbook="synthetic",source_assets="synthetic",status="retired"))
        db.flush()
        # Older than the recent 20 and without a surviving content-version
        # row: the student's own event still prevents relabeling as unseen.
        oldest_id = str(uuid4())
        oldest_time = datetime.now(UTC) - timedelta(days=2)
        oldest_result = {**saved, "event_id":oldest_id,
            "submitted_at":oldest_time.isoformat(), "question_fingerprint":"b"*64}
        db.add(LearningEvent(id=oldest_id,user_id=original.user_id,
            event_type="checkpoint_attempted",client_event_id=f"checkpoint:{uuid4()}",
            occurred_at=oldest_time,payload={**original.payload,"content_version_id":str(uuid4()),
                "numeric_question_fingerprint":"b"*64,"result":oldest_result}))
        for index in range(22):
            ident=str(uuid4())
            occurred=datetime.now(UTC)+timedelta(seconds=index)
            result={**saved,"event_id":ident,"submitted_at":occurred.isoformat()}
            if index==21:
                result={"incompatible_legacy_format":True}
            db.add(LearningEvent(id=ident,user_id=original.user_id,
                event_type="checkpoint_attempted",client_event_id=f"checkpoint:{uuid4()}",
                occurred_at=occurred,payload={**original.payload,"result":result,
                    "content_version_id":old if index==21 else body["content_version_id"]}))
    context={k:body[k] for k in ("course_id","content_version_id","course_path_binding_id",
                               "stage_source_id","knowledge_point_source_id","path_type")}
    response=client.get("/api/v1/learning/checkpoint-progress",params=context)
    assert response.status_code==200,response.text
    assert response.json()["history_total"]==24
    assert set(response.json()["seen_question_fingerprints"])=={
        saved["question_fingerprint"],"b"*64,
    }
    assert all(item["result"]["event_id"] != oldest_id for item in response.json()["history"])
    assert response.json()["history_incomplete"] is True
    assert len(response.json()["history"])<=20
    with database.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(LearningEvent))==24


def test_server_checks_saves_replays_and_keeps_formal_tables_unchanged(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    context = _payload(database, seeded_ids)
    body = {
        **context,
        "client_event_id": f"checkpoint:{uuid4()}",
        "block_source_id": "CP-2",
        "selected": "A",
    }
    first = client.post("/api/v1/learning/checkpoint-attempts", json=body)
    assert first.status_code == 200, first.text
    assert first.json()["independent"] is True
    assert client.post("/api/v1/learning/checkpoint-attempts", json=body).json() == first.json()
    conflict = client.post("/api/v1/learning/checkpoint-attempts", json={**body, "selected": "B"})
    assert conflict.status_code == 409
    retry = client.post(
        "/api/v1/learning/checkpoint-attempts",
        json={**body, "client_event_id": f"checkpoint:{uuid4()}"},
    )
    assert retry.json()["independent"] is False
    progress = client.get("/api/v1/learning/checkpoint-progress", params=context)
    assert progress.status_code == 200, progress.text
    assert progress.json()["independent_transfer_count"] == 1
    with database.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(QuestionAttempt)) == 0
        assert db.scalar(select(func.count()).select_from(StageAttempt)) == 0
        assert db.scalar(select(func.count()).select_from(LearningEvent)) == 2


def test_stale_scope_foreign_block_and_revoked_access_are_rejected(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    context = _payload(database, seeded_ids)
    body = {
        **context,
        "client_event_id": f"checkpoint:{uuid4()}",
        "block_source_id": "CP-1",
        "selected": "A",
    }
    assert (
        client.post(
            "/api/v1/learning/checkpoint-attempts",
            json={**body, "content_version_id": str(uuid4())},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/learning/checkpoint-attempts", json={**body, "block_source_id": "elsewhere"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/learning/checkpoint-attempts", json={**body, "selected": "Z"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/learning/checkpoint-attempts",
            json={**body, "knowledge_point_source_id": "KP-99-001"},
        ).status_code
        == 404
    )
    client.headers.pop("Authorization")
    assert client.post("/api/v1/learning/checkpoint-attempts", json=body).status_code == 401


def test_hints_and_less_than_24_hours_never_count_as_retention(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    context = _payload(database, seeded_ids)
    body = {
        **context,
        "client_event_id": f"checkpoint:{uuid4()}",
        "block_source_id": "CP-1",
        "selected": "A",
        "hints_used": 1,
    }
    hinted = client.post("/api/v1/learning/checkpoint-attempts", json=body)
    assert hinted.json()["independent"] is False
    delayed = {
        **body,
        "block_source_id": "CP-3",
        "hints_used": 0,
        "client_event_id": f"checkpoint:{uuid4()}",
    }
    early = client.post("/api/v1/learning/checkpoint-attempts", json=delayed)
    assert early.status_code == 409
    assert early.json()["detail"]["code"] == "checkpoint_review_not_due"
    with database.session_factory.begin() as db:
        events = list(db.scalars(select(LearningEvent).order_by(LearningEvent.occurred_at)))
        events[0].occurred_at = datetime.now(UTC) - timedelta(hours=25)
        # A fresh delayed variant, not repeating the answer already revealed in CP-3.
        point = db.scalar(select(KnowledgePoint).where(KnowledgePoint.source_id == "KP-01-001"))
        assert point
        db.add(
            TeachingContentBlock(
                content_version_id=seeded_ids["content_version_id"],
                knowledge_point_id=point.id,
                source_id="CP-4",
                block_order=4,
                block_type="example",
                source_reference="fixture",
                review_status="approved",
                payload={
                    "kind": "checkpoint",
                    "assessment_mode": "formative_not_graded",
                    "options": ["yes", "no"],
                    "answer_key": "A",
                    "practice_role": "delayed_review",
                },
            )
        )
    later = client.post(
        "/api/v1/learning/checkpoint-attempts",
        json={**delayed, "block_source_id": "CP-4", "client_event_id": f"checkpoint:{uuid4()}"},
    )
    assert later.json()["delayed_review_passed"] is True


def test_same_version_rebinding_does_not_inherit_checkpoint_evidence(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    context = _payload(database, seeded_ids)
    body = {
        **context,
        "client_event_id": f"checkpoint:{uuid4()}",
        "block_source_id": "CP-2",
        "selected": "A",
    }
    assert client.post("/api/v1/learning/checkpoint-attempts", json=body).status_code == 200
    with database.session_factory.begin() as db:
        old = db.get(CoursePathContentBinding, str(context["course_path_binding_id"]))
        assert old
        old.status = "retired"
        new = CoursePathContentBinding(
            course_id=str(context["course_id"]),
            content_version_id=str(context["content_version_id"]),
            path_type="course_current",
            status="active",
        )
        db.add(new)
        db.flush()
        context["course_path_binding_id"] = new.id
    result = client.get("/api/v1/learning/checkpoint-progress", params=context)
    assert result.status_code == 200, result.text
    assert result.json()["completed_count"] == 0
    assert result.json()["review_available_at"] is None
    assert client.post("/api/v1/learning/checkpoint-attempts", json=body).status_code == 409


def test_many_retries_return_only_latest_response_and_preserve_aggregate_evidence(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    context = _payload(database, seeded_ids)
    response = client.post(
        "/api/v1/learning/checkpoint-attempts",
        json={
            **context,
            "client_event_id": f"checkpoint:{uuid4()}",
            "block_source_id": "CP-2",
            "selected": "A",
        },
    )
    assert response.status_code == 200
    with database.session_factory.begin() as db:
        original = db.scalar(select(LearningEvent))
        assert original
        for index in range(300):
            result = {
                **original.payload["result"],
                "independent": False,
                "selected": "B",
                "correct": False,
            }
            db.add(
                LearningEvent(
                    user_id=original.user_id,
                    event_type="checkpoint_attempted",
                    client_event_id=f"checkpoint:{uuid4()}",
                    payload={**original.payload, "result": result},
                    occurred_at=datetime.now(UTC) + timedelta(microseconds=index),
                )
            )
    progress = client.get("/api/v1/learning/checkpoint-progress", params=context)
    assert progress.status_code == 200, progress.text
    assert len(progress.json()["attempts"]) == 1
    assert progress.json()["independent_transfer_count"] == 1
    overview = client.get("/api/v1/learning/overview")
    assert overview.json()[0]["next_action"]["kind"] == "remediate"


@pytest.mark.parametrize("stage_id", ["STG-01-1", "FINAL-REVIEW", "FINAL-REVIEW-CHAPTER-1"])
def test_final_review_resume_and_remediation_keep_their_own_path(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
    stage_id: str,
) -> None:
    context = _payload(database, seeded_ids)
    client.app.state.settings.final_review_anchor_stage_source_ids = ["STG-01-1"]
    with database.session_factory.begin() as db:
        user_id = db.scalar(select(Enrollment.user_id))
        assert user_id
        path = LearningPath(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            path_type="final_review",
            course_path_binding_id=str(context["course_path_binding_id"]),
            ordered_stage_source_ids=["STG-01-1"],
        )
        db.add(path)
        db.flush()
        session = LearningSession(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=str(context["course_path_binding_id"]),
            stage_source_id=stage_id,
            learning_path_id=path.id,
        )
        db.add(session)
        db.flush()
        attempt = StageAttempt(
            session_id=session.id,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=str(context["course_path_binding_id"]),
            path_type="final_review",
            stage_source_id=stage_id,
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=42,
            question_source_ids=["Q-0001"],
        )
        db.add(attempt)
        db.flush()
        attempt_id = attempt.id
    current = client.get("/api/v1/learning/overview").json()[0]["next_action"]
    assert current["kind"] == "resume"
    assert parse_qs(urlsplit(current["target_url"]).query)["pathType"] == ["final_review"]
    assert urlsplit(current["target_url"]).path == f"/learn/practice/{stage_id}"
    assert parse_qs(urlsplit(current["target_url"]).query)["version"] == [
        seeded_ids["content_version_id"]
    ]
    with database.session_factory.begin() as db:
        attempt = db.get(StageAttempt, attempt_id)
        assert attempt
        attempt.passed = False
        attempt.score = 0
        attempt.core_score = 0
        attempt.completed_at = datetime.now(UTC)
    current = client.get("/api/v1/learning/overview").json()[0]["next_action"]
    assert current["kind"] == "remediate"
    assert parse_qs(urlsplit(current["target_url"]).query)["pathType"] == ["final_review"]


def test_exam_path_resumes_its_formal_and_partial_or_edited_true_exam_answers(
    client: TestClient,
    database: Database,
    seeded_ids: dict[str, str],
) -> None:
    _payload(database, seeded_ids)
    client.app.state.settings.exam_408_stage_source_ids = ["STG-01-1"]
    with database.session_factory.begin() as db:
        from os_agent_system.modules.content.models import ContentVersion

        db.get(ContentVersion, seeded_ids["content_version_id"]).validation_report = {
            "content_origin": {
                "kind": "original",
                "course_path": "exam_408",
                "scope": "full_operating_system_course",
                "rights_status": "owned",
            }
        }
        from os_agent_system.modules.content.models import Question

        db.scalar(select(Question).where(Question.source_id == "Q-0001")).audience = "408"
        user_id = db.scalar(select(Enrollment.user_id))
        binding = CoursePathContentBinding(
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            path_type="exam_408",
            status="active",
        )
        db.add(binding)
        db.flush()
        path = LearningPath(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            path_type="exam_408",
            course_path_binding_id=binding.id,
            ordered_stage_source_ids=["STG-01-1"],
        )
        db.add(path)
        db.flush()
        session = LearningSession(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding.id,
            stage_source_id="STG-01-1",
            learning_path_id=path.id,
        )
        db.add(session)
        db.flush()
        formal = StageAttempt(
            session_id=session.id,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            course_path_binding_id=binding.id,
            path_type="exam_408",
            stage_source_id="STG-01-1",
            blueprint_source_id="TB-01-1",
            attempt_number=1,
            random_seed=42,
            question_source_ids=["Q-0001"],
        )
        db.add(formal)
        db.flush()
        formal_id, binding_id = formal.id, binding.id
    result = client.get("/api/v1/learning/overview").json()[0]["next_action"]
    assert result["kind"] == "resume"
    assert parse_qs(urlsplit(result["target_url"]).query)["pathType"] == ["exam_408"]
    with database.session_factory.begin() as db:
        formal = db.get(StageAttempt, formal_id)
        formal.completed_at = datetime.now(UTC)
        formal.passed = False
    result = client.get("/api/v1/learning/overview").json()[0]["next_action"]
    assert result["kind"] == "remediate"
    assert parse_qs(urlsplit(result["target_url"]).query)["pathType"] == ["exam_408"]
    with database.session_factory.begin() as db:
        db.get(StageAttempt, formal_id).passed = True
        attempt = ExamPracticeAttempt(
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            binding_id=binding_id,
            mode="topic",
            status="submitted",
            revision=2,
            question_source_ids=["A", "B"],
        )
        db.add(attempt)
        db.flush()
        attempt_id = attempt.id
        for revision, question in ((1, "A"), (2, "B")):
            db.add(
                ExamPracticeDraftRevision(
                    attempt_id=attempt.id,
                    user_id=user_id,
                    revision=revision,
                    answers={question: {"response": "A"}},
                    changed_source_id=question,
                )
            )
        submission = ExamPracticeSubmission(
            attempt_id=attempt.id,
            user_id=user_id,
            course_id=seeded_ids["course_id"],
            content_version_id=seeded_ids["content_version_id"],
            revision=2,
            idempotency_key="part-A",
            answers_snapshot={"A": {"response": "A"}},
            result_snapshot={},
            fingerprint="a" * 64,
        )
        db.add(submission)
        db.flush()
        submission_id = submission.id
    # B is pending even though A was submitted at the current whole-workspace revision.
    result = client.get("/api/v1/learning/overview").json()[0]["next_action"]
    assert result["kind"] == "resume"
    assert parse_qs(urlsplit(result["target_url"]).query)["attempt"] == [attempt_id]
    with database.session_factory.begin() as db:
        db.get(ExamPracticeSubmission, submission_id).answers_snapshot = {
            "A": {"response": "A"},
            "B": {"response": "B"},
        }
    assert client.get("/api/v1/learning/overview").json()[0]["next_action"]["kind"] != "resume"
    # Editing a previously submitted question creates a genuinely pending new revision.
    with database.session_factory.begin() as db:
        db.get(ExamPracticeAttempt, attempt_id).revision = 3
        db.add(
            ExamPracticeDraftRevision(
                attempt_id=attempt_id,
                user_id=user_id,
                revision=3,
                answers={"B": {"response": "C"}},
                changed_source_id="B",
            )
        )
    assert client.get("/api/v1/learning/overview").json()[0]["next_action"]["kind"] == "resume"
    with database.session_factory.begin() as db:
        db.get(CoursePathContentBinding, binding_id).status = "retired"
    assert client.get("/api/v1/learning/overview").json()[0]["next_action"]["kind"] != "resume"
