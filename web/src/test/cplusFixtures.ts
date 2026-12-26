// Isolated browser fixtures. This module is imported by cplus-check.html only.
import curriculum from "../../../scripts/beginner_full_path/data/curriculum.json";
import lessons from "../content/courseV2.generated.json";
import examData from "./preview-fixtures/exam408.json";
import finalScope from "../data/finalReviewScope.json";
import { courseFixture, knowledgePointFixture, stageRoadmapFixture } from "./fixtures";
import type { CheckpointAttempt, CheckpointResult, ExamTrainingAttempt, ExamTrainingQuestion, PastExamQuestion, StageAttemptDetail, TeachingContentBlock } from "../api";

export const fixtureCourseId = "course-1";
const sampleClasses = [
  { code:"示例一班", names:["林知夏","许舟","陈一鸣","叶晨","唐言","苏小禾"] },
  { code:"示例二班", names:["陆远","方宁","徐星","顾然"] }
];
function classSample(index:number) {
  const topics = ["进程与线程","处理机调度","死锁处理","分页地址转换","页面置换","文件系统","输入输出","存储层次"].map((title,i)=>({id:"unit-"+i,title}));
  const students = sampleClasses[index]!.names.map((full_name,i) => {
    const [passed,marked,answers] = [[12,6,19],[6,4,10],[18,3,8],[0,0,0],[9,5,14],[4,1,3]][(i+index*2)%6]!;
    return {
      student_reference:"synthetic-"+index+"-"+i, student_number:"S"+(index+1)+"0"+(i+1), full_name,
      beginner: answers ? {total_stages:21,practice_started_stages:passed+2,assessed_stages:passed+1,passed_stages:passed,has_saved_reading_position:true} : null,
      summary:{ completed_topic_ids:topics.slice(0,marked).map(t=>t.id),topic_total:topics.length,answered_questions:answers,
        checked_questions:Math.floor(answers*.75),has_topic_records:marked>0,has_saved_practice:answers>0,
        has_older_bank_records:i===2,has_unreadable_records:false,last_activity_at:null }
    };
  });
  return {students,topics,topic_total:topics.length,question_total:24,visible_total:students.length,registered_total:students.length};
}
export const fixtureVersion = "cplus-local-fixture-v1";
export const fixturePointUrl = "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1";
const now = "2026-10-14T12:00:00Z";
const chapters = curriculum.chapters.map(chapter => ({ chapter_order: chapter.chapter_order, chapter: chapter.title, stage_source_ids: curriculum.stages.filter(stage => stage.chapter_order === chapter.chapter_order).map(stage => stage.stage_id), knowledge_point_count: chapter.lesson_anchor_ids.length }));
const stages = curriculum.stages.map((stage, index) => ({ ...courseFixture.stages[0]!, source_id: stage.stage_id, stage_order: index + 1, chapter_order: stage.chapter_order, chapter: chapters[stage.chapter_order - 1]!.chapter, objective: curriculum.lessons.filter(lesson => lesson.stage_id === stage.stage_id).map(lesson => lesson.title).join("、"), question_count: stage.first_test_size }));
const course = { ...courseFixture, course_code: "LOCAL-UI", course_title: "操作系统", content_version_id: fixtureVersion, content_version_label: "本地界面验收版", available_paths: ["beginner", "final_review", "exam_408"], teacher_review_status: "pending", chapters, stages,
  continue_target: { path_type: "beginner", stage_source_id: "STG-01-1", knowledge_point_source_id: "KP-01-001", url: fixturePointUrl },
  next_action: { kind: "continue", title: "接着理解操作系统的角色", reason: "继续上次的阅读与课内练习", target_url: fixturePointUrl } };
const exam = { ...examData, course_id: fixtureCourseId, course_title: "操作系统", content_version_id: fixtureVersion, course_path_binding_id: "local-ui-binding", content_version_label: "本地408界面验收版", access_mode: "public", teacher_review_status: "pending", prompt_family: "exam-408-isolated-v1", algorithm_version: "exam-408-v1" };
const exampleOptions = { A: "直接操作所有硬件", B: "协调程序使用有限资源", C: "替代所有应用程序", D: "只负责显示桌面" };
const localQuestionCard: PastExamQuestion = { source_id: "LOCAL-UI-CARD", year: 2026, exam_question_number: 1, question_type: "single_choice", provenance_kind: "supplied_documents", prompt: "【本地原创界面夹具，不是真题】多个应用需要硬件资源时，应由谁协调？", options: exampleOptions, standard_answer: "B", capability_tags: ["仅界面验收"], question_sha256: "local-ui-fixture-not-source-verification", verification_sources: [], version_note: "此卡仅验证题目组件，不是真题或来源核验结论。", original_explanation: { answer_logic: "操作系统协调程序使用资源。", decision_rule: "区分应用职责与系统机制。", option_analysis: { A: "忽略访问保护。", B: "这是资源管理的作用。", C: "应用仍完成具体任务。", D: "系统还管理计算与存储。" } } };
exam.stages = exam.stages.map(stage => ({ ...stage, points: stage.points.map(point => {
  const url = new URL(point.target_url, "https://local-ui.invalid"); url.searchParams.set("courseId", fixtureCourseId);
  return { ...point, target_url: url.pathname + url.search + url.hash };
}) }));

