# OS 智学伴
面向高校专业课的私人 AI 教师 · 第九届传智杯 AI WEB 网页开发挑战赛

[登录学习](https://os.uplinkwolf.cn/learn) · [免登录体验](https://os.uplinkwolf.cn/welcome/) · [作品介绍](docs/about/index.html)

## 从一个判断开始

导航程序算出了新的路线，播报线程也会跟着向前执行一步吗？打开[线程课](https://os.uplinkwolf.cn/learn/points/KP-02-043?courseId=8983cfa6-07d5-438c-8eba-b3f2b91a4398&stageId=STG-02-2&pathType=beginner)，让 P1 写入数据，再执行一步，观察 P2 的书签。猜错时，把预测和模拟结果交给助教，确认问题后再发送。读完提示，关掉助教，换一道题独立判断。

**离线先试**　直接打开 [docs/index.html](docs/index.html)。保留调度示例并点“逐步核对”，观察第二步发生了什么。此页只用浏览器内的确定性算法。要在本机运行三节合成示例课，请按 [public-demo/README.md](public-demo/README.md) 操作。它保留了此前公开的本机教学样例，与正式站的产品源码分开放置。

## 从 AI 助教工作台开始

在[正式站](https://os.uplinkwolf.cn/welcome)查看合成手写示例。登录课程后，选择拍题、推演、陪练、答疑或学习规划。课内点“就本课问助教”可编辑问题再发送，有引用时可核对第一条展开的课程原文。2026 年 12 月 26 日，分页课单次实测返回 5 条引用，站内预留 ¥0.109254，未单独核销。该次体验不并入 12 月 23 日的统计。

正式前端构建为 `dc3f0f6d9da1ab2d`，对应开发提交 `9dcd90f`、代码投影 `ccb1db9bf55946355d3b6e950e8611df37bf01f2`。交付标签为 `aiweb-20261226-pathb2-final`。恢复全量课程需另行授权的输入。

## 任选一章

初学 8 章的 64 个知识点、408 的 42 个知识点和期末复习的 25 个重点共用 67 节结构化课程。考研路线复用 39 节，增加 3 节。期末重点复用免打字自测。参见 [课程注册表](web/src/a2/unitRegistry.ts) 和 [概念图解](web/src/components/UnitConceptVisual.vue)。

课程输入独立提供时，前端验收基准为 138 个测试文件、1,357 项测试和 776 个构建文件。公开示例仍是单独的合成演示，不能替代完整课程输入。

## 怎么核对结果

- [课程结构](web/src/a2/a2ProcessUnit.ts)、[自测与错因](web/src/components/ZeroTypingCheck.vue)、[双视图状态引擎](web/src/visuals/processThreadEngine.ts) 与 [助教入口](web/src/components/GlobalCourseAgent.vue) 串起预测、解释和独立变式。
- [后端教学服务](backend/src/os_agent_system/modules/qa/course_agent_service.py) 处理课程范围和工具调用。[审计并发测试](backend/tests/test_denial_audit_concurrency.py) 覆盖学习位置更新与拒绝审计的锁竞争。
- 模拟手写图片在 [samples/](samples/)。正式站登录并确认使用图像后，先传 paging.png，再传 correct.png。请勿上传真实个人信息。
- 12 月 23 日在原前端 `65b8bbac643aa29c` 的两课脚本中，10/10 轮在 180 秒内完成，20/20 次回答返回。课程引用在全局问答中出现 10/10 次，在自测转入的问答中出现 3/10 次。普通提示挑战 4/5 直接给出答案，锁定账号的受限请求返回 HTTP 403。计时、识别和机制核验详见作品介绍。尚无学生群体学习增益结论。

## 版本与资料边界

[开发沿革](HISTORY.md) 记录早期开发缺口。公开历史沿用本地公开副本 653fbf2 的演进顺序，个人提交身份统一为团队署名。原始提交和投影提交见 [reproduction/revisions.json](reproduction/revisions.json)。全课统一版本 `0193929`，构建 `65a13d54d319c1cc`。原样课集成为 `3d78380`，独立审计修复为 `24759bf`。正式后端基于 12 月 20 日的 `0a6e35662d11c5db` 仅应用两个文件的补丁，指纹为 `1e75307fe75ab9e9`。开发分支包含其他未部署功能。

根目录 web 和 backend 保留产品实现。试题、课程材料和受限示意图另行管理。此仓库没有课程库、真实用户数据、访问凭据或可直接部署的生产配置。单独下载即可运行离线推演和公开示例。**精确还原全部课程构建还需获得授权的输入**，文件路径与 SHA-256 见 [输入清单](reproduction/inputs.json)。已获授权者在全新解压副本运行以下命令，输入目录下应有 web、scripts 与 backend 子目录。前端复测会读入课程目录、图解规格和测试用课程数据。脚本仅从本地读取、先验哈希，不覆盖现有文件。补齐后的副本不得直接公开。

```sh
python3 reproduction/load_inputs.py /path/to/authorized-inputs --web-only
cd web
pnpm install --frozen-lockfile
pnpm exec vue-tsc --noEmit
pnpm exec vitest run
bash ../reproduction/build.sh
```

Windows 用户可用 Git Bash。构建选择 production-r16，测试使用本机模拟。不要在正式数据库执行测试。上游第三方依赖的许可证随对应发行版提供。
