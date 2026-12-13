import type { App } from "vue";
import { freshLayoutKey } from "./uiPreferences";
import "./freshLayout.css";

export function installFreshLayout(app: App) {
  document.documentElement.classList.add("fresh-layout");
  app.provide(freshLayoutKey, true);
}