function block(id: string, order: number, kind: TeachingContentBlock["block_type"], title: string | null, text: string | null, payload: TeachingContentBlock["payload"] = null): TeachingContentBlock {
  return { source_id: id, block_order: order, block_type: kind, title, text, payload, asset_source_id: null, asset_url: null, source_reference: "本站原创内容 · 本地界面验收夹具" };
}

function pointFor(id: string, stageId: string, pathType: string) {
  const lesson = lessons.lessons.find(item => item.point_id === id) ?? lessons.lessons[0]!;
  const isScheduling = id === "OS408-SC-KP-02";
  const sourceLesson = isScheduling ? lessons.lessons[12]! : lesson;
  const checkpoint = { kind: "checkpoint", assessment_mode: "formative_not_graded", practice_role: "transfer", interaction_type: "single_choice", prompt: "多个应用同时需要硬件资源时，操作系统的主要作用是什么？", options: exampleOptions, answer_key: "B", reference_answer: "B", explanation: "操作系统管理有限资源，为程序提供受控的使用方式。", option_analysis: { A: "应用不能任意直接控制硬件。", B: "协调有限资源是关键。", C: "应用仍然承担各自的业务。", D: "图形桌面只是部分交互方式。" }, hints: ["先想多个程序是否可以任意独占硬件。", "区分资源管理与应用本身的功能。"], remediation: "回看本课对资源协调的解释。" };
  const blocks: TeachingContentBlock[] = [
    block("local-lead", 1, "definition", "先抓住一个判断", sourceLesson.lead),
    ...sourceLesson.paragraphs.map((text, index) => block(`local-paragraph-${index}`, index + 2, "paragraph", null, text)),
    block("local-boundary", 8, "warning", "判断条件", sourceLesson.boundary),
    block("local-example", 9, "example", "走一遍例题", sourceLesson.worked.problem, { ...sourceLesson.worked, conclusion: sourceLesson.worked.answer }),
    block("local-checkpoint", 10, "example", "换一道题，自己判断", null, checkpoint)
  ];
  if (sourceLesson.table) blocks.splice(2, 0, block("local-table", 2.5, "table", "情境中的已知条件", null, sourceLesson.table));
  return { ...knowledgePointFixture, source_id: id, stage_source_id: stageId, course_id: fixtureCourseId, content_version_id: fixtureVersion, course_path_binding_id: "local-ui-binding", content_version_label: "本地界面验收版", name: pathType === "exam_408" ? sourceLesson.title : "操作系统的角色", chapter: pathType === "exam_408" ? "CPU调度与上下文切换" : "操作系统引论", learning_unit: "理解机制", learning_objective: "解释一个机制，并用一道新题验证自己的理解。", mastery_requirement: "能说明判断依据，而不仅给出结论。", teaching_scope: "full_operating_system_course", teacher_review_status: "pending", teaching_blocks: blocks, prerequisites: [{ source_id: "KP-PRE", stage_source_id: "STG-01-1", name: "程序与硬件", explanation: "程序由指令组成，需要CPU执行，并通过操作系统受控地使用硬件资源。" }], learning_order: { required_predecessors: [{ source_id: "KP-PRE", name: "程序与硬件" }], recommended_predecessor: null }, next_point: null, next_lesson: null };
}

type PreviewLesson = {
  anchor_id?:string; point_id?:string; title:string; objective:string;
  blocks:Array<{type:TeachingContentBlock["block_type"];title?:string;text?:string;payload?:Record<string,unknown>}>;
};
// Read chapter files only when their routes are opened in the local preview.
// The six initial lessons live in the separate process/thread collection.
const chapterFiles = import.meta.glob<{lessons:PreviewLesson[]} | PreviewLesson[]>([
  "../../../scripts/beginner_full_path/data/lessons/ch*.json",
  "../../../scripts/beginner_process_threads/data/lessons.json"
], {import:"default"});
async function beginnerPreview(id:string,stageId:string) {
  const item=curriculum.lessons.find(l=>l.anchor_id===id && l.stage_id===stageId);
  if (!item) return;
  const file=curriculum.pilot_lesson_ids.includes(id)
    ? "../../../scripts/beginner_process_threads/data/lessons.json"
    : `../../../scripts/beginner_full_path/data/lessons/ch${String(item.chapter_order).padStart(2,"0")}.json`;
  const data=await chapterFiles[file]?.();
  const lesson=(Array.isArray(data)?data:data?.lessons)?.find(l=>(l.anchor_id??l.point_id)===id);
  if (!lesson) return;
  const blocks=lesson.blocks.map((b,i)=>{
    const key=`local-${id}-${i+1}`;
    // Use the authored description when the protected image service is absent.
    if (b.type==="image") return block(key,i+1,"paragraph","图示说明",String(b.payload?.alt_text??b.payload?.caption??""));
    return block(key,i+1,b.type,b.title??null,b.text??null,b.payload??null);
  });
  return {name:lesson.title, chapter:chapters[item.chapter_order-1]!.chapter, learning_objective:lesson.objective,
    teaching_blocks:blocks,prerequisites:[],learning_order:{required_predecessors:[],recommended_predecessor:null}};
}

