#!/bin/bash
set -euo pipefail
unset VITE_PROCESS_THREAD_PILOT
export VITE_API_PREFIX='' VITE_GLOBAL_COURSE_AGENT=true VITE_OS_MOTION_STUDIO=true VITE_OS_API_CONTRACT=production-r16 VITE_SCHOOL_FINAL_COURSE_ID=8983cfa6-07d5-438c-8eba-b3f2b91a4398 VITE_SCHOOL_FINAL_ENABLED=true VITE_SCHOOL_FINAL_TOPIC_PROGRESS=false VITE_TEACHER_FINAL_PROGRESS=false VITE_COURSE_LIBRARY=false
node node_modules/vite/bin/vite.js build --base=/ --outDir dist-national
cat dist-national/build-version.json
