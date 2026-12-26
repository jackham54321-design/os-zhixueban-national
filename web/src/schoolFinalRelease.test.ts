import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(() => { vi.unstubAllEnvs(); vi.resetModules(); });
describe("production school final binding", () => {
  it("stays disabled in production without explicit configuration", async () => {
    vi.stubEnv("DEV", false); vi.stubEnv("VITE_SCHOOL_FINAL_ENABLED", "false"); vi.resetModules();
    const release = await import("./schoolFinalRelease");
    expect(release.schoolFinalRoutesEnabled).toBe(false);
  });
  it("binds the exact production course and keeps the old pool blocked on fallback", async () => {
    const course = "8983cfa6-07d5-438c-8eba-b3f2b91a4398";
    vi.stubEnv("DEV", false); vi.stubEnv("VITE_SCHOOL_FINAL_ENABLED", "true");
    vi.stubEnv("VITE_SCHOOL_FINAL_COURSE_ID", course); vi.resetModules();
    const release = await import("./schoolFinalRelease");
    expect(release.releasedSchoolFinalCourse(course)).toBe(true);
    expect(release.releasedSchoolFinalCourse("308cfdbc-785b-426a-bd04-e14fb70bface")).toBe(false);
    expect((await import("./finalReviewScope")).finalScopeReviewPending(course, "old-version")).toBe(true);
    vi.stubEnv("VITE_SCHOOL_FINAL_ENABLED", "false"); vi.resetModules();
    expect((await import("./schoolFinalRelease")).schoolFinalRoutesEnabled).toBe(false);
    expect((await import("./finalReviewScope")).finalScopeReviewPending(course)).toBe(true);
  });
  it("never enables an invalid or missing production course", async () => {
    vi.stubEnv("DEV", false); vi.stubEnv("VITE_SCHOOL_FINAL_ENABLED", "true");
    vi.stubEnv("VITE_SCHOOL_FINAL_COURSE_ID", "foreign"); vi.resetModules();
    expect((await import("./schoolFinalRelease")).schoolFinalRoutesEnabled).toBe(false);
  });
});
