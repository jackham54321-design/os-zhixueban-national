"""Three original, self-contained lessons for the local student preview."""

import hashlib
import json

from os_agent_system.modules.content.models import (
    ContentVersion, Course, CoursePathContentBinding, Enrollment, KnowledgePoint, LayeredContent,
    LearningStage, LearningStageKnowledgePoint, Question, QuestionGovernance,
    QuestionKnowledgePoint, Role, StageBlueprint, TeachingContentBlock, User, UserRole,
)
from os_agent_system.modules.identity.auth import hash_password

EMAIL = "student@learning.invalid"
LESSONS = (
    (
        "内存管理", "分页地址转换", "从逻辑地址算出页号、页内偏移和物理地址",
        "把内存看成一本可拆页的书。程序眼中的第 2 页，可能装在物理内存的第 5 个页框里。"
        "页表记录页与页框的对应关系。页和页框都从 0 编号。",
        "页长 1024 字节，逻辑地址 2055。用 2055 除以 1024，商 2 是页号，余数 7 是偏移。"
        "查表得到页框 5 后，物理地址是 5 × 1024 + 7 = 5127。",
        "若只把这一页改放到页框 8，偏移会变吗？请先预测，再用助教的分页工具核对。",
        (
            ("页长 512 字节，逻辑地址 1027 的页内偏移是多少？", ("2", "3", "515"), "B",
             "1027 = 2 × 512 + 3，偏移取余数 3。"),
            ("页长 512 字节，页号 2 映射到页框 4，逻辑地址 1027 对应哪里？",
             ("2051", "1027", "2048"), "A", "偏移仍是 3，从页框起点 4 × 512 再向后数 3 字节。"),
        ),
    ),
    (
        "设备管理", "磁盘调度与方向", "区分 SCAN 的移动方向与 SSTF 的距离判断",
        "磁头在磁道间移动需要时间。最短寻道时间优先（SSTF）先选距离最近的请求，"
        "电梯调度（SCAN）沿当前方向依次服务，抵达边界后再掉头。",
        "磁头位于 50，队列只有 20 和 77。到 20 要移动 30，到 77 要移动 27。"
        "SSTF 先到 77。SCAN 若向较小磁道号移动，就先到 20。",
        "保持队列不变，只改变初始方向。哪一种算法的首个服务对象可能改变？",
        (
            ("磁头在 40，待访问 35、60，SCAN 正向较大磁道号移动，先服务谁？",
             ("35", "两者同时", "60"), "C", "SCAN 先沿当前方向找请求。60 在前方，35 在后方。"),
            ("磁头在 40，待访问 35、60，改用 SSTF，先服务谁？",
             ("35", "60", "需要初始方向"), "A", "35 距离为 5，60 距离为 20，前者更近。"),
        ),
    ),
    (
        "处理机管理", "非抢占式 CPU 调度", "按到达时间和运行时间计算进程等待时间",
        "先来先服务（FCFS）按到达顺序执行。非抢占式短作业优先（SJF）在 CPU 空闲时，"
        "从已就绪的进程中选运行时间最短的一个。选中的进程不会被后来者打断。",
        "甲在时刻 0 到达，需运行 5。乙在时刻 1 到达，需运行 2。"
        "时刻 0 只有甲就绪，两种算法都先运行甲。乙到时刻 5 才能开始，等待了 4。",
        "若乙也在时刻 0 到达，非抢占式 SJF 会如何选择？甲将等待多久？",
        (
            ("甲在时刻 0 到达，运行 6。乙在时刻 2 到达，运行 1。FCFS 下乙等待多久？",
             ("2", "4", "6"), "B", "乙在时刻 6 开始，减去到达时刻 2，等待 4。"),
            ("甲、乙同时到达且分别需运行 6 和 1，非抢占式 SJF 下甲等待多久？",
             ("6", "0", "1"), "C", "两个进程均已就绪，乙先执行 1 个时间单位，甲随后开始。"),
        ),
    ),
)


def seed(session, password):
    digest = hashlib.sha256(json.dumps(LESSONS).encode()).hexdigest()
    version = ContentVersion(
        label="本机三课", workbook_sha256=digest, assets_sha256=hashlib.sha256(b"").hexdigest(),
        source_workbook="local_course.py", source_assets="", status="published",
        validation_status="ready", validation_report={"synthetic": True},
    )
    student = User(email=EMAIL, display_name="体验学生", password_hash=hash_password(password))
    role = Role(code="student", name="学生")
    course = Course(code="OS-LOCAL", title="操作系统")
    session.add_all([version, student, role, course])
    session.flush()
    course.current_content_version_id = version.id
    session.add_all([
        CoursePathContentBinding(course_id=course.id, content_version_id=version.id,
                                 path_type="course_current", status="active"),
        Enrollment(user_id=student.id, course_id=course.id),
        UserRole(user_id=student.id, role_id=role.id, scope_type="course", scope_id=course.id),
    ])
    stages = []
    for i, (chapter, title, goal, intro, example, prompt, questions) in enumerate(LESSONS, 1):
        stage = LearningStage(
            content_version_id=version.id, source_id=f"STG-{i:02}-1", stage_order=i,
            chapter_order=i, chapter=chapter, section_title=title, difficulty_level="基础",
            objective=goal, pass_condition="答对 1 题", failure_action="回顾例题后再试",
            parameter_status="approved",
        )
        point = KnowledgePoint(
            content_version_id=version.id, source_id=f"KP-{i:02}-001", chapter_order=i,
            chapter=chapter, learning_unit=title, node_type="knowledge_point", name=title,
            learning_objective=goal, review_status="approved",
        )
        stages.append(stage.source_id)
        session.add_all([stage, point])
        session.flush()
        session.add_all([
            LearningStageKnowledgePoint(content_version_id=version.id, stage_id=stage.id,
                                        knowledge_point_id=point.id, position=1),
            StageBlueprint(content_version_id=version.id, source_id=f"TB-{i:02}-1",
                           stage_id=stage.id, question_count=1, pass_line=1,
                           retest_opportunities=1, available_question_count=len(questions),
                           parameter_status="approved"),
            LayeredContent(content_version_id=version.id, source_id=f"LC-{i:02}-001",
                           knowledge_point_id=point.id, beginner_explanation=intro,
                           reinforcement_explanation=example, guiding_questions=prompt,
                           review_status="approved"),
        ])
        for order, (kind, heading, text) in enumerate((
            ("paragraph", "先看规则", intro), ("example", "手算一遍", example),
            ("summary", "换个条件试试", prompt),
        ), 1):
            session.add(TeachingContentBlock(
                content_version_id=version.id, source_id=f"BLOCK-{i}-{order}",
                knowledge_point_id=point.id, block_order=order, block_type=kind, title=heading,
                text=text, source_reference="本机三课", review_status="approved",
            ))
        for n, (question, choices, answer, explanation) in enumerate(questions, 1):
            item = Question(
                content_version_id=version.id, source_id=f"Q-{i:02}{n:02}",
                source_type="original", chapter=chapter, learning_unit=title,
                question_type="single_choice", prompt=question, options=dict(zip("ABC", choices)),
                standard_answer=answer, explanation=explanation, review_status="approved",
            )
            session.add(item)
            session.flush()
            session.add_all([
                QuestionKnowledgePoint(question_id=item.id, knowledge_point_id=point.id,
                                       is_primary=True, weight=1),
                QuestionGovernance(content_version_id=version.id, question_id=item.id,
                                   standardized_type="single_choice", auto_score_eligibility="eligible",
                                   source_governance_status="approved", default_pool_eligible=True),
            ])
    return student.id, stages
