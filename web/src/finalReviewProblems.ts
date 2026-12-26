import authoredProblems from "./data/finalReviewProblems.json";
import schoolProblems from "./data/schoolFinalProblems.json";
import guidedHomework from "./data/schoolFinalGuidedR11.json";
import guidedCalculations from "./data/schoolFinalGuidedR12.json";
import guidedResources from "./data/schoolFinalGuidedR13.json";
import guidedBridgeDisk from "./data/schoolFinalGuidedR14.json";
import guidedRotation from "./data/schoolFinalGuidedR15.json";
import fileProblems from "./data/schoolFinalFiles.json";
import fileGuides from "./data/schoolFinalGuidedR16.json";
import pipelineSample from "./data/finalReviewSample.json";
import type { TeachingContentBlock } from "./api";
import { networkFinalProblemSlugs } from "./finalReviewScope";
import { schoolFinalRoutesEnabled } from "./schoolFinalRelease";

export type FinalProblem = {
  slug: string;
  category: string;
  title: string;
  question: { text: string; parts: string[]; tables: { caption: string; headers: string[]; rows: string[][] }[] };
  blocks: TeachingContentBlock[];
  scoring_points: { items: { criterion: string; self_check: string }[] };
  source_notes: { source: string; locator: string }[];
};

export const finalProblemPages = [...schoolProblems.pages, ...authoredProblems.pages, ...fileProblems.pages, {
  slug: "pipeline", category: "信号量设计题", title: pipelineSample.title,
  question: { text: pipelineSample.question, parts: [], tables: [] },
  blocks: pipelineSample.blocks, scoring_points: pipelineSample.scoring_points,
  source_notes: fileProblems.pipeline_source_notes
}] as FinalProblem[];
type SchoolVariant = {
  id: string; title: string; question: FinalProblem["question"];
  answer: string; explanation: string; steps: string[];
  sources: { source: string; path: string; locator: string }[];
};
const guidedFiles = fileGuides as { topics: (typeof guidedRotation.topics)[number][]; variants: SchoolVariant[] };
// The teacher's paging/segmentation homework is the primary address exercise.
// The earlier exercise remains available without adding a second required stop.
export const extraFinalProblemSlugs = new Set(["address"]);
export const teacherFinalProblems = finalProblemPages.filter(page =>
  page.slug !== "pipeline" && !networkFinalProblemSlugs.has(page.slug) && !extraFinalProblemSlugs.has(page.slug));
export const extraFinalProblems = finalProblemPages.filter(page => extraFinalProblemSlugs.has(page.slug));

type PastExamLink = { pointId: string; stageId: string; questionId: string };

// Link to existing, source-verified questions in the active 408 course.
export const finalProblemPastExams: Record<string, PastExamLink> = {
  pipeline: { pointId: "OS408-SD-KP-02", stageId: "OS408-SD-STG-L02", questionId: "OS408-SD-Q-TRUE-2025-45" },
  "cpu-io-timeline": { pointId: "OS408-SC-KP-04", stageId: "OS408-SC-STG-L04", questionId: "OS408-SC-Q-TRUE-2012-29" },
  "partition-homework": { pointId: "OS408-MM-KP-01", stageId: "OS408-MM-STG-L01", questionId: "OS408-MM-Q-TRUE-2017-25" },
  "address-homework": { pointId: "OS408-MM-KP-05", stageId: "OS408-MM-STG-L05", questionId: "OS408-MM-Q-TRUE-2013-46" },
  address: { pointId: "OS408-MM-KP-05", stageId: "OS408-MM-STG-L05", questionId: "OS408-MM-Q-TRUE-2013-46" },
  banker: { pointId: "OS408-SD-KP-07", stageId: "OS408-SD-STG-L07", questionId: "OS408-SD-Q-TRUE-2020-27" },
  scheduling: { pointId: "OS408-SC-KP-03", stageId: "OS408-SC-STG-L03", questionId: "OS408-SC-Q-TRUE-2023-29" },
  replacement: { pointId: "OS408-MM-KP-06", stageId: "OS408-MM-STG-L06", questionId: "OS408-MM-Q-TRUE-2010-46" },
  bridge: { pointId: "OS408-SD-KP-02", stageId: "OS408-SD-STG-L02", questionId: "OS408-SD-Q-TRUE-2013-45" },
  "disk-seek": { pointId: "OS408-ST-KP-01", stageId: "OS408-ST-STG-L01", questionId: "OS408-ST-Q-TRUE-2019-44" },
  "disk-rotation": { pointId: "OS408-FS-KP-06", stageId: "OS408-FS-STG-L06", questionId: "OS408-FS-Q-TRUE-2010-45" },
  "file-directory": { pointId: "OS408-FS-KP-02", stageId: "OS408-FS-STG-L02", questionId: "OS408-FS-Q-TRUE-2011-46" },
  "file-linked": { pointId: "OS408-FS-KP-02", stageId: "OS408-FS-STG-L02", questionId: "OS408-FS-Q-TRUE-2014-46" },
  "file-bitmap": { pointId: "OS408-FS-KP-06", stageId: "OS408-FS-STG-L06", questionId: "OS408-FS-Q-TRUE-2015-31" },
};

export function guidedFinalProblem(slug: string) {
  return schoolFinalRoutesEnabled ? (guidedHomework.topics.find(topic => topic.id === slug)
    ?? guidedCalculations.topics.find(topic => topic.id === slug)
    ?? guidedResources.topics.find(topic => topic.id === slug)
    ?? guidedBridgeDisk.topics.find(topic => topic.id === slug)
    ?? guidedRotation.topics.find(topic => topic.id === slug)
    ?? guidedFiles.topics.find(topic => topic.id === slug)) : undefined;
}

export function finalProblemVariant(slug: string) {
  return schoolFinalRoutesEnabled ? guidedFiles.variants.find(variant => variant.id === slug) : undefined;
}

