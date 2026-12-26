# OS 智学伴
上海海洋大学 · 智学内核

面向高校专业课的私人 AI 教师 · 第九届传智杯 AI WEB 网页开发挑战赛

技术架构：Vue 3、TypeScript 与 Three.js 负责课文和交互，FastAPI 与 PostgreSQL 管理课程权限、学习记录和核算。

[登录学习](https://os.uplinkwolf.cn/learn) · [免登录体验](https://os.uplinkwolf.cn/welcome/) · [在线作品介绍](https://jackham54321-design.github.io/os-zhixueban-national/about/) · [在线免安装试算](https://jackham54321-design.github.io/os-zhixueban-national/) · [数据结构迁移示例](https://jackham54321-design.github.io/os-zhixueban-national/ds-demo/)

## 从一个判断开始

导航程序算出了新的路线，播报线程也会跟着向前执行一步吗？打开[线程课](https://os.uplinkwolf.cn/learn/points/KP-02-043?courseId=8983cfa6-07d5-438c-8eba-b3f2b91a4398&stageId=STG-02-2&pathType=beginner)，让 P1 写入数据，再执行一步，观察 P2 的书签。猜错时，把预测和模拟结果交给助教，确认问题后再发送。读完提示，关掉助教，换一道题独立判断。

**离线先试**　直接打开本地文件 `docs/index.html`。保留调度示例并点“逐步核对”，观察第二步发生了什么。此页只用浏览器内的确定性算法。要在本机运行三节合成示例课，请按 [public-demo/README.md](public-demo/README.md) 操作。它保留了此前公开的本机教学样例，与正式站的产品源码分开放置。

## 从 AI 助教工作台开始

在[正式站](https://os.uplinkwolf.cn/welcome)查看合成手写示例。登录课程后，选择拍题、推演、陪练、答疑或学习规划。课内点“就本课问助教”可编辑问题再发送，有引用时可核对第一条展开的课程原文。2026 年 12 月 26 日，分页课线上实测单次返回 5 条课程引用，首条原文自动展开（站内预留约 ¥0.11）。

正式站前端构建为 `dc3f0f6d9da1ab2d`。

## 任选一章

初学 8 章的 64 个知识点、408 的 42 个知识点和期末复习的 25 个重点共用 67 节结构化课程。考研路线复用 39 节，增加 3 节。期末重点复用免打字自测。参见 [课程注册表](web/src/a2/unitRegistry.ts) 和 [概念图解](web/src/components/UnitConceptVisual.vue)。

课程输入独立提供时，前端验收基准为 138 个测试文件、1,357 项测试和 776 个构建文件。公开示例仍是单独的合成演示，不能替代完整课程输入。

## 面向高校专业课程：四层复用范式与混合图谱检索

**课程是数据，验证是插件，自适应是同一个闭环。** 课程知识层提供讲义、题卡与先修图，学科验证插件层逐步复算，证据自适应决策层按作答选题和安排复测，受控生成与治理层负责授权、引文核对与教师审核。开放论证题保留原文依据与人工审核。

| 运行范围 | 可以验证什么 |
| --- | --- |
| [线上完整运行](https://os.uplinkwolf.cn/learn) | 《操作系统》67 节全路线与 AI 助教工作台。 |
| [即点即试 · 离线迁移示例](https://jackham54321-design.github.io/os-zhixueban-national/ds-demo/) | 《数据结构》由原创 Markdown 编译成单文件，无需后端。广度优先搜索选“没把握”可回看栈与队列，答对则进阶。非线上正式站功能。 |
| 本地跨课原型 | 数据结构、操作系统、计算机网络、计算机组成原理共 8 节样例。开启跨课建议，轮转答错时先查队列练习记录。[对照五种下一步](https://jackham54321-design.github.io/os-zhixueban-national/about/#transfer)。 |

[线上陪练](backend/src/os_agent_system/modules/qa/tutor_practice.py)与[跨课课堂](backend/src/os_agent_system/course_kit/classroom.py)直接调用 [course_kit](backend/src/os_agent_system/course_kit/__init__.py) 的 `route` 和 `progress`。[tutor_lenses.py](backend/src/os_agent_system/modules/qa/tutor_lenses.py) 复用 `Lens`、`Probe` 定义对照与题卡。[course_pack.py](scripts/dev/course_pack.py) 经 [pack.py](backend/src/os_agent_system/course_kit/pack.py) 把同一规则编进 HTML，[course_studio.py](scripts/dev/course_studio.py) 运行本地跨课课堂。

<a id="course-studio"></a>

**本地复现**　把评审包 05 内的 `data-structures.md`、`courses.json` 放到仓库根目录。用 Python 3.12–3.14 分别执行下列命令。第一条只用标准库，输出文件须为新文件。第二条用 uv 启动，打开 <http://127.0.0.1:4416>，默认不调用模型。

```sh
python3 scripts/dev/course_pack.py --notes data-structures.md --out ds.html
uv run --no-project --with fastapi --with uvicorn python scripts/dev/course_studio.py serve courses.json
```

**线上检索**　[权限封印三路混合检索](backend/src/os_agent_system/modules/qa/course_agent_hybrid.py)用 [RRF](backend/src/os_agent_system/modules/qa/course_agent_retrieval.py) 融合篇级 BM25、分块 BM25 和[本地 BGE 原精度 ONNX 向量](backend/src/os_agent_system/modules/qa/onnx_semantic_model.py)排名，范围指纹绑定权限与内容。[强类型课程知识图谱](backend/src/os_agent_system/modules/qa/course_agent_graph.py)从 PostgreSQL `knowledge_relations` 及期末回看链接按权限即时构建，区分先修 `prerequisite`、推荐 `recommended_before`、回看 `review_link`。符合条件的初学先修、初学或期末回看请求最多扩展 2 跳，不挤出或重排原文。学生点开经核验的出处即可逐字核对。

## 怎么核对结果

- [课程结构](web/src/a2/a2ProcessUnit.ts)、[自测与错因](web/src/components/ZeroTypingCheck.vue)、[双视图状态引擎](web/src/visuals/processThreadEngine.ts) 与 [助教入口](web/src/components/GlobalCourseAgent.vue) 串起预测、解释和独立变式。
- [后端教学服务](backend/src/os_agent_system/modules/qa/course_agent_service.py) 处理课程范围和工具调用。[审计并发测试](backend/tests/test_denial_audit_concurrency.py) 覆盖学习位置更新与拒绝审计的锁竞争。
- 模拟手写图片在 [samples/](samples/)。正式站登录并确认使用图像后，先传 paging.png，再传 correct.png。请勿上传真实个人信息。
- 12 月 23 日，线程课和进程状态课的线上脚本各运行五轮；10/10 轮在 180 秒内完成，20/20 次回答返回。课程引用在全局问答中出现 10/10 次，在课内求助中出现 3/10 次。普通提示挑战 4/5 直接给出答案，正式测评锁定期间的受限请求返回 HTTP 403。计时、识别和机制核验详见作品介绍。

## 版本与资料边界

开发沿革与版本映射见 [HISTORY.md](HISTORY.md) 和 [reproduction/revisions.json](reproduction/revisions.json)，12 月 25 日 PostgreSQL 并发与接口专项测试通过 68/68。
离线演示下载后即可运行，重建全量课程需另行取得 [reproduction/inputs.json](reproduction/inputs.json) 所列 343 份输入文件的使用授权。
