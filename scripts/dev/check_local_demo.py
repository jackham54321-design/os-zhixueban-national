"""In-process smoke test of the actual offline HTTP application."""

from fastapi.testclient import TestClient
from local_course import EMAIL, LESSONS


def require(condition, step):
    if not condition:
        raise SystemExit(f"本机自检未通过 · {step}")


def check(app, password):
    def data(response):
        require(response.status_code in (200, 201), f"{response.request.url.path} · HTTP {response.status_code}")
        return response.json()

    with TestClient(app, base_url="http://127.0.0.1") as client:
        require(client.get("/learn", headers={"host": "other.invalid"}).status_code == 403, "主机检查")
        require(client.get("/learn", headers={"origin": "https://other.invalid"}).status_code == 403,
                "来源检查")
        require(client.post("/api/v1/auth/register").status_code == 403, "禁止注册")
        require(client.get("/api/v1/learning/overview").status_code in (401, 403), "匿名访问")
        require(client.post("/api/local/guest").status_code == 403, "拒绝无来源登录")
        headers = {"origin": "http://127.0.0.1", "x-local-course": "start"}
        require(client.post("/api/local/guest", headers={**headers, "origin": "https://other.invalid"}).status_code == 403, "拒绝外站登录")
        require(data(client.post("/api/local/guest", headers=headers))["roles"] == ["student"], "示例入口")
        data(client.get("/api/v1/system/capabilities"))
        login = data(client.post("/api/v1/auth/login", json={"email": EMAIL, "password": password}))
        require(login["roles"] == ["student"], "学生权限")
        client.headers["Authorization"] = "Bearer " + login["access_token"]
        data(client.get("/api/v1/pilot/policy"))
        require(data(client.get("/api/v1/pilot/status"))["learning_access_allowed"], "学习权限")
        root = "/api/v1/learning/"
        courses = data(client.get(root + "overview"))
        require(len(courses) == 1 and len(courses[0]["stages"]) == len(LESSONS), "课程目录")
        course = courses[0]
        page = {key: course[key] for key in ("course_id", "content_version_id")}
        for i, lesson in enumerate(LESSONS, 1):
            point, stage = f"KP-{i:02}-001", f"STG-{i:02}-1"
            params = {"course_id": page["course_id"], "stage_source_id": stage}
            result = data(client.get(root + "knowledge-points/" + point, params=params))
            require(result["name"] == lesson[1] and len(result["teaching_blocks"]) == 3, point)
        agent = root + "global-qa/"
        policy = data(client.post(agent + "context", json={"page": page}))
        require(policy["tools_available"] and not policy["consented"], "助教工具")
        data(client.post(agent + "consent", json={
            "page": page, "notice_sha256": policy["notice_sha256"], "granted": True,
        }))
        require(data(client.post(agent + "context", json={"page": page}))["consented"], "工具授权")
        result = data(client.post(agent + "tools/solve", json={
            "page": page, "problem": {
                "kind": "paging", "address": 2055, "page_size": 1, "page_unit": "KB",
                "page_table": [{"page": 2, "frame": 5}],
            },
        }))
        require(result["facts"]["physical_address"] == 5127, "分页复算")
        session = data(client.post(root + "sessions", json={**page, "stage_source_id": "STG-01-1"}))
        assembly = data(client.post("/api/v1/stages/assemble", json={
            "session_id": session["id"], "stage_source_id": "STG-01-1",
        }))
        question = assembly["question_source_ids"][0]
        answer = LESSONS[0][-1][int(question[-2:]) - 1][2]
        attempt = data(client.post(root + f"sessions/{session['id']}/attempts", json={
            "client_event_id": "demo-local-check", "stage_attempt_id": assembly["stage_attempt_id"],
            "question_source_id": question, "response": answer,
        }))
        require(attempt["correct"], "练习评分")
        report = data(client.post("/api/v1/stages/evaluate", json={
            "session_id": session["id"], "stage_attempt_id": assembly["stage_attempt_id"],
        }))
        require(report["passed"], "阶段判定")
        require(app.state.settings.model_provider == "disabled", "模型已关闭")
        require(client.get("/learn").status_code == 200, "网页")
