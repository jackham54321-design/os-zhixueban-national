import { isNavigationFailure, type Router } from "vue-router";
import "./routeRecovery.css";

export const beforeRouteReload = "os-agent:before-route-reload";

/** Keep the existing workspace mounted when a lazy route cannot load. */
export function installRouteRecovery(router: Router, reloadPage = () => window.location.reload()): () => void {
  let pendingPath: string | null = null;
  let panel: HTMLElement | null = null;
  let retrying = false;
  const clear = () => { panel?.remove(); panel = null; retrying = false; };
  const stopBefore = router.beforeEach(to => { pendingPath = to.fullPath; });
  const stopAfter = router.afterEach((_to, _from, failure) => {
    if (!failure) { pendingPath = null; clear(); }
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
    const reload = document.createElement("button");
    reload.type = "button";
    reload.className = "secondary-action";
    reload.textContent = "刷新当前页";
    let refreshConfirmed = initial;
    const cancelReload = document.createElement("button");
    cancelReload.type = "button";
    cancelReload.className = "secondary-action";
    cancelReload.textContent = "先不刷新";
    cancelReload.hidden = true;
    cancelReload.addEventListener("click", () => {
      refreshConfirmed = false;
      reload.textContent = "刷新当前页";
      cancelReload.hidden = true;
      message.textContent = "已取消刷新，当前页面和输入仍保留。请先保存作答。";
      reload.focus();
    });
    reload.addEventListener("click", () => {
      if (!refreshConfirmed) {
        refreshConfirmed = true;
        message.textContent = "刷新会重新打开当前页面，尚未保存的输入可能丢失。请确认作答已保存。";
        reload.textContent = "已保存，确认刷新";
        cancelReload.hidden = false;
        return;
      }
      if (!window.dispatchEvent(new Event(beforeRouteReload, { cancelable: true }))) return;
      reloadPage();
    });
    actions.append(reload, cancelReload);
    panel.append(title, message, actions);
    document.body.prepend(panel);
    panel.focus();
  });
  return () => { stopBefore(); stopAfter(); stopError(); clear(); };
}
