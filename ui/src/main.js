import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./App.vue";
import "./style.css";
import { applyTheme } from "./lib/theme";

applyTheme();   // before the first paint, so there is no flash of the wrong colours

createApp(App).use(createPinia()).mount("#app");

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
