# OS 智学伴

**[评委请先读 · 体验入口与账号](./00-评委请先读-体验入口与账号.txt)**　｜　[立即核对一道题](https://jackham54321-design.github.io/os-zhixueban-national/)　｜　[体验操作系统交互课](https://os.uplinkwolf.cn/welcome/)

第九届传智杯 · AI WEB 网页开发挑战赛 · 国赛 B 组

上海海洋大学 · 智学内核 · 个人参赛，负责课程设计、开发与验证

学生算错调度题时，最终答案只能告诉他算错了。OS 智学伴让他看见第一次分歧时有哪些进程就绪、各自还需运行多久，然后合上提示，独立完成一道新题。

## 先试一个反例

在线免安装试算见[在线体验](https://jackham54321-design.github.io/os-zhixueban-national/)。本机解压后直接打开 `docs/index.html`；页面在浏览器内计算，无需安装、登录或联网。保留示例并点「逐步核对」。

| 试什么 | 看什么 |
| --- | --- |
| CPU 调度 | 第 2 步，A 还剩 5，B 只需 4。示例作答全程符合 SJF，题目要求 SRTF。先选 B，再点「同样长」，看两条时间线怎样变化。 |
| 磁盘调度 | 清空方向，系统会要求补条件。填 UP 后比较 LOOK 和 SSTF。 |
| 进程同步 | B 执行 P 后信号量为负。沿队列继续，观察唤醒和运行的区别。 |

只有整份作答都符合另一条规则，才提示可能混用了算法。用「合上提示，换一道题」检验能否独立完成，换题后答案为空。新题首次排对后，再改一个条件检验判断。确认复练后，本浏览器会保留下一次练习的安排。到期重开同一页面即可继续。

## 运行带有学生账号的本机课程

需要 Python 3.12–3.14、[uv](https://docs.astral.sh/uv/getting-started/installation/)、[Node.js 24](https://nodejs.org/) 和 pnpm 11。可用 `npm install -g pnpm@11.9.0` 安装指定版本。首次准备需访问 Python 和 npm 软件包源。请解压至可写目录，Windows 建议使用较短路径。进入含 start.py 的根目录。

| 平台 | 首次启动 | 首次完整自检 |
| --- | --- | --- |
| Windows，已装 Python 3.14 和启动器 | `py -3.14 start.py` | `py -3.14 start.py --check` |
| macOS / Linux | `python3 start.py` | `python3 start.py --check` |

Windows 如用其他支持版本，可将 `py -3.14` 换成对应的 `python`。打开 <http://127.0.0.1:4401/learn>，点「进入示例课」。学生由本机服务创建，无需输入密码。也可以启动后先点「开始第一课」，读分页地址转换，完成练习。

1. 打开「问助教」，启用本机核对，进入「核对作业」。
2. 保留 LRU 示例。第 6 步才看见累计缺页数不同，回到第 5 步预测应该换出哪一页。
3. 查看两条规则的分歧，合上提示，换题自己算。还可试分页、银行家算法、调度和同步。

按 Ctrl+C 停止。端口冲突可加 `--port 4402` 并改用该端口。再次启动可加 `--skip-setup`，代码或依赖改动后请重新完整构建。访问时使用 127.0.0.1。每次启动在系统临时目录新建 SQLite 环境，旧文件可能保留。本机单人使用，请勿输入真实个人资料或开放到公网。

## 技术路径与复现边界

- **网页**使用 Vue 3、TypeScript、Vite 和 Three.js。[作业台](web/src/components/WorkDesk.vue)连接题型与复练。[推演引擎](web/src/workTraces.ts)供课程和免安装页共用，后者通过 `node web/build-practice.mjs` 生成。
- **服务**使用 FastAPI 和 SQLAlchemy。[本机入口](scripts/dev/local_demo.py)只监听回环地址，注入三节原创课与六道练习。服务端[作业核算](backend/src/os_agent_system/modules/qa/work_replay.py)与[教学工具](backend/src/os_agent_system/modules/qa/study_tools.py)承担可复算的判断。
- **课程助教**的[上下文](backend/src/os_agent_system/modules/qa/course_agent_context.py)、[检索](backend/src/os_agent_system/modules/qa/course_agent_retrieval.py)、[提示设计](backend/src/os_agent_system/modules/qa/course_agent_prompt.py)和[服务编排](backend/src/os_agent_system/modules/qa/course_agent_service.py)用于结合课程材料组织追问。模型生成的解释与算法核算分开。公开示例不调用模型，不能据此验证在线问答质量、图片识别或跨设备同步。
- **资料范围**见[历史映射](HISTORY.md)。保留公开源代码的真实演进，省略非公开教学资料、教学环境和学生数据。历史版本不一定能独立运行，请使用当前版本。公开交互课免登录，正式教学区的账号与本机体验学生不互通。

## 配置和验证

[变量示例](.env.example)列出本机演示设置，启动器自动配置，无需复制或填写密钥。依赖由 [Python 清单](backend/pyproject.toml)、[uv.lock](backend/uv.lock)、[前端清单](web/package.json) 和 [pnpm-lock.yaml](web/pnpm-lock.yaml) 锁定。首次启动执行锁定安装、类型检查和构建。`--check` 另验证登录、三课、核算、阶段测验及访问限制，验证后退出。

在根目录运行以下检查。请先完成一次完整自检。

```sh
pnpm --dir web exec vitest run
uv run --project backend --no-sync python -m pytest backend/tests
node web/build-practice.mjs --check
```
