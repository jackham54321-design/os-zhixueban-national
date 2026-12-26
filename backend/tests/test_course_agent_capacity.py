from __future__ import annotations

import asyncio
import threading
from contextvars import ContextVar

import pytest
from fastapi import FastAPI, HTTPException, Request

from os_agent_system import main as application
from os_agent_system.core.config import Settings
from os_agent_system.core.database import Database
from os_agent_system.main import create_app
from os_agent_system.modules.qa import course_agent_api


def _request(app: FastAPI) -> Request:
    return Request({"type": "http", "app": app, "method": "POST", "path": "/", "headers": []})


async def _wait(event: threading.Event) -> None:
    async with asyncio.timeout(3):
        while not event.is_set():
            await asyncio.sleep(0.005)


def test_cancelled_running_work_keeps_capacity_until_worker_finishes(monkeypatch):
    monkeypatch.setattr(course_agent_api, "_MODEL_WORKERS", 1)
    monkeypatch.setattr(course_agent_api, "_MODEL_OUTSTANDING", 1)
    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def blocked():
        started.set()
        try:
            assert release.wait(3)
            return {"status": "completed"}
        finally:
            finished.set()

    async def scenario():
        app = FastAPI()
        request = _request(app)
        first = asyncio.create_task(course_agent_api._call_model(request, blocked))
        try:
            await _wait(started)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            with pytest.raises(HTTPException) as error:
                await course_agent_api._call_model(request, lambda: {"unexpected": True})
            assert error.value.status_code == 503
            assert error.value.detail == {"code": "global_qa_temporarily_unavailable"}
            release.set()
            await _wait(finished)
            async with asyncio.timeout(3):
                while True:
                    try:
                        result = await course_agent_api._call_model(request, lambda: {"ok": True})
                        break
                    except HTTPException as error:
                        assert error.status_code == 503
                        await asyncio.sleep(0.005)
            assert result == {"ok": True}
        finally:
            release.set()
            app.state.global_qa_workers[0].shutdown(wait=True, cancel_futures=True)

    asyncio.run(scenario())


def test_cancelled_queued_work_never_reaches_provider(monkeypatch):
    monkeypatch.setattr(course_agent_api, "_MODEL_WORKERS", 1)
    monkeypatch.setattr(course_agent_api, "_MODEL_OUTSTANDING", 2)
    started, release, queued_ran = threading.Event(), threading.Event(), threading.Event()

    def blocked():
        started.set()
        assert release.wait(3)
        return {"first": True}

    def queued():
        queued_ran.set()
        return {"queued": True}

    async def scenario():
        app = FastAPI()
        request = _request(app)
        first = asyncio.create_task(course_agent_api._call_model(request, blocked))
        second = None
        try:
            await _wait(started)
            second = asyncio.create_task(course_agent_api._call_model(request, queued))
            await asyncio.sleep(0)
            with pytest.raises(HTTPException) as error:
                await course_agent_api._call_model(request, lambda: {"unexpected": True})
            assert error.value.status_code == 503
            second.cancel()
            with pytest.raises(asyncio.CancelledError):
                await second
            # asyncio propagates cancellation to the underlying concurrent future.
            await asyncio.sleep(0.05)
            third = asyncio.create_task(
                course_agent_api._call_model(request, lambda: {"third": True})
            )
            await asyncio.sleep(0)
            release.set()
            assert await first == {"first": True}
            assert await third == {"third": True}
            assert not queued_ran.is_set()
        finally:
            release.set()
            app.state.global_qa_workers[0].shutdown(wait=True, cancel_futures=True)

    asyncio.run(scenario())


def test_shutdown_waits_for_running_qa_before_closing_gateway_and_database(monkeypatch):
    monkeypatch.setattr(course_agent_api, "_MODEL_WORKERS", 1)
    started, release = threading.Event(), threading.Event()
    events: list[str] = []

    class Gateway:
        def close(self):
            events.append("gateway_closed")

    def blocked():
        started.set()
        assert release.wait(3)
        events.append("worker_finished")
        return {"ok": True}

    async def scenario():
        settings = Settings(_env_file=None, environment="test", database_url="sqlite:///:memory:")
        database = Database(settings.database_url)
        app = create_app(settings=settings, database=database)
        app.state.model_gateway = Gateway()
        monkeypatch.setattr(database.engine, "dispose", lambda: events.append("database_closed"))
        timer = threading.Timer(0.1, release.set)
        try:
            async with app.router.lifespan_context(app):
                task = asyncio.create_task(course_agent_api._call_model(_request(app), blocked))
                await _wait(started)
                timer.start()
            assert await task == {"ok": True}
            assert events == ["worker_finished", "gateway_closed", "database_closed"]
        finally:
            release.set()
            if timer.is_alive():
                timer.join()

    asyncio.run(scenario())


def test_executor_shutdown_rejects_without_leaking_admission():
    class ClosedExecutor:
        def submit(self, *_args):
            raise RuntimeError("executor already shut down")

    async def scenario():
        app = FastAPI()
        admission = threading.BoundedSemaphore(1)
        app.state.global_qa_workers = (ClosedExecutor(), admission)
        with pytest.raises(HTTPException) as error:
            await course_agent_api._call_model(_request(app), lambda: {"unexpected": True})
        assert error.value.status_code == 503
        assert admission.acquire(blocking=False)
        admission.release()

    asyncio.run(scenario())


def test_worker_preserves_each_request_context():
    request_id: ContextVar[str] = ContextVar("synthetic_request_id")

    async def scenario():
        app = FastAPI()
        request = _request(app)
        try:
            request_id.set("first")
            first = await course_agent_api._call_model(request, lambda: {"id": request_id.get()})
            request_id.set("second")
            second = await course_agent_api._call_model(request, lambda: {"id": request_id.get()})
            assert first == {"id": "first"}
            assert second == {"id": "second"}
        finally:
            app.state.global_qa_workers[0].shutdown(wait=True, cancel_futures=True)

    asyncio.run(scenario())


def test_stuck_worker_does_not_block_lifespan_or_close_live_resources(monkeypatch):
    monkeypatch.setattr(course_agent_api, "_MODEL_WORKERS", 1)
    monkeypatch.setattr(application, "_QA_SHUTDOWN_GRACE_SECONDS", 0.05)
    started, release, disposed = threading.Event(), threading.Event(), threading.Event()
    events: list[str] = []

    class Gateway:
        def close(self):
            events.append("gateway_closed")

    def blocked():
        started.set()
        assert release.wait(3)
        events.append("worker_finished")
        return {"ok": True}

    async def scenario():
        settings = Settings(_env_file=None, environment="test", database_url="sqlite:///:memory:")
        database = Database(settings.database_url)
        app = create_app(settings=settings, database=database)
        app.state.model_gateway = Gateway()

        def dispose():
            events.append("database_closed")
            disposed.set()

        monkeypatch.setattr(database.engine, "dispose", dispose)
        try:
            before = asyncio.get_running_loop().time()
            async with app.router.lifespan_context(app):
                task = asyncio.create_task(course_agent_api._call_model(_request(app), blocked))
                await _wait(started)
            assert asyncio.get_running_loop().time() - before < 1
            assert events == []
            release.set()
            assert await task == {"ok": True}
            await _wait(disposed)
            assert events == ["worker_finished", "gateway_closed", "database_closed"]
        finally:
            release.set()

    asyncio.run(scenario())
