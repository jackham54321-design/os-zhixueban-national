import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mountWithRouter } from "../test/mountWithRouter";
import RecheckAssignments from "./RecheckAssignments.vue";

describe("RecheckAssignments", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows task truthfully and only makes an assigned task navigable", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>().mockResolvedValue(
        new Response(
          JSON.stringify([
            {
              course_id: "course-1",
              course_title: "操作系统",
              content_version_label: "v2.0",
              knowledge_point_name: "进程状态",
              due_at: "2026-08-23T04:00:00Z",
              status: "assigned",
              target_url: "/learn/points/KP-01?courseId=course-1&stageId=STG-01-1"
            },
            {
              course_id: "course-1",
              course_title: "操作系统",
              content_version_label: "v2.0",
              knowledge_point_name: "进程控制块",
              due_at: "2026-08-23T04:00:00Z",
              status: "completed",
              target_url: null,
              cancellation_reason_code: null
            },
            {
              course_id: "course-1",
              course_title: "操作系统",
              content_version_label: "v2.0",
              knowledge_point_name: "进程调度",
              due_at: "2026-08-23T04:00:00Z",
              status: "cancelled",
              target_url: null,
              cancellation_reason_code: "target_version_not_current"
            }
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
    );

    const wrapper = await mountWithRouter(
      RecheckAssignments,
      "/learn/recheck-assignments?courseId=course-1"
    );
    await flushPromises();

    expect(wrapper.text()).toContain("教师安排的版本复核");
    expect(wrapper.text()).toContain("进程状态");
    expect(wrapper.text()).toContain("已安排学习");
    expect(wrapper.text()).toContain("已完成");
    expect(wrapper.text()).toContain("课程内容已更新，原任务已取消");
    expect(wrapper.text()).toContain("不代表已经完成或掌握");
    expect(wrapper.get("[data-recheck-assignment]").attributes("href")).toBe(
      "/learn/points/KP-01?courseId=course-1&stageId=STG-01-1"
    );
    expect(wrapper.findAll("[data-recheck-assignment]")).toHaveLength(1);
  });

  it("keeps the newer course assignments when an earlier response resolves late", async () => {
    let resolveOld!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn<typeof fetch>((input) => {
      if (String(input).includes("course-old")) {
        return new Promise<Response>((resolve) => { resolveOld = resolve; });
      }
      return Promise.resolve(new Response(JSON.stringify([{
        content_version_label: "v2.0", knowledge_point_name: "新课程任务",
        due_at: "2026-08-23T04:00:00Z", status: "assigned", target_url: "/learn"
      }]), { status: 200, headers: { "Content-Type": "application/json" } }));
    }));
    const wrapper = await mountWithRouter(
      RecheckAssignments,
      "/learn/recheck-assignments?courseId=course-old"
    );
    await flushPromises();
    await wrapper.vm.$router.replace("/learn/recheck-assignments?courseId=course-new");
    await flushPromises();
    resolveOld(new Response(JSON.stringify([{
      content_version_label: "v1.0", knowledge_point_name: "旧课程任务",
      due_at: "2026-08-23T04:00:00Z", status: "assigned", target_url: "/learn"
    }]), { status: 200, headers: { "Content-Type": "application/json" } }));
    await flushPromises();

    expect(wrapper.text()).toContain("新课程任务");
    expect(wrapper.text()).not.toContain("旧课程任务");
  });
});
