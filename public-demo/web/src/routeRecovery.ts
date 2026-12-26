import { isNavigationFailure, type Router } from "vue-router";
import "./routeRecovery.css";

export const beforeRouteReload = "os-agent:before-route-reload";
export const checkBuildVersion = "os-agent:check-build-version";

function appendReloadControls(actions: HTMLElement, message: HTMLElement, initial: boolean, reloadPage: () => void) {
  const reload = document.createElement("button");
  reload.type = "button";
  reload.className = "secondary-action";
  reload.textContent = "刷新当前页";
  let confirmed = initial;
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "secondary-action";
  cancel.textContent = "先不刷新";
  cancel.hidden = true;
  cancel.addEventListener("click", () => {
    confirmed = false; reload.textContent = "刷新当前页"; cancel.hidden = true;
    message.textContent = "已取消刷新，当前页面和输入仍保留。请先保存作答。";
    reload.focus();
  });
  reload.addEventListener("click", () => {
    if (!confirmed) {
      confirmed = true;
      message.textContent = "刷新会重新打开当前页面，尚未保存的输入可能丢失。请确认作答已保存。";
      reload.textContent = "已保存，确认刷新"; cancel.hidden = false;
      return;
    }
    if (window.dispatchEvent(new Event(beforeRouteReload, { cancelable: true }))) reloadPage();
  });
  actions.append(reload, cancel);
}

/** Keep the existing workspace mounted when a lazy route cannot load. */
export function installRouteRecovery(router: Router, reloadPage = () => window.location.reload()): () => void {
  let pendingPath: string | null = null;
  let panel: HTMLElement | null = null;
  let retrying = false;
  let updatePanel = false, disposed = false, dismissedVersion = "", lastChecked = 0;
  let request: AbortController | null = null;
  const currentVersion = document.querySelector('meta[name="os-build-version"]')?.getAttribute("content");
  const clear = () => { panel?.remove(); panel = null; retrying = false; updatePanel = false; };
  async function checkVersion(force = false) {
    if (!currentVersion || disposed || request || !force && Date.now() - lastChecked < 30_000) return;
    lastChecked = Date.now();
    const controller = new AbortController(); request = controller;
    const timeout = window.setTimeout(() => controller.abort(), 4000);
    try {
      const response = await fetch(`${import.meta.env.BASE_URL}build-version.json`,
        {cache:"no-store", credentials:"omit", signal:controller.signal});
      if (!response.ok) return;
      const data: unknown = await response.json();
      if (!data || typeof data !== "object" || !("version" in data) || typeof data.version !== "string"
        || !/^[a-f0-9]{16}$/.test(data.version) || data.version === currentVersion
        || data.version === dismissedVersion || disposed || panel) return;
      const version = data.version;
      panel = document.createElement("section"); updatePanel = true;
      panel.className = "route-recovery route-update";
      panel.setAttribute("role", "status"); panel.setAttribute("aria-live", "polite");
      const title = document.createElement("h2"); title.textContent = "页面已更新";
      const message = document.createElement("p");
      message.textContent = "当前页面仍可继续使用。请先保存作答，再刷新到新版。";
      const actions = document.createElement("div"); actions.className = "route-recovery-actions";
      appendReloadControls(actions, message, false, reloadPage);
      const dismiss = document.createElement("button"); dismiss.type = "button";
      dismiss.textContent = "关闭提示";
      dismiss.addEventListener("click", () => { dismissedVersion = version; clear(); });
      actions.append(dismiss); panel.append(title, message, actions); document.body.prepend(panel);
    } catch {
      // Offline or malformed metadata is not evidence that this page is outdated.
    } finally {
      window.clearTimeout(timeout);
      if (request === controller) request = null;
    }
  }
  const checkOnFocus = () => { void checkVersion(); };
  const checkOnRequest = () => { void checkVersion(true); };
  const checkOnVisible = () => { if (document.visibilityState === "visible") void checkVersion(); };
  window.addEventListener("focus", checkOnFocus);
  window.addEventListener(checkBuildVersion, checkOnRequest);
  document.addEventListener("visibilitychange", checkOnVisible);
  window.addEventListener("vite:preloadError", checkOnRequest);
  void checkVersion();
  const stopBefore = router.beforeEach(to => { pendingPath = to.fullPath; });
  const stopAfter = router.afterEach((_to, _from, failure) => {
    if (!failure) { pendingPath = null; if (!updatePanel) clear(); void checkVersion(); }
  });
  const stopError = router.onError((_error, to) => {
    // A slow failed import must not replace feedback for a newer navigation.
    if (pendingPath !== to.fullPath) return;
    clear();
    const target = to.fullPath;
    const initial = router.currentRoute.value.matched.length === 0;
    panel = document.createElement("section");
    panel.className = "route-recovery";
    panel.setAttribute("role", "alert");
    panel.tabIndex = -1;
    const title = document.createElement("h2");
    title.textContent = "页面暂时没有加载成功";
    const message = document.createElement("p");
    message.textContent = "当前页面仍保留。网络恢复后可重试；若仍打不开，请先保存作答，再手动刷新当前页。";
    const actions = document.createElement("div");
    actions.className = "route-recovery-actions";
    const retry = document.createElement("button");
    retry.type = "button";
    retry.textContent = "重试打开";
    retry.addEventListener("click", async () => {
      if (retrying) return;
      retrying = true;
      retry.disabled = true;
      retry.textContent = "正在重试…";
      try {
        const failure = await (initial ? router.replace(target) : router.push(target));
        if (isNavigationFailure(failure)) {
          message.textContent = "跳转已取消，当前页面内容仍保留。";
        }
      } catch {
        // onError presents a fresh, usable retry panel; never clear account state.
      } finally {
        retrying = false;
        retry.disabled = false;
        retry.textContent = "重试打开";
      }
    });
    actions.append(retry);
    // Browsers cache failed module imports. A manual document reload clears that
    // cache; retain the current URL and storage, and never auto-refresh live work.
    appendReloadControls(actions, message, initial, reloadPage);
    panel.append(title, message, actions);
    document.body.prepend(panel);
    panel.focus();
  });
  return () => {
    disposed = true; request?.abort();
    window.removeEventListener("focus", checkOnFocus);
    window.removeEventListener(checkBuildVersion, checkOnRequest);
    document.removeEventListener("visibilitychange", checkOnVisible);
    window.removeEventListener("vite:preloadError", checkOnRequest);
    stopBefore(); stopAfter(); stopError(); clear();
  };
}