const review = { course_id: fixtureCourseId, course_title: "操作系统", content_version_label: "本地界面验收版", content_version_is_current: true, knowledge_point_source_id: "KP-01-001", title: "复习 操作系统的角色", due_at: now, interval_days: 1, target_url: fixturePointUrl, unavailable_reason_code: null };
const teacherCourse = { course_id: fixtureCourseId, course_code: "LOCAL-UI", course_title: "操作系统", current_content_version_label: "本地界面验收版", pending_mastery_inheritance_reviews: 0 };
const versionDifference = { review_key: "local-version-difference", course_id: fixtureCourseId, source_content_version_id: "local-prior-version", source_content_version_label: "本地旧版", target_content_version_id: fixtureVersion, target_content_version_label: "本地界面验收版", source_knowledge_point_source_id: "KP-01-001", target_knowledge_point_source_id: "KP-01-001", target_knowledge_point_name: "操作系统的角色", reason_code: "mapping_requires_review", rule_version: "local-ui-only", affected_learner_count: 0 };
const gradingReview = { question_attempt_id: "local-grading-review", course_id: fixtureCourseId, stage_attempt_id: "local-stage-attempt", content_version_id: fixtureVersion, stage_source_id: "STG-01-1", question_source_id: "LOCAL-Q2", prompt: "请说明受控访问硬件的作用。", response: "避免多个程序相互干扰，并协调有限资源。", rubric_points: [{ point: "资源协调", max_score: .5 }, { point: "隔离与保护", max_score: .5 }], provisional_score: .5, feedback_codes: ["needs_teacher_review"], scoring_version: "local-ui-only" };
const studentRechecks = [{ course_id: fixtureCourseId, course_title: "操作系统", content_version_label: "本地界面验收版", knowledge_point_name: "操作系统的角色", due_at: "2026-10-16T12:00:00Z", status: "assigned", target_url: fixturePointUrl, cancellation_reason_code: null }, { course_id: fixtureCourseId, course_title: "操作系统", content_version_label: "本地旧版", knowledge_point_name: "程序与硬件", due_at: now, status: "cancelled", target_url: null, cancellation_reason_code: "target_version_not_current" }];
const initialAttempt: StageAttemptDetail = { stage_attempt_id: "local-stage-attempt", stage_source_id: "STG-01-1", blueprint_source_id: "local-blueprint", content_version_id: fixtureVersion, content_version_label: "本地界面验收版", content_version_is_current: true, attempt_number: 1, question_count: 2, score: null, core_score: null, passed: null, weak_knowledge_point_source_ids: [], completed_at: null, questions: [
  { source_id: "LOCAL-Q1", question_type: "单选题", difficulty: "基础", prompt: "操作系统怎样帮助多个程序使用有限资源？", options: exampleOptions, response: null, review_status: "not_submitted", score: null, correct: null, assets: [] },
  { source_id: "LOCAL-Q2", question_type: "简答题", difficulty: "理解", prompt: "请用自己的话解释为什么应用程序需要受控地访问硬件。", options: null, response: null, review_status: "not_submitted", score: null, correct: null, assets: [] }
] };

