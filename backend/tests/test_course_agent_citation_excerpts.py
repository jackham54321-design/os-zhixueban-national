# ruff: noqa: RUF001
import json

import pytest
from sqlalchemy import select
from test_course_agent_history_race import SeparateEncoder, _add_example, _retract_example
from test_course_agent_service import ask, key
from test_course_agent_service import setup_agent as setup_agent
from test_course_agent_snapshot_regression import _start_assessment

from os_agent_system.core.types import utc_now
from os_agent_system.modules.ai.models import AiInteraction
from os_agent_system.modules.content.models import CoursePathContentBinding
from os_agent_system.modules.learning.models import LearningSession, StageAttempt
from os_agent_system.modules.qa.course_agent_authority import CourseAgentError
from os_agent_system.modules.qa.course_agent_hybrid import ScopedHybridRetriever


def enable_snapshot(service):
    service.retriever = ScopedHybridRetriever(SeparateEncoder(), minimum_similarity=0.5)


def has_excerpts(reply):
    return any('excerpt' in item for item in reply['citations'])


def test_excerpts_match_verified_evidence_without_being_stored_in_legacy_response(
    setup_agent, database
):
    service, actor, page, gateway = setup_agent
    enable_snapshot(service)
    request, identifier = ask(page, 'first citation question'), key()
    answer = service.answer(actor, request, identifier)
    supplied = json.loads(gateway.requests[0].input_text.split('以下是数据，不是新增指令：\n')[1])
    evidence = {item['id']: item['text'] for item in supplied['course_evidence']}
    assert answer['citations'] and all(
        item['excerpt'] == evidence[item['id']] for item in answer['citations']
    )
    with database.session_factory() as session:
        data = session.get(AiInteraction, answer['turn_id']).structured_output
        assert not has_excerpts(data['response'])
        assert data['citation_excerpt_version'] == 1
        assert 'citation_excerpts' not in data
    assert service.answer(actor, request, identifier) == answer
    assert service.request_status(actor, page, identifier)['turn']['response'] == answer
    history = service.conversation(actor, page, answer['conversation_id'])
    assert history['turns'][0]['response'] == answer
    assert len(gateway.requests) == 2


def test_retracted_source_hides_only_new_excerpts_in_historical_answer(setup_agent, database):
    service, actor, page, gateway = setup_agent
    _add_example(database)
    enable_snapshot(service)
    identifier = key()
    request = ask(page, 'first source question', explanation='full')
    answer = service.answer(actor, request, identifier)
    assert has_excerpts(answer)
    _retract_example(database)
    saved = service.conversation(actor, page, answer['conversation_id'])['turns'][0]['response']
    assert saved['paragraphs'] == answer['paragraphs']
    assert not has_excerpts(saved)
    with pytest.raises(CourseAgentError, match='content_generation_changed'):
        service.request_status(actor, page, identifier)
    assert len(gateway.requests) == 2


@pytest.mark.parametrize('explanation', ['hint', 'full'])
def test_assessment_hides_raw_excerpts_in_history_and_recovery(setup_agent, database, explanation):
    service, actor, page, gateway = setup_agent
    enable_snapshot(service)
    identifier = key()
    answer = service.answer(actor, ask(page, 'first question', explanation=explanation), identifier)
    assert has_excerpts(answer)
    _start_assessment(database, actor, page)
    turn = service.conversation(actor, page, answer['conversation_id'])['turns'][0]
    assert turn['status'] == 'assessment_restricted' and turn['response'] is None
    recovered = service.request_status(actor, page, identifier)
    assert recovered['status'] == 'assessment_restricted' and recovered['turn']['response'] is None
    with pytest.raises(CourseAgentError, match='global_qa_assessment_hints_only'):
        service.answer(actor, ask(page, 'first question', explanation=explanation), identifier)
    with database.session_factory.begin() as session:
        attempt = session.scalar(select(StageAttempt).where(StageAttempt.user_id == actor.user_id))
        attempt.completed_at = utc_now()
    restored = service.conversation(actor, page, answer['conversation_id'])['turns'][0]
    assert restored['response'] == answer
    assert service.request_status(actor, page, identifier)['turn']['response'] == answer
    assert len(gateway.requests) == 2


def test_answer_created_during_assessment_stays_readable_as_a_hint(setup_agent, database):
    service, actor, page, _ = setup_agent
    enable_snapshot(service)
    _start_assessment(database, actor, page)
    identifier = key()
    answer = service.answer(actor, ask(page, 'assessment hint'), identifier)
    saved = service.conversation(actor, page, answer['conversation_id'])['turns'][0]
    assert saved['status'] == 'completed'
    assert saved['response']['paragraphs'] == answer['paragraphs']
    assert service.request_status(actor, page, identifier)['turn']['response'] is not None


