import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, expect, it, vi } from "vitest";
import type { CheckpointAttempt, CheckpointHistoryItem, CheckpointProgress, CheckpointResult, TeachingContentBlock } from "../api";
import TeachingBlockRenderer from "./TeachingBlockRenderer.vue";

const context = { course_id: "course", content_version_id: "version", course_path_binding_id: "binding",
  stage_source_id: "stage", knowledge_point_source_id: "paging", path_type: "beginner" as const };
const labels = { task_title: "School task", basics: "Optional basics", new_problem: "Try unseen task",
  need_recheck: "Review the wrong step", can_finish: "You can finish", assisted_next: "Try independently next",
  pool_exhausted: "No unseen task remains", copy_help: "Ask with your work", copy_help_button: "Copy my work",
  copy_success: "Copied", copy_failure: "Copy failed", history: "My history", history_recent: "Latest 20",
  history_unassisted: "First submission without page hints", history_incomplete: "Some history unavailable",
  seen_problem: "Already attempted", revise: "Revise", submit: "Submit" };
function block(id: string, order: number, payload: Record<string, unknown>): TeachingContentBlock {
  return { source_id: id, block_order: order, block_type: "example", title: id,
    text: null, asset_source_id: null, asset_url: null, source_reference: "synthetic", payload };
}
function lesson(): TeachingContentBlock[] {
  return [
    block("summary", 1, { reading_layer: "brief" }),
    block("units", 2, { reading_layer: "detail" }),
    block("physical", 3, { reading_layer: "detail" }),
    block("basic", 4, { reading_layer: "shared", kind: "checkpoint", assessment_mode: "formative_not_graded",
      prompt: "Optional basic", options: { A: "Yes", B: "No" }, answer_key: "A" }),
    ...[1, 2, 3].map((n) => block(`numeric-${n}`, 4 + n, {
      reading_layer: "shared", kind: "checkpoint", assessment_mode: "formative_not_graded",
      response_format: "numeric_fields", practice_role: "transfer", question_fingerprint: `fingerprint-${n}`,
      prompt: `Synthetic school task ${n}`, labels, answer: "PRIVATE ANSWER KEY",
      explanation: "PRIVATE FULL EXPLANATION", hints: ["Check the units"],
      fields: [
        { id: "pageSize", label: "Page size", unit: "B", kind: "integer", length: 1 },
        { id: "physical", label: "Physical address", unit: "B", kind: "integer", length: 1,
          error_feedback: "Use the frame start" }
      ], remediation_by_field: { pageSize: "units", physical: "physical" },
      input_table: { caption: "Given table", headers: ["Page", "Frame"], rows: [["0", "5"], ["1", "2"]] }
    }))
  ];
}
function result(n: number, extra: Partial<CheckpointResult> = {}): CheckpointResult {
  return { event_id: `event-${n}`, block_source_id: `numeric-${n}`, selected: "",
    reflection: '{"pageSize":"1024","physical":"2524"}', correct: false, independent: false,
    delayed_review_passed: false, practice_role: "transfer", hints_used: 0, explanation_viewed: false,
    submitted_at: `2026-12-03T01:00:0${n}Z`, question_fingerprint: `fingerprint-${n}`,
    incorrect_fields: ["physical"], ...extra };
}
function progress(attempts: CheckpointResult[] = [], history?: CheckpointHistoryItem[]): CheckpointProgress {
  return { attempts, completed_count: attempts.length, independent_transfer_count: 0, delayed_review_count: 0,
    review_available_at: null, history: history ?? attempts.map(result => ({ content_version_id: "version", result })),
    history_total: history?.length ?? attempts.length,
    seen_question_fingerprints: attempts.flatMap(item => item.question_fingerprint ? [item.question_fingerprint] : []) };
}
function setup(initial = progress(), submitResult = result(1), refresh = initial) {
  const submissions: CheckpointAttempt[] = [];
  let gets = 0;
  const fetchMock = vi.fn<typeof fetch>(async (url, init) => {
    if (String(url).includes("checkpoint-progress")) {
      return new Response(JSON.stringify(gets++ ? refresh : initial));
    }
    submissions.push(JSON.parse(String(init?.body)));
    return new Response(JSON.stringify(submitResult));
  });
  vi.stubGlobal("fetch", fetchMock);
  const wrapper = mount(TeachingBlockRenderer, { attachTo: document.body, props: {
    accessToken: "synthetic", blocks: lesson(), pathType: "beginner", fusionSections: true,
    checkpointScope: `numeric-test-${crypto.randomUUID()}`, checkpointContext: context
  } });
  return { wrapper, submissions, fetchMock };
}
afterEach(() => { vi.unstubAllGlobals(); document.body.textContent = ""; });

