import { describe, expect, it } from "vitest";
import {
  createMemoryHistory,
  type RouteLocationNormalized
} from "vue-router";

import { createAppRouter } from "./router";

describe("learning routes", () => {
  it.each([
    ["/learn", "learning-home"],
    ["/learn/record?courseId=course-1", "learning-record"],
    ["/learn/final?courseId=course-1", "final-review"],
    ["/learn/408?courseId=course-1", "exam-408"],
    ["/learn/beginner", "beginner-roadmap"],
    ["/learn/stages/STG-01-1", "stage-roadmap"],
    ["/learn/points/KP-01-001", "knowledge-point"]
    , ["/learn/missing-page", "not-found"]
  ])("matches %s to %s", async (path, expectedName) => {
    const router = createAppRouter(createMemoryHistory());

    await router.push(path);
    await router.isReady();

    expect(router.currentRoute.value.name).toBe(expectedName);
  });

  it("opens the public learning home without redirecting to account-only learning", async () => {
    const router = createAppRouter(createMemoryHistory());

    await router.push("/");
    await router.isReady();

    expect(router.currentRoute.value.fullPath).toBe("/");
    expect(router.currentRoute.value.name).toBe("public-home");
    expect(router.resolve("/learn").name).toBe("learning-home");
    expect(router.resolve("/try/process-states").name).toBe("public-demo");
  });

  it("exposes the isolated 408 route", () => {
    const router = createAppRouter(createMemoryHistory());

    expect(router.resolve("/learn/408").name).toBe("exam-408");
  });

  it("keeps the unreviewed memory sample out of the formal course", async () => {
    const router = createAppRouter(createMemoryHistory());

    await router.push("/learn/408/memory-sample?unit=3");
    await router.isReady();

    expect(router.currentRoute.value.fullPath).toBe("/learn");
  });

  it("leaves asynchronous 408 module anchors to the loaded workspace", async () => {
    const router = createAppRouter(createMemoryHistory());
    const behavior = router.options.scrollBehavior;
    expect(behavior).toBeTypeOf("function");
    if (!behavior) return;
    const from = router.resolve(
      "/learn/408?courseId=course-1"
    ) as RouteLocationNormalized;
    const to = router.resolve(
      "/learn/408?courseId=course-1#exam-408-chapter-7"
    ) as RouteLocationNormalized;

    expect(await behavior(to, from, null)).toBe(false);
  });

  it("waits for knowledge-point rendering then resets normal push and history navigation to the top", async () => {
    const router = createAppRouter(createMemoryHistory());
    const behavior = router.options.scrollBehavior;
    expect(behavior).toBeTypeOf("function");
    if (!behavior) return;
    const from = router.resolve(
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    ) as RouteLocationNormalized;
    const to = router.resolve(
      "/learn/points/KP-01-002?courseId=course-1&stageId=STG-01-1"
    ) as RouteLocationNormalized;

    let pushScrollResolved = false;
    const pushScroll = Promise.resolve(behavior(to, from, null)).then((value) => {
      pushScrollResolved = true;
      return value;
    });
    await Promise.resolve();
    expect(pushScrollResolved).toBe(false);
    window.dispatchEvent(
      new CustomEvent("os-agent:knowledge-point-rendered", {
        detail: { fullPath: to.fullPath }
      })
    );
    expect(await pushScroll).toEqual({
      left: 0,
      top: 0
    });

    let historyScrollResolved = false;
    const historyScroll = Promise.resolve(
      behavior(to, from, { left: 0, top: 720 })
    ).then((value) => {
      historyScrollResolved = true;
      return value;
    });
    await Promise.resolve();
    expect(historyScrollResolved).toBe(false);
    window.dispatchEvent(
      new CustomEvent("os-agent:knowledge-point-rendered", {
        detail: { fullPath: to.fullPath }
      })
    );
    expect(await historyScroll).toEqual({
      left: 0,
      top: 0
    });
  });

  it("waits for knowledge content before resolving a hash anchor", async () => {
    const router = createAppRouter(createMemoryHistory());
    const behavior = router.options.scrollBehavior;
    expect(behavior).toBeTypeOf("function");
    if (!behavior) return;
    const from = router.resolve(
      "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1"
    ) as RouteLocationNormalized;
    const to = router.resolve(
      "/learn/points/KP-01-002?courseId=course-1&stageId=STG-01-1#remediation-panel"
    ) as RouteLocationNormalized;
    const target = document.createElement("h3");
    target.id = "remediation-panel";
    document.body.append(target);

    let anchorResolved = false;
    const anchorScroll = Promise.resolve(behavior(to, from, null)).then(
      (value) => {
        anchorResolved = true;
        return value;
      }
    );
    await Promise.resolve();
    expect(anchorResolved).toBe(false);
    window.dispatchEvent(
      new CustomEvent("os-agent:knowledge-point-rendered", {
        detail: { fullPath: to.fullPath }
      })
    );
    expect(await anchorScroll).toEqual({ el: target });
    target.remove();
  });
  it("leaves room for the sticky reading toolbar above a true-exam anchor", async () => {
    const router = createAppRouter(createMemoryHistory());
    const behavior = router.options.scrollBehavior!;
    const from = router.resolve("/learn/408?courseId=course-1") as RouteLocationNormalized;
    const to = router.resolve("/learn/points/OS408-MM-KP-03?courseId=course-1&stageId=OS408-MM-STG-L03&pathType=exam_408#past-exam-OS408-MM-Q-TRUE-2018-45") as RouteLocationNormalized;
    const target = document.createElement("h4");
    target.id = "past-exam-OS408-MM-Q-TRUE-2018-45";
    document.body.append(target);
    const result = Promise.resolve(behavior(to, from, null));
    await Promise.resolve();
    window.dispatchEvent(new CustomEvent("os-agent:knowledge-point-rendered", {
      detail: { fullPath: to.fullPath }
    }));
    expect(await result).toEqual({ el: target, top: 128 });
    target.remove();
  });
  it("opens content safely when an old or malformed fragment has no target", async () => {
    const router = createAppRouter(createMemoryHistory());
    const behavior = router.options.scrollBehavior!;
    const from = router.resolve("/learn") as RouteLocationNormalized;
    for (const hash of ["#missing-old-section", "#%E0%A4%A", "#bracket["]) {
      const to = router.resolve(`/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1${hash}`) as RouteLocationNormalized;
      const result = Promise.resolve(behavior(to, from, null));
      window.dispatchEvent(new CustomEvent("os-agent:knowledge-point-rendered", { detail: { fullPath: to.fullPath } }));
      expect(await result).toEqual({ left: 0, top: 0 });
    }
  });
});
