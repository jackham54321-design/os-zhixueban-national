import type { PastExamQuestion } from "../api";
import ledger from "../../../scripts/original_408/data/memory_virtual_memory_true_exam_ledger.json";

const sourceByUnit: Record<number, string> = {
  3: "OS408-MM-Q-TRUE-2023-30",
  5: "OS408-MM-Q-TRUE-2019-28",
  6: "OS408-MM-Q-TRUE-2022-29",
  7: "OS408-MM-Q-TRUE-2025-26"
};

export function memoryTrueExamCandidate(unitNumber: number): PastExamQuestion | null {
  const sourceId = sourceByUnit[unitNumber];
  if (!sourceId) return null;
  const question = ledger.questions.find((item) => item.source_id === sourceId);
  if (!question || question.status !== "verified" || question.verification_sources.length < 2) {
    return null;
  }
  const keys = ["A", "B", "C", "D"] as const;
  if (!keys.includes(question.standard_answer as typeof keys[number]) ||
      !keys.includes(question.original_transfer_question.standard_answer as typeof keys[number]) ||
      keys.some((key) => !question.options[key] || !question.original_explanation.option_analysis[key] ||
        !question.original_transfer_question.options[key])) {
    return null;
  }
  if (sourceId === "OS408-MM-Q-TRUE-2025-26") {
    // The frozen v1 ledger has the right total but an incorrect page-fault trace.
    // Keep the published v1 file intact; correct this isolated teaching candidate.
    return {
      ...question,
      original_explanation: {
        ...question.original_explanation,
        answer_logic: "初始页框已有 0、1、2。按引用串逐次更新最近使用顺序：0、1、2、0 均命中；随后在访问 5、1、4、3、0、2 时分别缺页，牺牲页依次为 1、2、0、5、1、4。最后的 3、2、0 均命中，缺页总数为 6。",
        option_analysis: {
          ...question.original_explanation.option_analysis,
          B: "正确。缺页发生在 5、1、4、3、0、2，共六次；每次命中也必须更新 LRU 顺序。"
        }
      }
    } as PastExamQuestion;
  }
  return question as PastExamQuestion;
}
