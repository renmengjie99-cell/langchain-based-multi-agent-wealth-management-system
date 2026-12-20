"""FastAPI application: REST + SSE + static page.

Run locally:
    python -m uvicorn server.app:app --host 127.0.0.1 --port 8000
Then open http://127.0.0.1:8000/
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import BaseModel, ValidationError

from wealth_agent.config import WEB_DIR, Settings, get_settings
from wealth_agent.contracts import GoalInput
from wealth_agent.db import Store
from wealth_agent.graph import MAX_STEPS, build_companion_graph, build_graph
from wealth_agent.llm import make_llm
from wealth_agent.mock_agents import (
    StubAllocationAgent,
    StubCompanionAgent,
    StubGoalAgent,
    StubIntakeAgent,
    StubProfileAgent,
    StubScreeningAgent,
)
from wealth_agent.nodes.allocation import default_allocation_agent
from wealth_agent.nodes.companion import default_companion_agent
from wealth_agent.nodes.goals import default_goal_agent
from wealth_agent.nodes.intake import default_intake_agent
from wealth_agent.nodes.profile import default_profile_agent
from wealth_agent.nodes.screening import default_screening_agent
from wealth_agent.skill import load_skill
from wealth_agent.tools.companion_tools import rebalance_calc_impl

from .auth import (
    COOKIE_NAME,
    TOKEN_DAYS,
    ensure_default_users,
    issue_token,
    user_public,
    verify_password,
)
from .bus import Bus
from .companion import (
    now_iso,
    pending_companion_interrupts,
    resume_companion,
    start_companion,
)
from .report import render_report_html
from .runner import pump
from .scheduler import TriggerScheduler, fire_schedule_trigger


# ── request bodies ──
class CreateSessionBody(BaseModel):
    client_name: str = "页面客户"
    workflow_type: str = "quick_goal"


class RunBody(BaseModel):
    type: str = "input"
    payload: dict[str, Any] = {}


class ResumeBody(BaseModel):
    type: str = "resume"
    payload: dict[str, Any] = {}


class MarketEventBody(BaseModel):
    session_id: str | None = None
    trigger_type: str = "event"
    event_description: str = ""
    market_data: dict[str, Any] = {}
    trigger_id: str | None = None


class PortfolioBody(BaseModel):
    holdings: list[dict[str, Any]] = []
    target_weights: dict[str, float] | None = None
    threshold: float = 0.05


class TriggerBody(BaseModel):
    session_id: str
    kind: str = "schedule"
    frequency: str = "quarterly"
    rule: dict[str, Any] = {}


class LoginBody(BaseModel):
    username: str = ""
    password: str = ""


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message}},
    )


def _select_agents(settings: Settings) -> dict:
    """Real LLM agents when a key is configured, otherwise deterministic stubs."""
    if settings.fake_model or not settings.api_key:
        reason = "WEALTH_FAKE_MODEL=1" if settings.fake_model else "未设置 WEALTH_LLM_API_KEY"
        return {
            "goal": StubGoalAgent(),
            "intake": StubIntakeAgent(),
            "profile": StubProfileAgent(),
            "allocation": StubAllocationAgent(),
            "screening": StubScreeningAgent(),
            "companion": StubCompanionAgent(),
            "judge": None,
            "model_name": f"Stub 系列（离线演示：{reason}）",
        }
    return {
        "goal": default_goal_agent(settings),
        "intake": default_intake_agent(settings),
        "profile": default_profile_agent(settings),
        "allocation": default_allocation_agent(settings),
        "screening": default_screening_agent(settings),
        "companion": default_companion_agent(settings),
        "judge": make_llm(settings, judge=True),
        "model_name": settings.model,
    }


def _format_sse(event: dict) -> str:
    seq = event.get("seq", 0)
    data = json.dumps(event, ensure_ascii=False, default=str)
    return f"id: {seq}\nevent: {event.get('kind', 'message')}\ndata: {data}\n\n"


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        s = settings or get_settings()
        store = Store(s.db_path)
        try:
            agents = _select_agents(s)
            model_name = agents["model_name"]
        except Exception:
            store.close()
            raise
        meta, _ = load_skill("goal-quantification")
        app.state.settings = s
        app.state.store = store
        app.state.bus = Bus()
        app.state.running: set[str] = set()
        app.state.tasks: set[asyncio.Task] = set()
        app.state.companion_tasks: set[asyncio.Task] = set()
        app.state.model_name = model_name
        app.state.skill_meta = meta
        app.state.auth_required = bool(getattr(s, "auth_required", False))
        ensure_default_users(store)
        print(
            f"[wealth-agent] model={model_name} db={s.db_path} "
            f"checkpoint={s.checkpoint_path}",
            flush=True,
        )
        async with AsyncSqliteSaver.from_conn_string(str(s.checkpoint_path)) as saver:
            app.state.graph = build_graph(
                store,
                agents["goal"],
                checkpointer=saver,
                model_name=model_name,
                intake_agent=agents["intake"],
                profile_agent=agents["profile"],
                allocation_agent=agents["allocation"],
                screening_agent=agents["screening"],
                judge_llm=agents["judge"],
            )
            app.state.companion_graph = build_companion_graph(
                store,
                companion_agent=agents["companion"],
                checkpointer=saver,
                model_name=model_name,
                judge_llm=agents["judge"],
            )
            app.state.scheduler = TriggerScheduler(app)
            try:
                app.state.scheduler.start()
            except Exception as exc:  # scheduler must not block the app
                print(f"[wealth-agent] scheduler start failed: {exc}", flush=True)
            try:
                yield
            finally:
                try:
                    app.state.scheduler.shutdown()
                except Exception:
                    pass
                all_tasks = list(app.state.tasks) + list(app.state.companion_tasks)
                for task in all_tasks:
                    task.cancel()
                if all_tasks:
                    await asyncio.gather(*all_tasks, return_exceptions=True)
                store.close()

    app = FastAPI(title="LangChain 多智能体财富管理系统", version="0.5.0", lifespan=lifespan)

    # ── auth helpers / middleware (L5) ──
    PUBLIC_API = {"/api/health", "/api/auth/login", "/api/auth/logout", "/api/auth/me"}

    def _user_from_request(request: Request) -> dict | None:
        store: Store | None = getattr(app.state, "store", None)
        if store is None:
            return None
        token = request.cookies.get(COOKIE_NAME)
        if not token:
            auth_header = request.headers.get("authorization", "")
            if auth_header.lower().startswith("bearer "):
                token = auth_header[7:].strip()
        if not token:
            return None
        user = store.get_user_by_token(token)
        if not user:
            return None
        return {
            "id": user.get("id"),
            "username": user.get("username"),
            "role": user.get("role"),
            "display_name": user.get("display_name"),
        }

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        request.state.user = _user_from_request(request)
        if not getattr(app.state, "auth_required", False):
            return await call_next(request)
        path = request.url.path
        if path.startswith("/api/") and path not in PUBLIC_API:
            if request.state.user is None:
                return JSONResponse(
                    status_code=401,
                    content={"error": {"code": "unauthorized", "message": "请先登录"}},
                )
        return await call_next(request)

    def _advisor_denied(request: Request):
        if not getattr(request.app.state, "auth_required", False):
            return None
        user = getattr(request.state, "user", None)
        if user and user.get("role") == "advisor":
            return None
        return _err(403, "advisor_required", "该操作需要持牌顾问（advisor）角色")

    def _client_resume_allowed(pending_values: list, payload: dict) -> bool:
        if not pending_values:
            return True
        for item in pending_values:
            if not isinstance(item, dict):
                return False
            if item.get("kind") == "question":
                continue
            if item.get("gate") == "param_confirm":
                continue
            return False
        return True

    # ── helpers ──
    def _start_pump(app: FastAPI, sid: str, thread_id: str, graph_input) -> None:
        config = {
            "configurable": {"thread_id": thread_id},
            "recursion_limit": MAX_STEPS,
        }
        meta = app.state.skill_meta or {}
        task = asyncio.create_task(
            pump(
                app.state.graph,
                graph_input,
                config,
                sid,
                app.state.bus,
                app.state.store,
                model_name=app.state.model_name,
                skill_name=meta.get("name", "goal-quantification-engine"),
                skill_version=meta.get("version", "1.1.0"),
            )
        )
        app.state.running.add(sid)
        app.state.tasks.add(task)

        def _done(t: asyncio.Task, sid: str = sid) -> None:
            app.state.running.discard(sid)
            app.state.tasks.discard(t)

        task.add_done_callback(_done)

    async def _snapshot_view(app: FastAPI, session: dict) -> dict:
        sid = session["id"]
        thread_id = session.get("thread_id") or sid
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = await app.state.graph.aget_state(config)
        pending: list = []
        for task in snapshot.tasks or []:
            for intr in getattr(task, "interrupts", None) or ():
                pending.append(getattr(intr, "value", intr))
        values = snapshot.values or {}

        # Companion runs attached to this session (event / threshold / schedule).
        companion_runs = app.state.store.list_companion_runs(sid, limit=10)
        companion_pending: list = []
        for run, pend in await pending_companion_interrupts(app, sid):
            companion_pending.extend(pend)
        pending_all = list(pending) + list(companion_pending)
        companion_running = any(r.get("status") == "running" for r in companion_runs)

        artifacts: dict[str, dict] = {}
        for item in app.state.store.get_artifacts(sid):
            if item["name"] not in artifacts:
                artifacts[item["name"]] = {
                    "version": item["version"],
                    "status": item["status"],
                    "skill_id": item.get("skill_id"),
                    "skill_version": item.get("skill_version"),
                    "created_at": item["created_at"],
                    "data": item["data"],
                }

        if sid in app.state.running:
            status = "running"
        elif pending:
            kinds = {p.get("kind") for p in pending if isinstance(p, dict)}
            status = "waiting_user" if "question" in kinds else "waiting_approval"
        elif companion_pending:
            status = "waiting_approval"
        elif companion_running:
            status = "running"
        elif not values and not artifacts:
            status = "idle"
        elif values.get("failed_reason"):
            status = "failed"
        elif values.get("finalized"):
            status = "completed"
        else:
            status = session.get("status") or "idle"

        meta = app.state.skill_meta or {}
        return {
            "session_id": sid,
            "status": status,
            "workflow_type": session.get("workflow_type"),
            "model": app.state.model_name,
            "skill": {
                "name": meta.get("name"),
                "skill_id": meta.get("skill_id"),
                "version": meta.get("version"),
            },
            "next": list(snapshot.next or []),
            "pending_interrupts": pending_all,
            "last_seq": app.state.bus.last_seq(sid),
            "artifacts": artifacts,
            "compliance": values.get("compliance_result"),
            "failed_reason": values.get("failed_reason"),
            "companion_runs": companion_runs,
        }

    # ── routes ──
    @app.get("/api/health")
    async def health(request: Request):
        return {"ok": True, "model": request.app.state.model_name}

    @app.post("/api/auth/login")
    async def auth_login(request: Request, body: LoginBody):
        store: Store = request.app.state.store
        user = store.get_user_by_username((body.username or "").strip())
        if user is None or not verify_password(body.password or "", user["password_hash"]):
            return _err(401, "invalid_credentials", "用户名或密码错误")
        token = issue_token(store, user["id"])
        response = JSONResponse(content={"user": user_public(user)})
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=TOKEN_DAYS * 86400,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return response

    @app.post("/api/auth/logout")
    async def auth_logout(request: Request):
        token = request.cookies.get(COOKIE_NAME)
        if token:
            request.app.state.store.delete_auth_token(token)
        response = JSONResponse(content={"ok": True})
        response.delete_cookie(COOKIE_NAME, path="/")
        return response

    @app.get("/api/auth/me")
    async def auth_me(request: Request):
        return {
            "auth_required": bool(getattr(request.app.state, "auth_required", False)),
            "user": user_public(getattr(request.state, "user", None)),
        }

    @app.post("/api/sessions")
    async def create_session(request: Request, body: CreateSessionBody | None = None):
        b = body or CreateSessionBody()
        wf = b.workflow_type if b.workflow_type in ("quick_goal", "full_advisory") else "quick_goal"
        sid = request.app.state.store.create_session(
            b.client_name or "页面客户", {}, workflow_type=wf
        )
        return {"session_id": sid, "thread_id": sid, "workflow_type": wf}

    @app.post("/api/sessions/{sid}/run")
    async def run_session(sid: str, body: RunBody, request: Request):
        store: Store = request.app.state.store
        session = store.get_session(sid)
        if session is None:
            return _err(404, "session_not_found", f"找不到会话: {sid}")
        if sid in request.app.state.running:
            return _err(409, "session_busy", "该会话有正在运行的任务，请等待完成")

        payload = body.payload or {}
        goal_input_raw = payload.get("goal_input")
        text_raw = payload.get("text")
        workflow_type = session.get("workflow_type") or "quick_goal"

        if goal_input_raw is not None:
            try:
                input_model = GoalInput.model_validate(goal_input_raw)
            except ValidationError as exc:
                return _err(422, "validation_error", str(exc)[:1200])
            input_model = input_model.model_copy(update={"session_id": sid})
            store.save_message(
                sid,
                "user",
                json.dumps(input_model.model_dump(), ensure_ascii=False, indent=2),
            )
            initial_state = {
                "session_id": sid,
                "thread_id": session.get("thread_id") or sid,
                "workflow_type": workflow_type,
                "goal_input": input_model.model_dump(),
                "structured_input": True,
            }
        elif isinstance(text_raw, str) and text_raw.strip():
            text = text_raw.strip()
            store.save_message(sid, "user", text)
            initial_state = {
                "session_id": sid,
                "thread_id": session.get("thread_id") or sid,
                "workflow_type": workflow_type,
                "user_input": text,
                "structured_input": False,
            }
        else:
            return _err(
                400,
                "unsupported_input",
                "请提供 text（自然语言描述）或 goal_input（结构化输入）。",
            )

        _start_pump(request.app, sid, initial_state["thread_id"], initial_state)
        return JSONResponse(status_code=202, content={"accepted": True, "session_id": sid})

    @app.post("/api/sessions/{sid}/resume")
    async def resume_session(sid: str, body: ResumeBody, request: Request):
        store: Store = request.app.state.store
        session = store.get_session(sid)
        if session is None:
            return _err(404, "session_not_found", f"找不到会话: {sid}")
        if sid in request.app.state.running:
            return _err(409, "session_busy", "该会话有正在运行的任务，请等待完成")
        payload = body.payload or {}
        if not payload:
            return _err(400, "empty_payload", "resume 需要提供 payload，例如 {\"action\":\"approve\"}")

        thread_id = session.get("thread_id") or sid
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = await request.app.state.graph.aget_state(config)
        pending = [
            intr
            for task in (snapshot.tasks or [])
            for intr in (getattr(task, "interrupts", None) or ())
        ]
        user = getattr(request.state, "user", None)
        pending_values = [getattr(intr, "value", intr) for intr in pending]
        if pending:
            if sid in request.app.state.running:
                return _err(409, "session_busy", "该会话有正在运行的任务，请等待完成")
            if user:
                if user.get("role") != "advisor" and not _client_resume_allowed(pending_values, payload):
                    return _err(
                        403,
                        "advisor_required",
                        "该步骤为审批门，需要持牌顾问（advisor）角色操作",
                    )
                payload.setdefault("decided_by", user.get("display_name") or user.get("username"))
            _start_pump(request.app, sid, thread_id, Command(resume=payload))
            return JSONResponse(status_code=202, content={"accepted": True, "session_id": sid})

        # No pending interrupt on the main graph -> look at suspended companion runs.
        companion_pending = await pending_companion_interrupts(request.app, sid)
        if companion_pending:
            if user and user.get("role") != "advisor":
                return _err(
                    403, "advisor_required", "再平衡确认需要持牌顾问（advisor）角色操作"
                )
            if user:
                payload.setdefault("decided_by", user.get("display_name") or user.get("username"))
            run, _ = companion_pending[0]
            info = resume_companion(request.app, sid, run, payload)
            return JSONResponse(
                status_code=202,
                content={"accepted": True, "session_id": sid, "companion": info},
            )
        return _err(409, "no_pending_interrupt", "当前没有等待处理的中断（无需 resume）")

    @app.get("/api/sessions/{sid}/state")
    async def get_state(sid: str, request: Request):
        session = request.app.state.store.get_session(sid)
        if session is None:
            return _err(404, "session_not_found", f"找不到会话: {sid}")
        return await _snapshot_view(request.app, session)

    @app.get("/api/sessions/{sid}/events")
    async def events(sid: str, request: Request, replay: int = 0, after: int = 0):
        store: Store = request.app.state.store
        if store.get_session(sid) is None:
            return _err(404, "session_not_found", f"找不到会话: {sid}")
        bus: Bus = request.app.state.bus
        if replay:
            body = "".join(_format_sse(ev) for ev in bus.history(sid, after_seq=after))
            return Response(
                content=body,
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache"},
            )

        async def gen():
            last_sent = after
            header_id = request.headers.get("last-event-id")
            if header_id and header_id.isdigit():
                last_sent = max(last_sent, int(header_id))
            q = bus.subscribe(sid)
            try:
                yield "retry: 3000\n\n"
                for ev in bus.history(sid, after_seq=last_sent):
                    last_sent = max(last_sent, ev.get("seq", 0))
                    yield _format_sse(ev)
                while True:
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield "event: ping\ndata: {}\n\n"
                        continue
                    if ev.get("seq", 0) <= last_sent:
                        continue
                    last_sent = ev.get("seq", 0)
                    yield _format_sse(ev)
            finally:
                bus.unsubscribe(sid, q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    @app.get("/api/sessions")
    async def list_sessions(request: Request, limit: int = 20):
        return {"sessions": request.app.state.store.list_sessions(limit)}

    @app.get("/api/sessions/{sid}/artifacts")
    async def get_artifacts(sid: str, request: Request):
        if request.app.state.store.get_session(sid) is None:
            return _err(404, "session_not_found", f"找不到会话: {sid}")
        return {
            "session_id": sid,
            "artifacts": request.app.state.store.get_artifacts(sid),
        }

    @app.get("/api/sessions/{sid}/audit")
    async def get_audit(sid: str, request: Request):
        if request.app.state.store.get_session(sid) is None:
            return _err(404, "session_not_found", f"找不到会话: {sid}")
        return {
            "session_id": sid,
            "events": request.app.state.store.get_audit(sid),
        }

    # ── L4: dynamic companion triggers ──
    def _latest_advisory_session(store: Store) -> str | None:
        for item in store.list_sessions(50):
            if store.get_latest_artifact(item["id"], "allocation") is not None:
                return item["id"]
        return None

    @app.post("/api/events/market")
    async def market_event(body: MarketEventBody, request: Request):
        denied = _advisor_denied(request)
        if denied:
            return denied
        store: Store = request.app.state.store
        sid = body.session_id or _latest_advisory_session(store)
        if not sid or store.get_session(sid) is None:
            return _err(
                404,
                "session_not_found",
                "找不到可用的已完成会话；请先完成一次配置方案（allocation）产物。",
            )
        if body.trigger_type not in ("event", "threshold", "schedule"):
            return _err(400, "bad_trigger_type", "trigger_type 只能是 event / threshold / schedule")
        trigger = {
            "trigger_type": body.trigger_type,
            "event_description": body.event_description or "市场异动",
            "market_data": body.market_data or {},
            "as_of": now_iso(),
        }
        ok, info = start_companion(request.app, sid, trigger, trigger_id=body.trigger_id)
        if not ok:
            return _err(409, "duplicate_trigger", "该 trigger_id 已处理过（幂等去重）")
        return JSONResponse(status_code=202, content={"accepted": True, **info})

    @app.post("/api/sessions/{sid}/portfolio")
    async def portfolio_snapshot(sid: str, body: PortfolioBody, request: Request):
        denied = _advisor_denied(request)
        if denied:
            return denied
        store: Store = request.app.state.store
        if store.get_session(sid) is None:
            return _err(404, "session_not_found", f"找不到会话: {sid}")
        target_weights = body.target_weights
        if not target_weights:
            allocation = store.get_latest_artifact(sid, "allocation")
            if allocation is None:
                return _err(400, "no_allocation", "未提供 target_weights 且该会话没有配置方案产物")
            target_weights = {
                c.get("cockpit_name"): float(c.get("allocation_percentage_of_total_portfolio") or 0.0)
                for c in allocation["data"].get("global_cockpit_allocation") or []
            }
        calc = rebalance_calc_impl(body.holdings, target_weights, float(body.threshold))
        if not calc["triggered"]:
            return {
                "triggered": False,
                "threshold": float(body.threshold),
                "deviations": calc["deviations"],
            }
        trigger = {
            "trigger_type": "threshold",
            "event_description": f"持仓偏离目标比例超过阈值 ±{float(body.threshold):.0%}",
            "rule": {"threshold": float(body.threshold), "deviations": calc["deviations"]},
            "as_of": now_iso(),
        }
        ok, info = start_companion(
            request.app,
            sid,
            trigger,
            portfolio_snapshot={"holdings": body.holdings, "target_weights": target_weights},
        )
        if not ok:
            return _err(409, "duplicate_trigger", "重复触发")
        return JSONResponse(status_code=202, content={"triggered": True, "accepted": True, **info})

    @app.post("/api/triggers")
    async def create_trigger(body: TriggerBody, request: Request):
        denied = _advisor_denied(request)
        if denied:
            return denied
        store: Store = request.app.state.store
        if store.get_session(body.session_id) is None:
            return _err(404, "session_not_found", f"找不到会话: {body.session_id}")
        rule = dict(body.rule or {})
        rule.setdefault("frequency", body.frequency or "quarterly")
        trigger_id = store.add_trigger(body.session_id, body.kind or "schedule", rule)
        trig = store.get_trigger(trigger_id)
        try:
            request.app.state.scheduler.register(trig)
        except Exception:
            pass
        return {"trigger": trig}

    @app.get("/api/triggers")
    async def list_triggers(request: Request, session_id: str | None = None):
        return {"triggers": request.app.state.store.list_triggers(session_id)}

    @app.delete("/api/triggers/{trigger_id}")
    async def disable_trigger(trigger_id: int, request: Request):
        denied = _advisor_denied(request)
        if denied:
            return denied
        trig = request.app.state.store.get_trigger(trigger_id)
        if trig is None:
            return _err(404, "trigger_not_found", f"找不到触发器: {trigger_id}")
        request.app.state.store.set_trigger_enabled(trigger_id, False)
        request.app.state.scheduler.unregister(trigger_id)
        return {"disabled": True, "trigger_id": trigger_id}

    @app.post("/api/triggers/{trigger_id}/fire")
    async def fire_trigger(trigger_id: int, request: Request):
        denied = _advisor_denied(request)
        if denied:
            return denied
        trig = request.app.state.store.get_trigger(trigger_id)
        if trig is None:
            return _err(404, "trigger_not_found", f"找不到触发器: {trigger_id}")
        result = await fire_schedule_trigger(request.app, trigger_id, trig["session_id"])
        if result is None:
            return _err(400, "trigger_disabled", "触发器已禁用")
        if not result.get("accepted"):
            return _err(409, "duplicate_trigger", "今日已触发过（幂等去重）")
        return JSONResponse(status_code=202, content=result)

    @app.get("/api/sessions/{sid}/companion_runs")
    async def list_companion_runs(sid: str, request: Request):
        if request.app.state.store.get_session(sid) is None:
            return _err(404, "session_not_found", f"找不到会话: {sid}")
        return {
            "session_id": sid,
            "runs": request.app.state.store.list_companion_runs(sid),
        }

    @app.get("/api/sessions/{sid}/report")
    async def export_report(sid: str, request: Request, format: str = "html"):
        store: Store = request.app.state.store
        session = store.get_session(sid)
        if session is None:
            return _err(404, "session_not_found", f"找不到会话: {sid}")
        if format.lower() not in ("html", "htm"):
            return _err(400, "unsupported_format", "仅支持 format=html（可在浏览器中打印/另存为 PDF）")
        latest: dict[str, dict] = {}
        for item in store.get_artifacts(sid):
            if item["name"] not in latest:
                latest[item["name"]] = item
        return HTMLResponse(content=render_report_html(session, latest))

    @app.get("/api/metrics")
    async def metrics(request: Request):
        denied = _advisor_denied(request)
        if denied:
            return denied
        store: Store = request.app.state.store
        sessions = store.list_sessions(1000)
        by_status: dict[str, int] = {}
        for item in sessions:
            by_status[item["status"]] = by_status.get(item["status"], 0) + 1
        runs = store.list_companion_runs(limit=1000)
        runs_by: dict[str, int] = {}
        for run in runs:
            runs_by[run["status"]] = runs_by.get(run["status"], 0) + 1
        event_counts: dict[str, int] = {}
        decisions: dict[str, int] = {}
        compliance = {"ok": 0, "fail": 0, "degraded": 0}
        fallbacks = 0
        for item in sessions[:200]:
            for event in store.get_audit(item["id"]):
                name = event["event"]
                event_counts[name] = event_counts.get(name, 0) + 1
                payload = event["payload"]
                if name == "approval_decision":
                    action = payload.get("action") or "unknown"
                    decisions[action] = decisions.get(action, 0) + 1
                elif name == "compliance_result":
                    if payload.get("ok"):
                        compliance["ok"] += 1
                    else:
                        compliance["fail"] += 1
                    if payload.get("degraded"):
                        compliance["degraded"] += 1
                elif name == "agent_fallback":
                    fallbacks += 1
        return {
            "sessions": {"total": len(sessions), "by_status": by_status},
            "companion_runs": {"total": len(runs), "by_status": runs_by},
            "audit_event_counts": event_counts,
            "approval_decisions": decisions,
            "compliance": compliance,
            "agent_fallbacks": fallbacks,
            "triggers": len(store.list_triggers()),
        }

    if WEB_DIR.exists():
        app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")

    return app


app = create_app()
