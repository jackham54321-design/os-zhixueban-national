import data from "./data/schoolFinal.json";
import additional from "./data/schoolFinalR3.json";
import fourthBatch from "./data/schoolFinalR4.json";
import fifthBatch from "./data/schoolFinalR5.json";
import sixthBatch from "./data/schoolFinalR6.json";
import seventhBatch from "./data/schoolFinalR7.json";
import eighthBatch from "./data/schoolFinalR8.json";
import foundation from "./data/schoolFinalFoundation.json";
import type { TeachingContentBlock } from "./api";
import { releasedSchoolFinalCourse } from "./schoolFinalRelease";

export type SchoolSource = { source: string; locator: string; path: string };
export type SchoolTopic = { id: string; title: string; question: string; blocks: TeachingContentBlock[];
  answer_points: string[]; pitfall: string; sources: SchoolSource[] };
export type SchoolQuestion = { id: string; chapter: string; question: string; options: string[];
  answer: string; explanation: string; sources: SchoolSource[]; feedback?: Record<string,string>; steps?: string[] };
const baseTopics = [...data.topics, ...additional.topics, ...fourthBatch.topics, ...fifthBatch.topics, ...sixthBatch.topics, ...seventhBatch.topics, ...eighthBatch.topics];
export const schoolFinal = { ...data,
  bank: data.bank.map(question => {
    const repair = foundation.questions.find(item => item.id === question.id);
    return repair ? {...question,feedback:repair.feedback,steps:repair.steps} : question;
  }),
  topics: [...baseTopics.map(topic => ({...topic,
    blocks:[...topic.blocks,...foundation.supplements.filter(item => item.topic_id === topic.id).flatMap(item => item.blocks)],
    sources:[...topic.sources,...foundation.supplements.filter(item => item.topic_id === topic.id).flatMap(item => item.sources)]
  })),foundation.file_topic]
} as unknown as {
  course_id: string; home: { intro: string; steps: { title: string; text: string }[] };
  topics: SchoolTopic[]; bank: SchoolQuestion[];
  sources: { id: string; source: string; path: string; rendered_pages: number }[];
};
export function schoolFinalCourse(courseId: unknown): boolean {
  return releasedSchoolFinalCourse(courseId);
}
