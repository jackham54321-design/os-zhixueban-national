import { createApp } from "vue";
import App from "./App.vue";
import { createAppRouter } from "./router";
import { installRouteRecovery } from "./routeRecovery";
import { loadMathEngine } from "./mathTextDirective";
import "./style.css";
import "./systemFusion.css";
import "./learningBright.css";
import { installFreshLayout } from "./freshLayout";

const app = createApp(App);
installFreshLayout(app);
const router = createAppRouter();
installRouteRecovery(router);
// On a course route, fetch math support alongside navigation; never hold a
// lesson or an error/recovery screen hostage to this optional dependency.
router.beforeEach(to => {
  if (to.path.startsWith("/learn")) void loadMathEngine().catch(() => undefined);
});
let mounted = false;
const mountOnce = () => {
  if (!mounted) { mounted = true; app.mount("#app"); }
};
// Leave the router's app.runWithContext before mounting. Otherwise inject()
// on a cold route skips ancestor providers such as the motion preference.
router.afterEach((_to, _from, failure) => { if (!failure && !mounted) queueMicrotask(mountOnce); });
app.use(router);
// Initial lazy-import rejection must not leave an unhandled promise and a blank
// page. The independent recovery panel also works before Vue has mounted.
void router.isReady().then(mountOnce, () => {});
