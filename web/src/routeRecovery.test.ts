import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";
import { beforeRouteReload, checkBuildVersion, installRouteRecovery } from "./routeRecovery";

const disposers: Array<() => void> = [];
afterEach(() => { disposers.splice(0).forEach(stop => stop()); document.body.innerHTML = ""; sessionStorage.clear();
  document.querySelector('meta[name="os-build-version"]')?.remove(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

function fixture() {
  let available = false;
  let calls = 0;
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: "/", component: { template: "<p>当前课</p>" } },
    { path: "/practice", component: () => { calls++; return available
      ? Promise.resolve({ template: "<p>练习</p>" })
      : Promise.reject(new TypeError("Failed to fetch dynamically imported module")); } },
    { path: "/other", component: { template: "<p>其他课</p>" } }
  ] });
  const reload = vi.fn();
  disposers.push(installRouteRecovery(router, reload));
  return { router, reload, allow: () => { available = true; }, calls: () => calls };
}

describe("route failure recovery", () => {
  it("announces a newer build without discarding drafts, moving focus or reloading",async()=>{
    const meta=document.createElement('meta');meta.name='os-build-version';meta.content='aaaaaaaaaaaaaaaa';document.head.append(meta);
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue({ok:true,json:async()=>({version:'bbbbbbbbbbbbbbbb'})}));
    const input=document.createElement('textarea');input.value='未提交的计算过程';document.body.append(input);input.focus();
    sessionStorage.setItem('synthetic-draft','保留');
    const {router,reload}=fixture();await router.push('/');await flushPromises();
    expect(document.querySelector('.route-update')?.textContent).toContain('页面已更新');
    expect(document.activeElement).toBe(input);expect(input.value).toBe('未提交的计算过程');expect(reload).not.toHaveBeenCalled();
    await router.push('/other');expect(document.querySelector('.route-update')).not.toBeNull();
    const button=()=>document.querySelector('.route-update .secondary-action') as HTMLButtonElement;
    button().click();expect(reload).not.toHaveBeenCalled();
    const guard=(e:Event)=>e.preventDefault();window.addEventListener(beforeRouteReload,guard);
    button().click();expect(reload).not.toHaveBeenCalled();window.removeEventListener(beforeRouteReload,guard);
    button().click();expect(reload).toHaveBeenCalledOnce();expect(sessionStorage.getItem('synthetic-draft')).toBe('保留');
  });
  it("does not call an offline, missing or malformed build response an expired page",async()=>{
    const meta=document.createElement('meta');meta.name='os-build-version';meta.content='aaaaaaaaaaaaaaaa';document.head.append(meta);
    const fetcher=vi.fn().mockRejectedValue(new TypeError('offline'));vi.stubGlobal('fetch',fetcher);
    fixture();await flushPromises();expect(document.querySelector('.route-update')).toBeNull();
    for(const response of [{ok:false},{ok:true,json:async()=>({version:'invalid'})},
      {ok:true,json:async()=>({version:'aaaaaaaaaaaaaaaa'})}]){
      fetcher.mockResolvedValue(response);window.dispatchEvent(new Event(checkBuildVersion));await flushPromises();
      expect(document.querySelector('.route-update')).toBeNull();
    }
  });
  it("allows dismissing the update while retaining the current lesson and limits repeat notices",async()=>{
    const meta=document.createElement('meta');meta.name='os-build-version';meta.content='aaaaaaaaaaaaaaaa';document.head.append(meta);
    const fetcher=vi.fn().mockResolvedValue({ok:true,json:async()=>({version:'bbbbbbbbbbbbbbbb'})});vi.stubGlobal('fetch',fetcher);
    const {reload}=fixture();await flushPromises();
    const close=Array.from(document.querySelectorAll('.route-update button')).find(b=>b.textContent==='关闭提示') as HTMLButtonElement;
    close.click();window.dispatchEvent(new Event(checkBuildVersion));await flushPromises();
    expect(document.querySelector('.route-update')).toBeNull();expect(reload).not.toHaveBeenCalled();
  });
  it("checks a failed lazy import without suppressing the original error or forcing reload",async()=>{
    const meta=document.createElement('meta');meta.name='os-build-version';meta.content='aaaaaaaaaaaaaaaa';document.head.append(meta);
    const fetcher=vi.fn().mockResolvedValue({ok:true,json:async()=>({version:'aaaaaaaaaaaaaaaa'})});vi.stubGlobal('fetch',fetcher);
    const {reload}=fixture();await flushPromises();
    fetcher.mockResolvedValue({ok:true,json:async()=>({version:'bbbbbbbbbbbbbbbb'})});
    expect(window.dispatchEvent(new Event('vite:preloadError',{cancelable:true}))).toBe(true);await flushPromises();
    expect(document.querySelector('.route-update')?.textContent).toContain('页面已更新');expect(reload).not.toHaveBeenCalled();
  });
  it("shows a usable panel before initial mount, then retries the exact deep link", async () => {
    const { router, allow } = fixture();
    const path = "/practice?courseId=course-a&topic=bridge#system-content";
    sessionStorage.setItem("account-a-draft", "尚未提交");
    const ready = router.isReady().catch(() => undefined);
    await expect(router.push(path)).rejects.toThrow(); await ready;
    expect(document.querySelector('[role="alert"]')?.textContent).toContain("重试打开");
    expect(document.querySelector('[role="alert"]')?.textContent).toContain("刷新当前页");
    allow(); (document.querySelector(".route-recovery button") as HTMLButtonElement).click();
    await flushPromises();
    expect(router.currentRoute.value.fullPath).toBe(path);
    expect(document.querySelector(".route-recovery")).toBeNull();
    expect(sessionStorage.getItem("account-a-draft")).toBe("尚未提交");
  });
  it("keeps live inputs and credentials intact and offers no forced reload mid-session", async () => {
    const { router, allow } = fixture(); await router.push("/");
    const input = document.createElement("textarea"); input.value = "正在编辑的文字"; document.body.append(input);
    sessionStorage.setItem("synthetic-session", "test-only");
    await expect(router.push("/practice")).rejects.toThrow();
    expect(input.isConnected).toBe(true); expect(input.value).toBe("正在编辑的文字");
    expect(document.querySelector(".route-recovery")?.textContent).toContain("先保存作答");
    allow(); (document.querySelector(".route-recovery button") as HTMLButtonElement).click(); await flushPromises();
    expect(router.currentRoute.value.path).toBe("/practice");
    expect(sessionStorage.getItem("synthetic-session")).toBe("test-only");
  });
  it("does not loop automatically and can retry again after a second failure", async () => {
    const { router, calls } = fixture(); await router.push("/");
    await expect(router.push("/practice")).rejects.toThrow(); await flushPromises();
    expect(calls()).toBe(1);
    (document.querySelector(".route-recovery button") as HTMLButtonElement).click(); await flushPromises();
    expect(calls()).toBe(2);
    expect((document.querySelector(".route-recovery button") as HTMLButtonElement).disabled).toBe(false);
  });
  it("respects navigation cancellation and clears the message on another successful route", async () => {
    const { router, allow } = fixture(); await router.push("/");
    await expect(router.push("/practice")).rejects.toThrow();
    const stop = router.beforeEach(() => false);
    allow(); (document.querySelector(".route-recovery button") as HTMLButtonElement).click(); await flushPromises();
    expect(router.currentRoute.value.path).toBe("/");
    expect(document.querySelector(".route-recovery")?.textContent).toContain("跳转已取消");
    stop(); await router.push("/other");
    expect(document.querySelector(".route-recovery")).toBeNull();
  });
  it("requires explicit refresh consent and honors existing app leave guards", async () => {
    const { router, reload } = fixture(); await router.push("/");
    await expect(router.push("/practice")).rejects.toThrow();
    const click = () => (document.querySelector(".secondary-action") as HTMLButtonElement).click();
    click(); expect(reload).not.toHaveBeenCalled();
    expect(document.querySelector(".route-recovery")?.textContent).toContain("尚未保存的输入可能丢失");
    (document.querySelectorAll(".secondary-action")[1] as HTMLButtonElement).click();
    expect(document.querySelector(".route-recovery")?.textContent).toContain("已取消刷新");
    const guard = (event: Event) => event.preventDefault();
    window.addEventListener(beforeRouteReload, guard);
    disposers.push(() => window.removeEventListener(beforeRouteReload, guard));
    click(); click(); expect(reload).not.toHaveBeenCalled();
    window.removeEventListener(beforeRouteReload, guard);
    sessionStorage.setItem("synthetic-session", "test-only");
    click(); expect(reload).toHaveBeenCalledOnce();
    expect(router.currentRoute.value.path).toBe("/");
    expect(sessionStorage.getItem("synthetic-session")).toBe("test-only");
  });
  it("can refresh the initial deep link before an app is mounted, without a retry loop", async () => {
    const { router, reload } = fixture();
    await expect(router.push("/practice?courseId=a#system-content")).rejects.toThrow();
    expect(reload).not.toHaveBeenCalled();
    (document.querySelector(".secondary-action") as HTMLButtonElement).click();
    expect(reload).toHaveBeenCalledOnce();
  });
});
