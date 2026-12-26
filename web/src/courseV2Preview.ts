import { createApp } from "vue";
import CourseV2Preview from "./components/CourseV2Preview.vue";
import "./courseV2Preview.css";
import "./courseFusion.css";

// Separate local review entry. Do not import into the production app/router.
createApp(CourseV2Preview).mount("#course-v2-preview");
