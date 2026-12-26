// Isolated public-example component review; never imported by the production app.
import { createApp } from "vue";
import ExamVerificationReview from "./components/ExamVerificationReview.vue";
import "./style.css";
import "./exam408Learning.css";
import "./exam408Training.css";

createApp(ExamVerificationReview).mount("#app");
