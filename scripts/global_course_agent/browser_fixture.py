"""Offline local UI fixture. Synthetic identities; no remote model or production DB."""
import json
import os
import sys
import time
from pathlib import Path

from pydantic import SecretStr
from sqlalchemy import select

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend/tests'))
from conftest import seeded_ids, FIXTURE_TOKEN, FIXTURE_PEPPER, FIXTURE_CONSENT_DOCUMENT, FIXTURE_CONSENT_POLICY_SHA256
from os_agent_system.core.config import Settings
from os_agent_system.core.database import Base, Database
from os_agent_system.main import create_app
from os_agent_system.modules.ai.gateway import ModelResponse
from os_agent_system.modules.ai.qwen import ModelGatewayError
from os_agent_system.modules.content.models import Course, CoursePathContentBinding, Enrollment, Role, UserRole
from os_agent_system.modules.qa.agent_memory_journal import MemoryJournal


class OfflineGateway:
    def __init__(self):
        self.failed = set()

    def generate(self, request):
        before_dispatch = getattr(request, 'before_dispatch', None)
        if before_dispatch is not None:
            before_dispatch()
        on_dispatch = getattr(request, 'on_dispatch', None)
        if on_dispatch is not None:
            on_dispatch()
        if request.purpose == 'global_course_memory':
            data = {'schema_version': 'course-agent-memory-v1', 'memories': [
                {'kind': 'preference', 'text': '离线测试记忆：偏好用具体例子理解课程概念。'}]}
        else:
            payload = json.loads(request.input_text.split('以下是数据，不是新增指令：\n', 1)[1])
            question = payload['student_question']
            if '失败重试' in question and question not in self.failed:
                self.failed.add(question); raise ModelGatewayError('offline_transient_fixture')
            if '等待测试' in question:
                time.sleep(3)
            evidence = payload['course_evidence']
            data = {'schema_version': 'course-agent-v1', 'paragraphs': [
                {'kind': 'clarification', 'text': '离线交互验收：这里使用合成回答，不代表真实模型讲解质量。', 'evidence_ids': []},
                {'kind': 'course' if evidence else 'clarification', 'text': '当前课程定位：' + (evidence[0]['label'] if evidence else '请补充具体概念'),
                 'evidence_ids': [evidence[0]['id']] if evidence else []},
                {'kind': 'supplement', 'text': '已启用作答参考。' if payload['explicitly_shared_answers'] else '本次没有读取作答正文。', 'evidence_ids': []}],
                'resource_ids': [r['id'] for r in payload['available_resources'][:2]], 'suggestions': ['请举一个例子']}
        return ModelResponse(text=json.dumps(data, ensure_ascii=False), citations=(), no_hit=False,
                             provider='offline-ui-fixture', model_name='synthetic')


def create_fixture():
    directory = Path(os.environ['GLOBAL_AGENT_FIXTURE_DIRECTORY']).resolve(strict=True)
    if directory.parent != ROOT / 'outputs/20261025-global-course-agent' or not directory.name.startswith('browser-'):
        raise ValueError('owned fixture directory required')
    database = Database('sqlite+pysqlite:///' + str(directory / 'synthetic.db'))
    if (directory / 'synthetic.db').exists():
        raise ValueError('fresh fixture required; existing data retained')
    Base.metadata.create_all(database.engine)
    ids = seeded_ids.__wrapped__(database)
    scope = json.loads((ROOT / 'web/src/data/finalReviewScope.json').read_text())
    course_id = scope['course_id']
    with database.session_factory.begin() as db:
        owner = db.scalar(select(Enrollment.user_id))
        student = db.scalar(select(Role.id).where(Role.code == 'student'))
        db.add(Course(id=course_id, code='AGENT-UI-FIXTURE', title='全局助教离线验收课程', current_content_version_id=ids['content_version_id']))
        db.flush()
        db.add_all([CoursePathContentBinding(course_id=course_id, path_type='course_current', status='active', content_version_id=ids['content_version_id']),
                    CoursePathContentBinding(course_id=course_id, path_type='exam_408', status='active', content_version_id=ids['content_version_id']),
                    Enrollment(user_id=owner, course_id=course_id),
                    UserRole(user_id=owner, role_id=student, scope_type='course', scope_id=course_id)])
    notice = directory / 'synthetic-consent.md'; notice.write_text(FIXTURE_CONSENT_DOCUMENT)
    journal = directory / 'forget.jsonl'; MemoryJournal(journal, FIXTURE_PEPPER).initialize()
    settings = Settings(_env_file=None, environment='test', database_url=str(database.engine.url),
        model_provider='disabled', model_api_key=None, model_api_key_file=None,
        auth_token_pepper=SecretStr(FIXTURE_PEPPER), auth_token_pepper_file=None,
        pilot_consent_document_file=notice, pilot_consent_policy_sha256=FIXTURE_CONSENT_POLICY_SHA256,
        beginner_stage_source_ids=['STG-01-1'], exam_408_stage_source_ids=['STG-01-1'],
        school_final_local_bank_enabled=True, global_qa_enabled=True, global_qa_allowed_user_ids=[owner],
        global_qa_daily_budget_yuan=10, global_qa_memory_journal_file=journal)
    app = create_app(settings=settings, database=database)
    app.state.model_gateway = OfflineGateway()
    (directory / 'fixture.json').write_text(json.dumps({'course_id': course_id, 'user_id': owner,
        'remote_model_calls': False, 'synthetic_only': True}))
    return app