it("shows one full task, keeps basic checks optional, and waits for a complete response", async () => {
  const { wrapper, submissions } = setup();
  await flushPromises();
  expect(wrapper.get("#teaching-block-numeric-1").isVisible()).toBe(true);
  expect(wrapper.get("#teaching-block-numeric-2").isVisible()).toBe(false);
  expect(wrapper.get("#fusion-basics-title").element.parentElement?.hasAttribute("open")).toBe(false);
  const form = wrapper.get("#teaching-block-numeric-1 form");
  await form.trigger("submit");
  await form.get('[data-checkpoint-field="pageSize"] input').setValue("1024");
  await form.trigger("submit");
  expect(submissions).toHaveLength(0);
  expect(wrapper.find(".lesson-end-note").exists()).toBe(false);
  wrapper.unmount();
});

it("remediates only the wrong field, keeps work on return, and offers an unseen variant", async () => {
  const scroll = vi.fn();
  const previous = Element.prototype.scrollIntoView;
  Element.prototype.scrollIntoView = scroll;
  const { wrapper } = setup();
  try {
    await flushPromises();
    const form = wrapper.get("#teaching-block-numeric-1 form");
    await form.get('[data-checkpoint-field="pageSize"] input').setValue("1024");
    await form.get('[data-checkpoint-field="physical"] input').setValue("1500");
    await form.trigger("submit");
    await flushPromises();
    const wrong = form.get('[data-checkpoint-field="physical"]');
    expect(form.find('[data-checkpoint-field="pageSize"] .numeric-field-feedback').exists()).toBe(false);
    expect(wrong.get("a").attributes("href")).toBe("#teaching-block-physical");
    await wrong.get("a").trigger("click");
    expect(wrapper.get("#reading-detail-tab").attributes("aria-selected")).toBe("true");
    await wrapper.get("#teaching-block-physical .remediation-return").trigger("click");
    expect((form.get('[data-checkpoint-field="physical"] input').element as HTMLInputElement).value).toBe("1500");
    expect(wrapper.get(".lesson-end-note").text()).toBe(labels.need_recheck);
    await wrapper.get(".numeric-practice-next > button").trigger("click");
    await flushPromises();
    expect(wrapper.get("#teaching-block-numeric-2").isVisible()).toBe(true);
    expect(wrapper.get("#teaching-block-numeric-1").isVisible()).toBe(false);
    expect(wrapper.find(".lesson-end-note").exists()).toBe(false);
  } finally { wrapper.unmount(); Element.prototype.scrollIntoView = previous; }
});

it("finishes only after the server confirms first unassisted success", async () => {
  const { wrapper } = setup(progress(), result(1, { correct: true, independent: true, incorrect_fields: [] }));
  await flushPromises();
  const form = wrapper.get("#teaching-block-numeric-1 form");
  await form.get('[data-checkpoint-field="pageSize"] input').setValue("1024");
  await form.get('[data-checkpoint-field="physical"] input').setValue("2524");
  await form.trigger("submit");
  await flushPromises();
  expect(wrapper.get(".lesson-end-note").text()).toBe(labels.can_finish);
  expect(wrapper.find(".numeric-practice-next > button").exists()).toBe(false);
  wrapper.unmount();
});

it("rechecks account records before choosing a variant another tab may already have finished", async () => {
  const refreshed = progress([result(1), result(2)]);
  const { wrapper, fetchMock } = setup(progress([result(1)]), result(1), refreshed);
  await flushPromises();
  await wrapper.get(".numeric-practice-next > button").trigger("click");
  await flushPromises();
  expect(fetchMock.mock.calls.filter(([url]) => String(url).includes("checkpoint-progress"))).toHaveLength(2);
  expect(wrapper.get("#teaching-block-numeric-3").isVisible()).toBe(true);
  expect(wrapper.get("#teaching-block-numeric-2").isVisible()).toBe(false);
  wrapper.unmount();
});

it("prefers unseen givens after republishing and offers help when old-version variants are exhausted", async () => {
  const first = progress([], [{ content_version_id: "old", result: result(1) }]);
  first.seen_question_fingerprints = ["fingerprint-1"];
  const { wrapper } = setup(first);
  await flushPromises();
  expect(wrapper.get("#teaching-block-numeric-2").isVisible()).toBe(true);
  wrapper.unmount();
  const exhausted = progress([], [1, 2, 3].map(n => ({ content_version_id: "old", result: result(n) })));
  exhausted.seen_question_fingerprints = ["fingerprint-1", "fingerprint-2", "fingerprint-3"];
  const { wrapper: allSeen } = setup(exhausted);
  await flushPromises();
  expect(allSeen.text()).toContain(labels.seen_problem);
  expect(allSeen.text()).toContain(labels.pool_exhausted);
  expect(allSeen.text()).toContain(labels.copy_help_button);
  expect(allSeen.text()).not.toContain(labels.new_problem);
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  await allSeen.findAll("button").find(button => button.text() === labels.copy_help_button)!.trigger("click");
  expect(writeText.mock.calls[0]![0]).toContain("2524");
  allSeen.unmount();
});