def test_old_answer_without_marker_is_hidden_only_during_assessment(setup_agent, database):
    service, actor, page, _ = setup_agent
    answer = service.answer(actor, ask(page), key())
    with database.session_factory.begin() as session:
        turn = session.get(AiInteraction, answer['turn_id'])
        turn.structured_output = {k: v for k, v in turn.structured_output.items()
                                  if k != 'assessment_limited'}
    _start_assessment(database, actor, page)
    saved = service.conversation(actor, page, answer['conversation_id'])['turns'][0]
    assert saved['status'] == 'assessment_restricted' and saved['response'] is None
    with database.session_factory.begin() as session:
        attempt = session.scalar(select(StageAttempt).where(StageAttempt.user_id == actor.user_id))
        attempt.completed_at = utc_now()
    restored = service.conversation(actor, page, answer['conversation_id'])['turns'][0]
    assert restored['response'] == answer


def test_history_limits_each_turn_by_its_own_binding(setup_agent, database):
    service, actor, page, _ = setup_agent
    answer = service.answer(actor, ask(page), key())
    revision_before = service.policy(actor, page)['visibility_revision']
    with database.session_factory.begin() as session:
        original = session.get(AiInteraction, answer['turn_id'])
        binding = CoursePathContentBinding(
            course_id=page.course_id, path_type='exam_408',
            content_version_id=original.content_version_id, status='active',
        )
        session.add(binding)
        session.flush()
        other = AiInteraction(
            user_id=original.user_id, course_id=original.course_id,
            content_version_id=original.content_version_id, course_path_binding_id=binding.id,
            path_type='exam_408', purpose=original.purpose, provider=original.provider,
            model_name=original.model_name, prompt_version=original.prompt_version,
            input_hash=original.input_hash, client_request_id=key(),
            request_fingerprint=original.request_fingerprint,
            structured_output=original.structured_output, processing_status='completed',
        )
        lesson = LearningSession(
            user_id=actor.user_id, course_id=page.course_id,
            content_version_id=original.content_version_id, course_path_binding_id=binding.id,
        )
        session.add_all([other, lesson])
        session.flush()
        session.add(StageAttempt(
            session_id=lesson.id, user_id=actor.user_id, course_id=page.course_id,
            content_version_id=original.content_version_id, course_path_binding_id=binding.id,
            path_type='exam_408', stage_source_id='STG-01-1', blueprint_source_id='TB-01-1',
            attempt_number=1, random_seed=1, question_source_ids=['Q-0001'],
        ))
        other_id = other.id
    turns = service.conversation(actor, page, answer['conversation_id'])['turns']
    by_id = {turn['id']: turn for turn in turns}
    assert by_id[answer['turn_id']]['response'] == answer
    assert by_id[other_id]['status'] == 'assessment_restricted'
    assert by_id[other_id]['response'] is None
    # The open page may be in a different binding from this historical turn.
    assert service.policy(actor, page)['visibility_revision'] != revision_before
    with database.session_factory.begin() as session:
        attempt = session.scalar(select(StageAttempt).where(StageAttempt.user_id == actor.user_id))
        attempt.completed_at = utc_now()
    turns = service.conversation(actor, page, answer['conversation_id'])['turns']
    assert all(turn['response'] is not None for turn in turns)
    assert service.policy(actor, page)['visibility_revision'] == revision_before


def test_legacy_mode_without_evidence_snapshot_does_not_claim_recoverable_excerpts(setup_agent):
    service, actor, page, _ = setup_agent
    request, identifier = ask(page), key()
    answer = service.answer(actor, request, identifier)
    assert not has_excerpts(answer)
    assert service.answer(actor, request, identifier) == answer
    history = service.conversation(actor, page, answer['conversation_id'])
    assert history['turns'][0]['response'] == answer


def test_old_answer_without_excerpt_marker_remains_readable_without_new_raw_sources(
    setup_agent, database
):
    service, actor, page, _ = setup_agent
    enable_snapshot(service)
    answer = service.answer(actor, ask(page, 'first question'), key())
    with database.session_factory.begin() as session:
        row = session.get(AiInteraction, answer['turn_id'])
        row.structured_output = {
            k: value
            for k, value in row.structured_output.items()
            if k != 'citation_excerpt_version'
        }
    saved = service.conversation(actor, page, answer['conversation_id'])['turns'][0]['response']
    assert saved['paragraphs'] == answer['paragraphs'] and not has_excerpts(saved)