export function createCplusFixtures(role: string, scene: string, environment: {
  assistantExample?: boolean;
  fetch: typeof fetch; origin: string; pathname: string; storage: Pick<Storage, "getItem" | "setItem">;
}) {
  const originalFetch = environment.fetch;
  let roles = role === "multi" ? ["student", "teacher", "admin"] : role === "guest" ? [] : [role];
  const checkpoints = new Map<string, CheckpointResult>();
  const attempt = structuredClone(initialAttempt);
  const routeStage = decodeURIComponent(environment.pathname.match(/\/learn\/practice\/([^/]+)/)?.[1] ?? "STG-01-1");
  attempt.stage_source_id = routeStage;
  const trainingQuestion: ExamTrainingQuestion = { source_id: "LOCAL-ORIGINAL-Q", year: 2026, number: 1, question_type: "single_choice", topic: "资源管理", prompt: "本地界面验收原创题：多个程序同时需要硬件时，应如何协调？", options: exampleOptions, parts: [], figures: [], answer_status: "verified" };
  const training: ExamTrainingAttempt = { id: "local-training", course_id: fixtureCourseId, content_version_id: fixtureVersion, mode: "year", year: 2026, topic: null, revision: 0, status: "draft", questions: [trainingQuestion], drafts: [], submissions: [] };
  // Emulate server persistence across reloads; kept separate from UI preferences.
  const fixtureStateKey = `cplus-fixture-data:${scene==="sample" ? "sample:" : ""}${role}:${fixtureVersion}${routeStage === "STG-01-1" ? "" : `:${routeStage}`}`;
  try {
    const saved = JSON.parse(environment.storage.getItem(fixtureStateKey) ?? "null");
    if (saved?.attempt?.stage_attempt_id === attempt.stage_attempt_id) Object.assign(attempt, saved.attempt);
    if (saved?.training?.id === training.id) Object.assign(training, saved.training);
    if (Array.isArray(saved?.checkpoints)) for (const [key, value] of saved.checkpoints) checkpoints.set(key, value);
  } catch { /* Optional fixture storage must not block rendering. */ }
  const persistFixture = () => {
    try { environment.storage.setItem(fixtureStateKey, JSON.stringify({ attempt, training, checkpoints: [...checkpoints] })); }
    catch { /* The production app still handles its own draft failures. */ }
  };
  const requests: Array<{ path: string; method: string; handled: boolean }> = [];
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  const failure = (status: number, code: string) => json({ detail: { code } }, status);
  const fixtureFetch: typeof fetch = async (input, init) => {
    const url = new URL(input instanceof Request ? input.url : String(input), environment.origin);
    if (url.origin !== environment.origin) throw new Error("Local UI fixture forbids external requests");
    if (!url.pathname.startsWith("/api/") && !url.pathname.startsWith("/health/")) return originalFetch(input, init);
    const path = url.pathname, method = init?.method ?? "GET";
    const request = { path, method, handled: true }; requests.push(request);
    const body = typeof init?.body === "string" ? JSON.parse(init.body) as Record<string, unknown> : {};
    if (path === "/api/v1/auth/session") {
      if (scene === "session-error") return failure(503, "temporary_unavailable");
      if (scene === "session-loading") return new Promise<Response>(() => undefined);
      return scene === "expired" ? failure(401, "invalid_access_token") : json({ user_id: scene==="sample" ? `sample-${role}` : `local-ui-${role}`, email: "interface@example.invalid", roles });
    }
    if (path === "/api/v1/auth/login") { roles = ["student"]; return json({ user_id: "local-ui-student", email: "interface@example.invalid", roles, access_token: "local-ui-fixture-student", expires_at: "2099-01-01T00:00:00Z" }); }
    if (path === "/api/v1/auth/logout") return new Response(null, { status: 204 });
    if (path === "/api/v1/auth/password-reset/send-code") return new Response(null, { status: 204 });
    if (path.startsWith("/api/v1/auth/")) return failure(422, "local_ui_no_account_changes");
    if (path.startsWith("/health/")) return json({ status: path.endsWith("ready") ? "ready" : "ok", version: "local-ui-fixture" });
    if (path === "/api/v1/system/capabilities") return json({ content: { workbook_configured: true, workbook_exists: true, assets_configured: true, assets_exist: true }, runtime: { database_kind: "isolated UI fixture", model_provider: "fixture-no-provider", model_ready: false, security_ready: true } });
    if (path === "/api/v1/pilot/policy") return json({ consent_version: "local-ui-notice", policy_sha256: "local-ui-only", document: "本地界面验收说明：此页面只有隔离测试数据，不连接生产，不发送邮件，不调用收费模型。" });
    if (path === "/api/v1/pilot/status") return json({ roles, current_consent_granted: scene !== "consent", latest_consent_decision: scene === "consent" ? null : "granted", deletion_request_status: null });
    if (scene === "loading" && (path.startsWith("/api/v1/learning/") || path.startsWith("/api/v1/teacher/"))) return new Promise<Response>(() => undefined);
    if (scene === "error" && (path.startsWith("/api/v1/learning/") || path.startsWith("/api/v1/teacher/"))) return failure(503, "temporary_unavailable");
    if (scene === "forbidden" && path.startsWith("/api/v1/learning/")) return failure(403, "active_enrollment_required");
    if (scene === "forbidden" && path.startsWith("/api/v1/teacher/")) return failure(403, "role_scope_required");
    if (scene === "save-error" && method !== "GET" && (path.endsWith("/position") || path.endsWith("/checkpoint-attempts") || path.endsWith("/draft") || /\/sessions\/[^/]+\/attempts$/.test(path))) return failure(503, "temporary_unavailable");
    // Preview only. Three synthetic questions exercise all layouts without
    // serving the school bank or persisting answers to a real account.
    if (scene === "sample" && path.startsWith("/api/v1/learning/school-final-bank")) {
      if (!roles.includes("student")) return failure(403,"role_scope_forbidden");
      const course = String(body.course_id ?? url.searchParams.get("course_id") ?? "");
      const meta = {course_id:course,bank_id:"local-example",bank_sha256:"preview-only",algorithm_version:"sample",formal_grading:false};
      const topic = "linking-modes";
      const counts = {foundation:1,writing:1,problem:1};
      const chapter = "程序的装入与链接";
      if (path.endsWith("/school-final-bank")) return json({...meta,question_count:3,counts,sources:[],
        chapters:[{chapter,chapter_order:1,counts}],topics:[{id:topic,title:"三种链接",counts,path:""}]});
      if (path.endsWith("/select")) {
        const kind = body.mode === "foundation" ? "choice" : body.mode === "writing" ? "written" : "problem";
        const choice = kind === "choice";
        const question = {id:"sample-"+kind,chapter,kind,topic_ids:[topic],chapter_order:1,
          prompt:{text:choice ? "链接已经完成，程序是否一定已经装入内存？" : kind === "written"
            ? "用自己的话解释链接和装入的区别。" : "主程序调用两个模块。按表中的大小，计算三个模块全部装入后的总空间。",
            parts:[],tables:kind === "problem" ? [{caption:"模块占用空间",headers:["模块","主程序","模块 B","模块 C"],rows:[["大小（KB）","12","8","4"]]}] : []},
          options:choice ? [{id:"A",label:"一定已装入",feedback:"链接只确定模块关系。"},{id:"B",label:"不一定",feedback:"链接和装入是两个步骤。"}] : [],
          answer:choice ? "B" : kind==="problem" ? "24 KB" : "链接解决引用关系，装入将程序放入内存。",
          grading_mode:choice?"objective":"self_check",explanation:kind==="problem" ? "12 + 8 + 4 = 24 KB。" : "静态链接可以在装入前完成。",
          steps:[],sources:[{source_id:"本地示例",locator:"模拟练习"}],reviews:[]};
        return json({...meta,mode:body.mode,random_seed:body.random_seed,available:1,questions:[question]});
      }
      if (path.endsWith("/progress")) {
        const scope = {course_id:course,topic_id:String(body.topic_id ?? url.searchParams.get("topic_id") ?? ""),
          practice_mode:String(body.practice_mode ?? url.searchParams.get("practice_mode") ?? "default")};
        const key="cplus-fixture-school:"+role+":"+JSON.stringify(scope);
        const initial={...meta,...scope,user_id:"sample-"+role,revision:0,snapshot:null,saved_at:null};
        try {
          const stored=environment.storage.getItem(key);
          const previous=stored ? JSON.parse(stored) : initial;
          if (method==="GET") return json(previous);
          if (method!=="PUT") return failure(405,"method_not_allowed");
          if (body.expected_revision!==previous.revision) return failure(409,"revision_conflict");
          const updated={...initial,revision:previous.revision+1,snapshot:body.snapshot,saved_at:now};
          environment.storage.setItem(key,JSON.stringify(updated));
          return json(updated);
        } catch { return failure(503,"local_preview_storage_unavailable"); }
      }
    }
    // The shell needs a course and context even with no live model. This
    // transport is excluded from the application entry point.
    if (path === "/api/v1/learning/global-qa/courses") return json({ items: [{ id: fixtureCourseId, title: course.course_title }] });
    if (path === "/api/v1/learning/global-qa/tools/coach" && environment.origin === "http://127.0.0.1:4391") {
      if (method !== "POST" || !roles.includes("student") || (body.page as {formal_assessment?:boolean})?.formal_assessment)
        return failure(403,"global_qa_assessment_hints_only");
      return originalFetch("/__local_coach",{ method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify(body.task),signal:init?.signal });
    }
    if (path === "/api/v1/learning/global-qa/context") return json({
      enabled: true, consented: environment.assistantExample === true, notice: "本机界面测试不调用模型。", notice_version: fixtureVersion,
      notice_sha256: "a".repeat(64), visibility_revision: "b".repeat(64), tools_available: false,
      coach_available: environment.origin === "http://127.0.0.1:4391" && roles.includes("student") &&
        (body.page as {path_type?:string})?.path_type==="beginner",
      content_version_id: fixtureVersion, binding_id: "local-ui-binding", version_label: course.content_version_label
    });
    if (environment.assistantExample && path === "/api/v1/learning/global-qa/ask") {
      const page=body.page as {path_type?:string;point_source_id?:string};
      await new Promise(resolve=>setTimeout(resolve,1500));
      const example=page.point_source_id==="KP-01-001" && body.message==="请用一个具体例子解释当前知识点。";
      return json({
        conversation_id:"offline-example", turn_id:crypto.randomUUID(),
        paragraphs:[{ kind:example?"supplement":"clarification", evidence_ids:[], text:example
          ? "【离线示例】只有一个 CPU 核心时，音乐播放器和下载程序也能轮流执行。下载程序等待网络数据时，操作系统可以让播放器使用 CPU。"
          : "这是离线动效示例。请在「操作系统的角色」一课使用「先用例子讲一遍」体验预写回答。" }],
        citations:[],resources:[],suggestions:[],memory_status:"not_requested",path_type:page.path_type,
        content_version_id:fixtureVersion,binding_id:"local-ui-binding"
      });
    }
    if (path.startsWith("/api/v1/learning/global-qa/")) return failure(503, "global_qa_provider_not_configured");
    if (path === "/api/v1/teacher/final-progress") {
      const cohort = url.searchParams.get("cohort_code") ?? "示例一班";
      const cohorts = sampleClasses.map(c=>c.code);
      if (!roles.includes("teacher") || !cohorts.includes(cohort)) return failure(403, "teacher_progress_cohort_scope_required");
      if (scene==="sample") return json({course_id:fixtureCourseId,cohort_code:cohort,cohorts,offset:0,limit:20,...classSample(cohorts.indexOf(cohort))});
      return json({
        course_id: fixtureCourseId, cohort_code: cohort, cohorts, students: [],
        registered_total: 0, visible_total: 0, offset: 0, limit: 20, topic_total: 0, question_total: 0, topics: []
      });
    }
    if (path === "/api/v1/learning/overview" && scene==="sample" && environment.pathname==="/learn/final") {
      return json([course, {...course, course_id:finalScope.course_id, content_version_id:finalScope.content_version_id,
        course_title:"本校期末示例课程",continue_target:null,next_action:null}]);
    }
    if (path === "/api/v1/learning/overview" && scene==="sample") return json([{
      ...course, stages:stages.map((s,i)=>({...s,latest_passed:i<3?true:null,attempts_used:i<3?1:0}))
    }]);
    if (path === "/api/v1/learning/overview") return json(scene === "empty" ? [] : [course]);
    if (path === "/api/v1/learning/review-schedules") return json({ items: scene === "empty" ? [] : [review], algorithm_version: "review-ladder-v1" });
    if (path === "/api/v1/learning/recheck-assignments") return json(scene === "empty" ? [] : studentRechecks);
    if (/\/stages\/[^/]+\/roadmap$/.test(path)) {
      const stageId = decodeURIComponent(path.split("/").at(-2)!);
      const items = curriculum.lessons.filter(lesson => lesson.stage_id === stageId);
      const stage = stages.find(item => item.source_id === stageId) ?? stages[0]!;
      return json({ ...stageRoadmapFixture, stage, content_version_id: fixtureVersion, course_path_binding_id: "local-ui-binding", ordered_source_ids: items.map(item => item.anchor_id), segments: [{ key: "local-ui", title: stage.chapter, points: items.map((item, index) => ({ source_id: item.anchor_id, name: item.title, learning_unit: stage.chapter, position: index + 1, learning_state: "not_started" })) }] });
    }
    if (/\/knowledge-points\/[^/]+$/.test(path)) {
      const point = pointFor(decodeURIComponent(path.split("/").at(-1)!), url.searchParams.get("stage_source_id") ?? "STG-01-1", url.searchParams.get("path_type") ?? "beginner");
      const scopedPoint = { ...point, past_exam_questions: url.searchParams.get("path_type") === "exam_408" ? [localQuestionCard] : [] };
      if (scene==="sample") {
        const stage=exam.stages.find(s=>s.points.some(p=>p.source_id===point.source_id));
        if (stage) return json({...scopedPoint,chapter:stage.chapter,learning_objective:stage.objective,
          learning_order:{required_predecessors:[],recommended_predecessor:null},prerequisites:[]});
        const reading=await beginnerPreview(point.source_id, point.stage_source_id);
        if (reading) return json({...scopedPoint,...reading});
      }
      return json(scene === "review" ? { ...scopedPoint, access_mode: "teacher_review_online", review_course_questions: [{ source_id: "LOCAL-REVIEW-Q", source_type: "本地界面验收原创题", question_type: "简答题", prompt: "本地测试：解释资源协调的作用。", options: {}, standard_answer: "协调有限资源并保护访问边界。", explanation: "只供界面验收，不代表内容已审核。" }] } : scopedPoint);
    }
    if (path === "/api/v1/learning/position") return json({ path_id: "local-path", event_id: "local-position", ...body, target_url: fixturePointUrl, algorithm_version: "local-ui-only" });
    if (path === "/api/v1/learning/checkpoint-progress") {
      const scope = `${url.searchParams.get("path_type")}:${url.searchParams.get("knowledge_point_source_id")}:`;
      const attempts = [...checkpoints].filter(([key]) => key.startsWith(scope)).map(([, value]) => value);
      return json({ attempts, completed_count: attempts.length, independent_transfer_count: attempts.filter(item => item.independent).length, delayed_review_count: 0, review_available_at: null });
    }
    if (path === "/api/v1/learning/checkpoint-attempts") {
      const answer = body as unknown as CheckpointAttempt;
      const result = { ...answer, event_id: answer.client_event_id, correct: answer.selected === "B", independent: answer.selected === "B" && !answer.hints_used && !answer.explanation_viewed, delayed_review_passed: false, practice_role: "transfer", submitted_at: now };
      checkpoints.set(`${answer.path_type}:${answer.knowledge_point_source_id}:${answer.block_source_id}`, result); persistFixture(); return json(result);
    }
    if (scene==="sample" && path === "/api/v1/learning/wrong-book") {
      const base = {path_type:"beginner",question_type:"单选题",content_version_label:"示例课",content_version_is_current:true,
        status:"open",chapter:"操作系统引论",knowledge_point_source_ids:["KP-01-001"],knowledge_point_names:["操作系统的角色"],target_url:fixturePointUrl};
      return json({course_id:fixtureCourseId,items:[
        {...base,entry_id:"sample-one",question_source_id:"LOCAL-Q1",prompt:"多个应用怎样共享有限的硬件资源？",options:exampleOptions,response:"A",standard_answer:"B",
          explanation:"操作系统管理有限资源，为程序提供受控的使用方式。",error_count:2,last_error_reason:"混淆了硬件与应用的职责"},
        {...base,entry_id:"sample-two",question_source_id:"LOCAL-Q2",question_type:"简答题",prompt:"请用自己的话解释为什么应用程序需要受控地访问硬件。",options:null,
          response:"为了更快。",standard_answer:"避免多个程序相互干扰，并协调有限资源。",explanation:"回看操作系统对共享资源的管理。",error_count:1,last_error_reason:"遗漏资源保护"}
      ]});
    }
    if (path === "/api/v1/learning/exam-408") return json(exam);
    if (path === "/api/v1/learning/final-review") return json({ course_id: fixtureCourseId, course_title: "操作系统", content_version_id: fixtureVersion, content_version_label: "本地界面验收版", diagnosis: { status: "needs_diagnosis", required_stage_count: 8, completed_stage_count: 0 }, anchors: chapters.map((chapter, index) => ({ stage_source_id: chapter.stage_source_ids[0], stage_order: index + 1, chapter: chapter.chapter, objective: "检验本章的关键机制", status: "not_started", latest_score: null })), practice_chapters: chapters.map(chapter => ({ chapter_order: chapter.chapter_order, chapter: chapter.chapter, available_question_count: 30, minimum_question_count: 3, maximum_question_count: 20, default_question_count: 6, available: true, unavailable_reason_code: null, stage_source_id: chapter.stage_source_ids[0] })), next_actions: [], algorithm_version: "local-ui-only" });
    if (path === "/api/v1/learning/record") return json({ course_id: fixtureCourseId, course_title: "操作系统", content_version_id: fixtureVersion, content_version_label: "本地界面验收版", summary: { stage_count: 21, passed_stage_count: 3, attempt_count: 4, final_diagnosis_attempt_count: 0, chapter_practice_attempt_count: 1, evidenced_knowledge_point_count: 8, open_wrong_question_count: 2 }, chapters: chapters.map(chapter => ({ ...chapter, evidenced_knowledge_point_count: 1, average_mastery: .6, attempt_count: 1, latest_score: .7, weak_point_count: 1 })), stages: stages.map(stage => ({ ...stage, status: "not_started", completed_at: null, latest_score: null })), weak_points: [], next_tasks: [], next_action: course.next_action, lesson_practice: scene === "empty" ? [] : curriculum.lessons.slice(0, 12).map((lesson, index) => ({ knowledge_point_source_id: lesson.anchor_id, title: lesson.title, target_url: fixturePointUrl, completed_count: 2, independent_transfer_count: index % 2, delayed_review_count: 0, path_type: "beginner", content_version_label: "本地界面验收版" })), algorithm_version: "local-ui-only" });
    if (path === "/api/v1/learning/history") return json({ course_id: fixtureCourseId, course_title: "操作系统", current_content_version_id: fixtureVersion, current_content_version_label: "本地界面验收版", attempts: scene === "empty" ? [] : [{ detail_url: "/learn/history/attempt?courseId=course-1&sessionId=local-session&attemptId=local-stage-attempt", stage_source_id: "STG-01-1", path_type: "beginner", chapter: "操作系统引论", status: "completed", content_version_id: fixtureVersion, content_version_label: "本地界面验收版", content_version_is_current: true, attempt_number: 1, question_count: 2, score: .5, passed: false, weak_chapters: [], completed_at: now }], algorithm_version: "learning-history-v1" });
    if (path === "/api/v1/learning/wrong-book") return json({ course_id: fixtureCourseId, items: scene === "empty" ? [] : [1, 2].map(number => ({ entry_id: `local-wrong-${number}`, question_source_id: `LOCAL-Q${number}`, path_type: "beginner", chapter: "操作系统引论", question_type: "单选题", knowledge_point_source_ids: ["KP-01-001"], knowledge_point_names: ["操作系统的角色"], prompt: number === 1 ? "多个应用怎样共享有限的硬件资源？" : "等待CPU与等待I/O的区别是什么？", options: exampleOptions, response: "A", standard_answer: "B", explanation: "从当前缺少的资源和能否继续执行来判断。", error_count: number, status: "open", last_error_reason: "混淆了硬件与应用的职责", content_version_label: "本地界面验收版", content_version_is_current: true, target_url: fixturePointUrl })) });
    if (path === "/api/v1/learning/sessions") return json({ id: "local-session", course_id: fixtureCourseId, content_version_id: fixtureVersion, stage_source_id: "STG-01-1", status: "active" });
    if (path === "/api/v1/stages/assemble") {
      if (typeof body.stage_source_id === "string" && body.stage_source_id !== attempt.stage_source_id) {
        Object.assign(attempt, structuredClone(initialAttempt), { stage_source_id: body.stage_source_id });
      }
      if (attempt.completed_at && attempt.passed === false) return json({ detail: { code: "remediation_completion_required", stage_attempt_id: attempt.stage_attempt_id } }, 409);
      return json({ stage_attempt_id: attempt.stage_attempt_id, attempt_number: 1, blueprint_source_id: "local-blueprint", question_count: attempt.questions.length, question_source_ids: attempt.questions.map(question => question.source_id), excluded_source_ids: [] });
    }
    if (/\/stage-attempts\/[^/]+$/.test(path)) return json(attempt);
    if (/\/sessions\/[^/]+\/attempts$/.test(path)) {
      const question = attempt.questions.find(item => item.source_id === body.question_source_id)!;
      question.response = body.response; question.correct = body.response === "B"; question.score = question.correct ? 1 : 0; question.review_status = "auto_scored";
      persistFixture();
      return json({ id: String(body.client_event_id), question_source_id: question.source_id, correct: question.correct, score: question.score, review_status: question.review_status });
    }
    if (path === "/api/v1/stages/evaluate") {
      Object.assign(attempt, { score: .5, core_score: .5, passed: false, completed_at: now, weak_knowledge_point_source_ids: ["KP-01-001"] });
      persistFixture();
      return json({ score: .5, core_score: .5, passed: false, weak_knowledge_point_source_ids: ["KP-01-001"], weakness_evidence: [], evaluation_version: "local-ui-only", retests_remaining: 2 });
    }
    if (path.includes("/remediation")) return json({ stage_attempt_id: attempt.stage_attempt_id, stage_source_id: "STG-01-1", fallback_action: "回看机制，再尝试一道新题。", weak_knowledge_point_source_ids: ["KP-01-001"], routes: [{ source_id: "local-remediation", knowledge_point_source_id: "KP-01-001", knowledge_point_name: "操作系统的角色", weakness_description: "本地界面测试：重新区分应用职责与系统机制。", steps: "回看受控访问硬件的例子。", completion_standard: "用自己的话解释资源协调。", retest_strategy: "完成补学后再独立判断。", evidence: null }], acknowledged: path.endsWith("/complete") });
    if (path === "/api/v1/learning/qa/memory") return json({ items: [], total: 0, has_more: false });
    if (path.includes("/qa") && method === "POST") {
      if (scene === "qa-loading") return new Promise<Response>(() => undefined);
      if (scene === "qa-error") return failure(503, "qa_temporarily_unavailable");
      return json({ request_id: "local-ui-answer", result: scene === "qa-blocked" ? "blocked" : scene === "qa-partial" ? "partial" : "answered", answer: scene === "qa-blocked" ? null : "【隔离界面测试答复】操作系统协调有限资源，并为程序提供受控使用硬件的方式。", boundary_message: scene === "qa-blocked" ? "这个问题超出了当前课程证据的范围，暂不作答。" : scene === "qa-partial" ? "现有资料只能支持这一部分判断。" : null, clarification_prompt: null, redirect_target: null, citations: scene === "qa-blocked" ? [] : [{ evidence_id: "E01", label: "资源管理与保护", source_reference: "本地原创界面夹具，不是真实模型答复", content_version_label: "本地界面验收版" }], content_version_id: fixtureVersion });
    }
    if (path.includes("/content-feedback") && path.startsWith("/api/v1/learning/")) return json(method === "GET" ? { items: [], next_cursor: null } : { id: "local-feedback", ...body, status: "pending", submitted_at: now });
    if (path === "/api/v1/teacher/courses") return json(scene === "empty" ? [] : [scene==="sample" ? {
      ...teacherCourse,course_code:"OS",current_content_version_label:"示例课程",pending_mastery_inheritance_reviews:1
    } : teacherCourse]);
    if (path === "/api/v1/teacher/inbox") return json(scene === "empty" ? [] : [{ ...teacherCourse, kind: "question_grading_review", pending_count: 1 }]);
    if (path === "/api/v1/teacher/cohort-stats" && scene==="sample") return json({course_id:fixtureCourseId,total_active_enrollments:10,
      cohorts:sampleClasses.map(c=>({cohort_code:c.code,enrolled_count:c.names.length}))});
    if (path === "/api/v1/teacher/cohort-stats") return json({ course_id: fixtureCourseId, total_active_enrollments: 0, cohorts: [{ cohort_code: "LOCAL-UI-ONLY", enrolled_count: 0 }] });
    if (path === "/api/v1/teacher/question-grading-reviews") return json({ items: scene === "empty" ? [] : [gradingReview], next_cursor: null });
    if (path === "/api/v1/teacher/content-feedback") return json({ items: scene === "empty" ? [] : [{ id: "local-content-feedback", course_id: fixtureCourseId, content_version_id: fixtureVersion, course_path_binding_id: "local-ui-binding", path_type: "beginner", knowledge_point_source_id: "KP-01-001", block_source_id: "local-lead", category: "unclear", message: "本地测试反馈：请补充程序如何受控访问设备的例子。", submitted_at: now, status: "pending", resolution_note: null, corrected_content_version_id: null }], next_cursor: null, correction_versions: [] });
    if (path === "/api/v1/teacher/lesson-practice-metrics") return json({ course_id: fixtureCourseId, first_lesson_started_count: 0, first_lesson_completed_count: 0, interpretation: "本地界面夹具；不代表真实学习效果。", points: [] });
    if (path === "/api/v1/teacher/mastery-inheritance-reviews") return json(scene === "empty" ? [] : [versionDifference]);
    if (path === "/api/v1/teacher/mastery-inheritance-disposition-history") return json(scene === "empty" ? [] : [{ ...versionDifference, dispositions: [{ action: "content_revision", note: "本地测试计划：补充一个对照例题。", status: "current", decided_at: now, recheck_assignment: null }] }]);
    if (path === "/api/v1/teacher/mastery-inheritance-content-revision-handoffs") return json(scene === "empty" ? [] : [{ ...versionDifference, revision_base_content_version_id: fixtureVersion, revision_base_content_version_label: "本地界面验收版", note: "本地界面测试交接，不表示发布。", decided_at: now, status: "ready_for_source_package" }]);
    if (path.startsWith("/api/v1/teacher/mastery-inheritance-")) return json([]);
    if (path === "/api/v1/learning/exam-408/catalog") return json({ course_id: fixtureCourseId, content_version_id: fixtureVersion, questions: [trainingQuestion], exam_feedback_enabled: false });
    if (path === "/api/v1/learning/exam-408/review-items") return json({ items: [] });
    if (path.endsWith("/practice-attempts")) return json(method === "POST" ? training : { items: scene === "empty" ? [] : [training] });
    if (path.endsWith("/practice-attempts/local-training")) return json(training);
    if (path.includes("/answers/") && path.endsWith("/draft")) {
      training.revision++;
      training.drafts = [{ source_id: trainingQuestion.source_id, response: body.response as never, skipped: Boolean(body.skipped), revision: training.revision }];
      persistFixture();
      return json({ attempt_id: training.id, revision: training.revision, status: "draft" });
    }
    if (path.endsWith("/submit") && path.includes("practice-attempts")) {
      const draft = training.drafts[0];
      const result = { formal_score: null, questions: [{ source_id: trainingQuestion.source_id, question_type: "single_choice", response: draft?.response, skipped: false, status: "correct", correct: true, standard_answer: "B", reference_explanation: { answer_logic: "由操作系统协调有限资源。", decision_rule: "区分资源管理与应用工作。", option_analysis: {}, trap_analysis: [] } }] };
      training.submissions.push({ id: "local-submission", revision: training.revision, submitted_at: now, result: result as never });
      persistFixture();
      return json({ submission_id: "local-submission", ...result });
    }
    if (path === "/api/v1/admin/roles/grant") return failure(403, "local_ui_no_permission_changes");
    request.handled = false;
    console.warn("Unhandled isolated UI fixture", method, path);
    return failure(501, "local_ui_fixture_unhandled");
  };
  return { requests, fetch: fixtureFetch };
}

export function installCplusFixtures(role: string, scene: string, assistantExample=false) {
  const fixture = createCplusFixtures(role, scene, { fetch: window.fetch.bind(window), origin: location.origin, pathname: location.pathname, storage: sessionStorage, assistantExample });
  window.fetch = fixture.fetch;
  return fixture;
}
