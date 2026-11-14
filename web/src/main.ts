import { createApp } from "vue";
import App from "./App.vue";
import { createAppRouter } from "./router";
import { installRouteRecovery } from "./routeRecovery";
import "./style.css";
import "./systemFusion.css";
import "./learningBright.css";

const app = createApp(App);
const router = createAppRouter();
installRouteRecovery(router);
let mounted = false;
const mountOnce = () => {
  if (!mounted) { mounted = true; app.mount("#app"); }
};
router.afterEach((_to, _from, failure) => { if (!failure) mountOnce(); });
app.use(router);
// Initial lazy-import rejection must not leave an unhandled promise and a blank
// page. The independent recovery panel also works before Vue has mounted.
void router.isReady().then(mountOnce, () => {});