it("does not relabel older attempts as unseen when they are outside the recent history", async () => {
  const initial = progress([result(1)]);
  initial.seen_question_fingerprints = ["fingerprint-1", "fingerprint-2", "fingerprint-3"];
  initial.history_total = 42;
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  const { wrapper } = setup(initial);
  await flushPromises();
  expect(wrapper.text()).toContain(labels.pool_exhausted);
  expect(wrapper.text()).not.toContain(labels.new_problem);
  expect(wrapper.find(".lesson-end-note").exists()).toBe(false);
  const copy = wrapper.findAll("button").find(button => button.text() === labels.copy_help_button)!;
  await copy.trigger("click");
  expect(writeText).toHaveBeenCalledOnce();
  const copied = writeText.mock.calls[0]![0] as string;
  expect(copied).toContain("Synthetic school task 1");
  expect(copied).toContain("2524");
  expect(copied).not.toContain("PRIVATE");
  expect(copied).not.toContain("synthetic");
  wrapper.unmount();
});

it("refreshes account history without replacing an edited answer or losing old field values", async () => {
  const historical = { content_version_id: "old", result: result(1, { reflection: '{"oldPhysical":"7777"}' }) };
  const initial = progress([], [historical]);
  const refreshed = progress([], [historical, { content_version_id: "version", result: result(2) }]);
  const { wrapper } = setup(initial, result(1), refreshed);
  await flushPromises();
  const input = wrapper.get('#teaching-block-numeric-1 [data-checkpoint-field="physical"] input');
  await input.setValue("1500");
  const history = wrapper.get(".numeric-practice-history");
  (history.element as HTMLDetailsElement).open = true;
  await history.trigger("toggle");
  await flushPromises();
  expect((input.element as HTMLInputElement).value).toBe("1500");
  expect(history.text()).toContain("7777");
  expect(history.findAll("ol > li")).toHaveLength(2);
  expect(wrapper.text()).toContain(labels.seen_problem);
  wrapper.unmount();
});

it("retains a failed submission and retries its original event instead of inventing success", async () => {
  const { wrapper, fetchMock, submissions } = setup();
  await flushPromises();
  fetchMock.mockImplementationOnce(async (_url, init) => {
    submissions.push(JSON.parse(String(init?.body)));
    return new Response("{}", { status: 503 });
  });
  const form = wrapper.get("#teaching-block-numeric-1 form");
  await form.get('[data-checkpoint-field="pageSize"] input').setValue("1024");
  await form.get('[data-checkpoint-field="physical"] input').setValue("1500");
  await form.trigger("submit");
  await flushPromises();
  expect(form.get('[role="alert"]').text()).toContain("草稿已保留");
  expect(wrapper.find(".lesson-end-note").exists()).toBe(false);
  await form.get('[role="alert"] button').trigger("click");
  await flushPromises();
  expect(submissions).toHaveLength(2);
  expect(submissions[1]).toEqual(submissions[0]);
  expect(wrapper.get(".lesson-end-note").text()).toBe(labels.need_recheck);
  wrapper.unmount();
});

it("keeps a later pending variant visible without showing an older correct result after reload", async () => {
  const earlierCorrect = result(3, { correct: true, independent: false, incorrect_fields: [] });
  const { wrapper, fetchMock, submissions } = setup(progress([result(1), result(2), earlierCorrect]));
  await flushPromises();
  const form = wrapper.get("#teaching-block-numeric-3 form");
  await form.get('.checkpoint-actions button').trigger("click");
  await form.get('[data-checkpoint-field="pageSize"] input').setValue("1024");
  await form.get('[data-checkpoint-field="physical"] input').setValue("2524");
  fetchMock.mockImplementationOnce(async (_url, init) => {
    submissions.push(JSON.parse(String(init?.body)));
    return new Response("{}", { status: 503 });
  });
  await form.trigger("submit");
  await flushPromises();
  expect(wrapper.get("#teaching-block-numeric-3").isVisible()).toBe(true);
  expect(form.get('[role="alert"] button').isVisible()).toBe(true);
  const scope = wrapper.props("checkpointScope");
  const blocks = lesson();
  wrapper.unmount();
  const recovered = mount(TeachingBlockRenderer, { attachTo: document.body, props: {
    accessToken: "synthetic", blocks, pathType: "beginner", fusionSections: true,
    checkpointScope: scope, checkpointContext: context
  } });
  await flushPromises();
  expect(recovered.get("#teaching-block-numeric-3").isVisible()).toBe(true);
  expect(recovered.find('#teaching-block-numeric-3 .checkpoint-result').exists()).toBe(false);
  expect(recovered.find(".lesson-end-note").exists()).toBe(false);
  expect((recovered.get('#teaching-block-numeric-3 [data-checkpoint-field="physical"] input').element as HTMLInputElement).value).toBe("2524");
  await recovered.get('#teaching-block-numeric-3 [role="alert"] button').trigger("click");
  await flushPromises();
  expect(submissions).toHaveLength(2);
  expect(submissions[1]).toEqual(submissions[0]);
  recovered.unmount();
});
