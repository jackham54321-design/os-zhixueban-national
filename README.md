# OS 智学伴
上海海洋大学 · 智学内核

面向高校专业课的私人 AI 教师 · 第九届传智杯 AI WEB 网页开发挑战赛

技术架构：Vue 3、TypeScript 与 Three.js 负责课文和交互，FastAPI 与 PostgreSQL 管理课程权限、学习记录和核算。

[登录学习](https://os.uplinkwolf.cn/learn) · [免登录体验](https://os.uplinkwolf.cn/welcome/) · [在线作品介绍](https://jackham54321-design.github.io/os-zhixueban-national/about/) · [在线免安装试算](https://jackham54321-design.github.io/os-zhixueban-national/)

## 从一个判断开始

导航程序算出了新的路线，播报线程也会跟着向前执行一步吗？打开[线程课](https://os.uplinkwolf.cn/learn/points/KP-02-043?courseId=8983cfa6-07d5-438c-8eba-b3f2b91a4398&stageId=STG-02-2&pathType=beginner)，让 P1 写入数据，再执行一步，观察 P2 的书签。猜错时，把预测和模拟结果交给助教，确认问题后再发送。读完提示，关掉助教，换一道题独立判断。

**离线先试**　直接打开本地文件 `docs/index.html`。保留调度示例并点“逐步核对”，观察第二步发生了什么。此页只用浏览器内的确定性算法。要在本机运行三节合成示例课，请按 [public-demo/README.md](public-demo/README.md) 操作。它保留了此前公开的本机教学样例，与正式站的产品源码分开放置。

## 从 AI 助教工作台开始

在[正式站](https://os.uplinkwolf.cn/welcome)查看合成手写示例。登录课程后，选择拍题、推演、陪练、答疑或学习规划。课内点“就本课问助教”可编辑问题再发送，有引用时可核对第一条展开的课程原文。2026 年 12 月 26 日，分页课线上实测单次返回 5 条课程引用，首条原文自动展开（站内预留约 ¥0.11）。

正式站前端构建为 `dc3f0f6d9da1ab2d`。

## 任选一章

初学 8 章的 64 个知识点、408 的 42 个知识点和期末复习的 25 个重点共用 67 节结构化课程。考研路线复用 39 节，增加 3 节。期末重点复用免打字自测。参见 [课程注册表](web/src/a2/unitRegistry.ts) 和 [概念图解](web/src/components/UnitConceptVisual.vue)。

课程输入独立提供时，前端验收基准为 138 个测试文件、1,357 项测试和 776 个构建文件。公开示例仍是单独的合成演示，不能替代完整课程输入。

## 怎么核对结果

- [课程结构](web/src/a2/a2ProcessUnit.ts)、[自测与错因](web/src/components/ZeroTypingCheck.vue)、[双视图状态引擎](web/src/visuals/processThreadEngine.ts) 与 [助教入口](web/src/components/GlobalCourseAgent.vue) 串起预测、解释和独立变式。
- [后端教学服务](backend/src/os_agent_system/modules/qa/course_agent_service.py) 处理课程范围和工具调用。[审计并发测试](backend/tests/test_denial_audit_concurrency.py) 覆盖学习位置更新与拒绝审计的锁竞争。
- 模拟手写图片在 [samples/](samples/)。正式站登录并确认使用图像后，先传 paging.png，再传 correct.png。请勿上传真实个人信息。
- 12 月 23 日，线程课和进程状态课的线上脚本各运行五轮；10/10 轮在 180 秒内完成，20/20 次回答返回。课程引用在全局问答中出现 10/10 次，在课内求助中出现 3/10 次。普通提示挑战 4/5 直接给出答案，正式测评锁定期间的受限请求返回 HTTP 403。计时、识别和机制核验详见作品介绍。

## 版本与资料边界

开发沿革与版本映射见 [HISTORY.md](HISTORY.md) 和 [reproduction/revisions.json](reproduction/revisions.json)，12 月 25 日 PostgreSQL 并发与接口专项测试通过 68/68。
离线演示下载后即可运行，重建全量课程需另行取得 [reproduction/inputs.json](reproduction/inputs.json) 所列 343 份输入文件的使用授权。
