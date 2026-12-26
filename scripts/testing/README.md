# 独立本地测试环境

这套环境仅运行后端/资料处理测试，不修改 `backend/.venv`、生产依赖锁或课程服务。
`requirements-test-py312.lock` 固定了当前后端开发依赖和资料测试所需的
numpy、Pillow、pypdfium2、python-docx、pypdf、reportlab，包含下载哈希。

2026-10-23第二批已将测试锁同步到当前后端锁的四包安全组合；其余60个测试依赖版本保持。
`dependency-env` 的64个第三方包与该锁一致，安装dry-run无需变更。原`test-env`保留作历史基线，
不要把它的旧HTTPX2版本当作当前源码的推荐环境。最新证据见
`outputs/20261023-prelaunch-remediation-batch02/test-lock-diff.json`、`verification.json`。

在项目根目录使用一个尚不存在的环境目录：

```sh
uv venv --python /opt/homebrew/bin/python3.12 .venv-test-py312
uv pip install --python .venv-test-py312/bin/python --require-hashes -r scripts/testing/requirements-test-py312.lock
uv pip install --python .venv-test-py312/bin/python --no-deps -e backend
uv pip check --python .venv-test-py312/bin/python
.venv-test-py312/bin/python scripts/testing/run_tests.py backend/tests scripts
```

最后一条安装本地项目的命令不可省略：部分恢复测试以 `python -I` 启动子进程，
会忽略 `PYTHONPATH`，需要这个隔离环境本身能够导入应用。安装不引入新业务依赖。
不要运行 `uv sync` 去改动正在服务的环境。

`run_tests.py`会剥离继承的业务/数据库/凭据环境变量，禁用真实后端`.env`加载，
并拒绝测试进程读取该文件。普通测试中的PG用例仍需专用socket/角色环境，不能
把跳过计作通过；本轮相应独立驱动及逐用例覆盖记录保留在下述目录。

本次实际环境与测试入口在
`outputs/20261023-prelaunch-baseline-batch01/`：

- `test-env`：原后端依赖加资料测试依赖，Python 3.12.14。
- `dependency-env`：同样环境，四个Python依赖为已完成本地验证的当前修复组合。
- `run_checks.py`：清除继承的生产/数据库/凭据环境变量后运行显式指定的测试；
  每次使用新检查名称，保留原失败日志。不要给它生产环境文件或真实数据库。
- `run_pg*.py`：当前任务的隔离PG验收入口；每次新建本机Unix socket集群，
  无TCP监听，运行完成停止并保留数据。不重放已有收据目录。

生产候选依赖锁与这个测试锁分开保存。不要把图片/PDF测试依赖加入生产环境。
锁文件更新须先从 `backend/uv.lock` 导出当前基线，再联合
`requirements-authoring.in` 解析；不能顺带升级全部后端依赖。
