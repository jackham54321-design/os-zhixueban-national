/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_SCHOOL_FINAL_ENABLED?: string;
  readonly VITE_SCHOOL_FINAL_COURSE_ID?: string;
  readonly VITE_API_PREFIX?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
