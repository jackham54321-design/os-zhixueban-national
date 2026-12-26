import raw from "./courseV2.generated.json";

export type WorkedProblem = { problem: string; steps: string[]; answer: string };
export type CourseQuestion = {
  source_id: string;
  prompt: string;
  options: Record<string, string>;
  standard_answer: string;
  difficulty?: string;
  year?: number;
  exam_question_number?: number;
  original_explanation: { answer_logic: string; decision_rule?: string; option_analysis: Record<string, string> };
  verification_sources?: Array<{ publisher: string; url: string; accessed_at: string }>;
  original_transfer_question?: { prompt: string; options: Record<string, string>; standard_answer: string; explanation: string };
};
export type CourseLesson = {
  id: string; title: string; module_id: string; point_id: string;
  prerequisites: string[]; lead: string; paragraphs: string[]; goals: string[];
  estimated_minutes: number; boundary: string; worked: WorkedProblem; extra_worked?: WorkedProblem;
  table?: { title: string; headers: string[]; rows: string[][] };
  algorithm?: { title: string; code: string };
  method_sections?: Array<{
    title: string; paragraphs: string[]; worked: WorkedProblem; boundary: string;
    table?: { title: string; headers: string[]; rows: string[][] };
  }>;
  diagram: { path: string; mobile_path: string; alt: string; caption: string };
  practice: CourseQuestion[]; true_exams: CourseQuestion[];
};
export const courseV2 = raw as { modules: Array<{ id: string; title: string; order: number }>; lessons: CourseLesson[]; built_at: string; exam_review_url?: string };

export const themeOptions = [
  { id: "fusion", name: "A × C · 融合版", English: "READ & EXPLORE", note: "安静阅读，有趣推演", reference: "融合书院的阅读节奏与实验室的主动学习" },
  { id: "folio", name: "A · 书院", English: "THE FOLIO", note: "暖纸、书卷感、长文阅读", reference: "参考文档网站的阅读层级与导航克制" },
  { id: "lab", name: "C · 实验室", English: "LEARNING LAB", note: "明亮、鲜活、边做边理解", reference: "参考 Brilliant 的互动优先与明确主动作" }
] as const;
export type CourseTheme = typeof themeOptions[number]["id"];
export function isCourseTheme(value: unknown): value is CourseTheme {
  return themeOptions.some((theme) => theme.id === value);
}
