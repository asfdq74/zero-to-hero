from __future__ import annotations

import csv
import hmac
import io
import json
import logging
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, time as dt_time, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Settings
from .db import Database
from .logging_utils import configure_logging
from .models import ModelRegistry
from .observability import RequestMetrics
from .redaction import redact_text
from .repository import InvalidCursorError, TextLabRepository
from .schemas import (
    DashboardResponse,
    ErrorResponse,
    FeedbackOut,
    FeedbackRequest,
    HistoryListResponse,
    JobCreateRequest,
    JobDetailOut,
    JobListResponse,
    ModelsResponse,
    RedactionPreviewRequest,
    RedactionPreviewResponse,
)
from .worker import Worker

logger = logging.getLogger("textlab.app")

PROFILE = {
    "heroEyebrow": "PRIVACY-FIRST TEXT WORKBENCH",
    "heroTitle": "文字实验室",
    "heroSubtitle": "先脱敏，再分析。工作台面向中文文本，支持批量情绪分析和可追溯的模型评测。",
    "primaryAction": {"label": "开始批量分析", "href": "/text-lab"},
    "secondaryAction": {"label": "查看模型评测", "href": "/models"},
    "highlights": [
        {"value": "脱敏", "label": "先处理，再进入队列"},
        {"value": "50 条", "label": "单个任务批量上限"},
        {"value": "30 天", "label": "历史默认保留周期"},
    ],
    "capabilities": [
        {
            "index": "01",
            "title": "规则脱敏",
            "description": "手机号与邮箱先遮罩，身份证、银行卡和疑似令牌也会替换，原文只停留在请求内存。",
            "href": "/text-lab",
            "action": "进入分析工作台",
        },
        {
            "index": "02",
            "title": "批量任务",
            "description": "每行一条或导入 TXT / CSV，入队后由后台 worker 单并发处理并保留进度。",
            "href": "/jobs",
            "action": "打开任务中心",
        },
        {
            "index": "03",
            "title": "历史与看板",
            "description": "支持游标分页和条件筛选，情绪分布也汇总在同一份脱敏记录上，可随时删除或清空。",
            "href": "/history",
            "action": "查看历史记录",
        },
        {
            "index": "04",
            "title": "模型评测",
            "description": "每条结果保存模型版本；离线指标与用户反馈分开呈现，不混算成准确率。",
            "href": "/models",
            "action": "查看模型评测",
        },
    ],
    "workflow": [
        {
            "step": "01",
            "title": "输入原文",
            "detail": "单条粘贴或导入 TXT / CSV，前端先校验批量大小与单条字数。",
        },
        {
            "step": "02",
            "title": "同步脱敏",
            "detail": "请求入口先替换指定敏感字段，任务表只写入脱敏文本。",
        },
        {
            "step": "03",
            "title": "异步分析",
            "detail": "worker 领取任务后输出带声调拼音，同时生成情感分数和标签。",
        },
        {
            "step": "04",
            "title": "沉淀与评测",
            "detail": "结果进入历史与看板，模型版本随每条分析记录一起保存。",
        },
    ],
    "privacyBoundary": {
        "kicker": "隐私与能力边界",
        "title": "原文不入库，分析有边界。",
        "copy": "当前版本只承诺对规则集明确覆盖的字段做脱敏，不宣称能识别所有敏感信息。",
        "items": [
            "原始文本不写入数据库、应用日志或导出文件",
            "历史和导出只包含脱敏文本与命中统计",
            "未命中规则的内容应由使用者判断是否提交",
            "用户反馈仅作为候选信号，不自动加入训练或测试集",
        ],
    },
    "closing": {
        "kicker": "下一步",
        "title": "从一段脱敏文本开始，走完整个分析闭环。",
        "copy": "提交后可在看板查看分布，在任务中心导出 CSV / JSON。",
        "href": "/dashboard",
        "action": "打开个人看板",
    },
}


def _parse_date_range(
    date_from: date | None,
    date_to: date | None,
) -> tuple[datetime | None, datetime | None]:
    start_at = (
        datetime.combine(date_from, dt_time.min, tzinfo=timezone.utc)
        if date_from
        else None
    )
    end_at = (
        datetime.combine(date_to + timedelta(days=1), dt_time.min, tzinfo=timezone.utc)
        if date_to
        else None
    )
    if start_at and end_at and start_at >= end_at:
        raise HTTPException(status_code=422, detail="from must not be after to")
    return start_at, end_at


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", uuid.uuid4().hex)


def _safe_csv_cell(value: object) -> object:
    if not isinstance(value, str):
        return value
    leading = value.lstrip(" \t\r\n")
    if leading.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _route_label(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if path:
        return str(path)
    if request.url.path in {"/metrics", "/api/health/live", "/api/health/ready"}:
        return request.url.path
    return "unmatched"


def _metrics_authorized(request: Request, settings: Settings) -> bool:
    if settings.metrics_token:
        supplied = request.headers.get("authorization", "")
        return hmac.compare_digest(supplied, f"Bearer {settings.metrics_token}")
    if request.headers.get("x-forwarded-for") or request.headers.get("x-real-ip"):
        return False
    client_host = request.client.host if request.client else ""
    return client_host in {"127.0.0.1", "::1", "localhost", "testclient"}


def create_app(
    settings: Settings | None = None,
    repository: TextLabRepository | None = None,
    registry: ModelRegistry | None = None,
) -> FastAPI:
    configure_logging()
    resolved_settings = settings or Settings.from_env(
        env_path=Path(__file__).resolve().parents[1] / ".env"
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database: Database | None = None
        repo = repository
        model_registry = registry
        if repo is None:
            database = Database(
                resolved_settings.database_url,
                min_size=resolved_settings.db_pool_min,
                max_size=resolved_settings.db_pool_max,
            )
            database.open()
            repo = TextLabRepository(database)
        if model_registry is None:
            model_registry = ModelRegistry(repo, resolved_settings)
        model_registry.load()
        app.state.repository = repo
        app.state.registry = model_registry
        stop_event = threading.Event()
        worker_thread: threading.Thread | None = None
        if resolved_settings.worker_inprocess:
            worker = Worker(repo, model_registry, resolved_settings)
            worker_thread = threading.Thread(
                target=worker.run_forever,
                args=(stop_event,),
                name="textlab-worker",
                daemon=True,
            )
            worker_thread.start()
        try:
            yield
        finally:
            stop_event.set()
            if worker_thread is not None:
                worker_thread.join(timeout=5)
            if database is not None:
                database.close()

    app = FastAPI(
        title="TextLab API",
        version="2.0.0",
        description="隐私优先的中文文本批量分析与模型评测 API",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    request_metrics = RequestMetrics()
    app.state.metrics = request_metrics

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(resolved_settings.allowed_origins),
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-Request-ID"],
        allow_credentials=True,
    )

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        supplied_id = request.headers.get("x-request-id", "")
        request.state.request_id = (
            supplied_id
            if supplied_id and len(supplied_id) <= 64 and supplied_id.isascii()
            else uuid.uuid4().hex
        )
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error(
                "unhandled request error request_id=%s method=%s path=%s error_type=%s",
                request.state.request_id,
                request.method,
                request.url.path,
                type(exc).__name__,
            )
            response = JSONResponse(
                status_code=500,
                content={
                    "code": "internal_error",
                    "message": "服务暂时不可用",
                    "request_id": request.state.request_id,
                },
            )
        elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        request_metrics.observe_request(
            request.method,
            _route_label(request),
            response.status_code,
            time.perf_counter() - started,
        )
        logger.info(
            "request request_id=%s method=%s path=%s status=%s duration_ms=%s",
            request.state.request_id,
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = []
        for error in exc.errors():
            safe_errors.append(
                {
                    "loc": [str(part) for part in error.get("loc", [])],
                    "type": str(error.get("type", "validation_error")),
                    "msg": str(error.get("msg", "invalid value")),
                }
            )
        return JSONResponse(
            status_code=422,
            content={
                "code": "validation_error",
                "message": "请求参数不合法",
                "details": safe_errors,
                "request_id": _request_id(request),
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": f"http_{exc.status_code}",
                "message": str(exc.detail),
                "request_id": _request_id(request),
            },
            headers=getattr(exc, "headers", None),
        )

    def get_repository(request: Request) -> TextLabRepository:
        return request.app.state.repository

    def get_registry(request: Request) -> ModelRegistry:
        return request.app.state.registry

    def require_session(
        request: Request,
        response: Response,
        repo: TextLabRepository = Depends(get_repository),
    ):
        raw_token = request.cookies.get(resolved_settings.cookie_name)
        legacy_token = request.cookies.get("session_id")
        reissue_cookie = False
        if not raw_token and legacy_token:
            raw_token = legacy_token
            reissue_cookie = True
        session = repo.resolve_session(
            raw_token,
            ttl_days=resolved_settings.session_ttl_days,
            reissue_cookie=reissue_cookie,
        )
        if session.raw_token:
            response.set_cookie(
                key=resolved_settings.cookie_name,
                value=session.raw_token,
                max_age=resolved_settings.session_ttl_days * 24 * 60 * 60,
                secure=resolved_settings.cookie_secure,
                httponly=True,
                samesite="lax",
                path="/",
            )
            if legacy_token:
                # Remove the deprecated cookie after migrating its session.
                response.delete_cookie(key="session_id", path="/")
        request.state.session_id = session.session_id
        return session

    @app.get("/api/profile")
    def get_profile():
        return PROFILE

    @app.get("/api/health/live")
    def health_live():
        return {"status": "ok"}

    @app.get("/api/health/ready", response_model=None)
    def health_ready(request: Request):
        repo = request.app.state.repository
        model_registry = request.app.state.registry
        try:
            database_ok = repo.ping()
            model_ok = bool(model_registry.ready)
        except Exception:
            database_ok = False
            model_ok = False
        ready = database_ok and model_ok
        payload = {
            "status": "ready" if ready else "not_ready",
            "database": database_ok,
            "model": model_ok,
        }
        return JSONResponse(status_code=200 if ready else 503, content=payload)

    @app.get("/metrics", include_in_schema=False)
    def metrics_endpoint(request: Request):
        if not _metrics_authorized(request, resolved_settings):
            raise HTTPException(status_code=404, detail="Not Found")
        repository = request.app.state.repository
        try:
            snapshot = repository.get_metrics_snapshot()
            database_ok = True
        except Exception:
            snapshot = None
            database_ok = False
        payload = request.app.state.metrics.render(
            snapshot,
            database_ok=database_ok,
        )
        return Response(
            content=payload,
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    @app.post(
        "/api/redactions/preview",
        response_model=RedactionPreviewResponse,
    )
    def preview_redaction(
        payload: RedactionPreviewRequest,
        _session=Depends(require_session),
    ):
        redaction = redact_text(payload.text)
        return {
            "masked_text": redaction.text,
            "pii_summary": redaction.summary_payload(),
            "findings": redaction.findings_payload(),
            "policy_version": redaction.policy_version,
        }

    @app.post(
        "/api/jobs",
        response_model=JobDetailOut,
        status_code=202,
    )
    def create_job(
        payload: JobCreateRequest,
        response: Response,
        request: Request,
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
        model_registry: ModelRegistry = Depends(get_registry),
    ):
        active_version = model_registry.active_info.version
        prepared_items = []
        for item in payload.items:
            redaction = redact_text(item.text)
            prepared_items.append(
                {
                    "client_ref": item.client_ref,
                    "text": redaction.text,
                    "pii_summary": redaction.summary_payload(),
                    "redaction_policy": redaction.policy_version,
                    "source_length": len(item.text),
                    "model_version": active_version,
                }
            )
        job, created = repo.create_job(
            session_id=session.session_id,
            idempotency_key=payload.idempotency_key,
            items=prepared_items,
            max_attempts=resolved_settings.worker_max_attempts,
        )
        response.headers["X-Idempotent-Replayed"] = "false" if created else "true"
        return job

    @app.get("/api/jobs", response_model=JobListResponse)
    def list_jobs(
        limit: int = Query(default=20, ge=1, le=50),
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        return {"items": repo.list_jobs(session.session_id, limit=limit)}

    @app.get("/api/jobs/{job_id}", response_model=JobDetailOut)
    def get_job(
        job_id: UUID,
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        job = repo.get_job(session.session_id, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="任务不存在")
        return job

    @app.post("/api/jobs/{job_id}/cancel", response_model=JobDetailOut)
    def cancel_job(
        job_id: UUID,
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        job = repo.cancel_job(session.session_id, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="任务不存在")
        return job

    @app.post("/api/jobs/{job_id}/retry", response_model=JobDetailOut)
    def retry_job(
        job_id: UUID,
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        job = repo.retry_job(session.session_id, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="任务不存在")
        return job

    @app.get("/api/jobs/{job_id}/export")
    def export_job(
        job_id: UUID,
        format: Literal["csv", "json"] = Query(default="json"),
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        job = repo.get_job(session.session_id, job_id)
        if not job:
            raise HTTPException(status_code=404, detail="任务不存在")
        succeeded = [
            item for item in job["items"] if item["status"] == "succeeded"
        ]
        if format == "json":
            body = json.dumps(
                {
                    "job_id": str(job["id"]),
                    "status": job["status"],
                    "items": succeeded,
                },
                ensure_ascii=False,
                default=str,
            ).encode("utf-8")
            return Response(
                content=body,
                media_type="application/json; charset=utf-8",
                headers={
                    "Content-Disposition": (
                        f'attachment; filename="textlab-{job["id"]}.json"'
                    )
                },
            )

        output = io.StringIO()
        output.write("\ufeff")
        writer = csv.writer(output)
        writer.writerow(
            [
                "id",
                "position",
                "client_ref",
                "status",
                "text",
                "score",
                "label",
                "pinyin",
                "model_version",
                "pii_summary",
                "created_at",
            ]
        )
        for item in succeeded:
            writer.writerow(
                [
                    item["id"],
                    item["position"],
                    _safe_csv_cell(item["client_ref"] or ""),
                    item["status"],
                    _safe_csv_cell(item["text"]),
                    item["score"],
                    _safe_csv_cell(item["label"] or ""),
                    _safe_csv_cell(item["pinyin"] or ""),
                    _safe_csv_cell(item["model_version"] or ""),
                    _safe_csv_cell(
                        json.dumps(item["pii_summary"], ensure_ascii=False)
                    ),
                    item["created_at"].isoformat()
                    if isinstance(item["created_at"], datetime)
                    else item["created_at"],
                ]
            )
        return Response(
            content=output.getvalue().encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="textlab-{job["id"]}.csv"'
                )
            },
        )

    @app.get("/api/history", response_model=HistoryListResponse)
    def list_history(
        cursor: str | None = Query(default=None, max_length=512),
        limit: int = Query(default=20, ge=1, le=50),
        label: Literal["偏积极", "中性", "偏消极"] | None = None,
        q: str | None = Query(default=None, min_length=1, max_length=100),
        date_from: date | None = Query(default=None, alias="from"),
        date_to: date | None = Query(default=None, alias="to"),
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        start_at, end_at = _parse_date_range(date_from, date_to)
        try:
            items, next_cursor = repo.list_history(
                session_id=session.session_id,
                cursor=cursor,
                limit=limit,
                label=label,
                query=q.strip() if q else None,
                start_at=start_at,
                end_at=end_at,
            )
        except InvalidCursorError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"items": items, "next_cursor": next_cursor}

    @app.delete("/api/history/{item_id}")
    def delete_history_item(
        item_id: UUID,
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        deleted = repo.delete_history_item(session.session_id, item_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="记录不存在")
        return {"deleted": True}

    @app.delete("/api/history")
    def clear_history(
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        return {"deleted_count": repo.clear_history(session.session_id)}

    @app.get("/api/dashboard", response_model=DashboardResponse)
    def get_dashboard(
        date_from: date | None = Query(default=None, alias="from"),
        date_to: date | None = Query(default=None, alias="to"),
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        start_at, end_at = _parse_date_range(date_from, date_to)
        return repo.dashboard(
            session_id=session.session_id,
            start_at=start_at,
            end_at=end_at,
        )

    @app.post("/api/analyses/{item_id}/feedback", response_model=FeedbackOut)
    def save_feedback(
        item_id: UUID,
        payload: FeedbackRequest,
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        feedback = repo.save_feedback(
            session_id=session.session_id,
            item_id=item_id,
            is_correct=payload.is_correct,
            corrected_label=payload.corrected_label,
        )
        if not feedback:
            raise HTTPException(status_code=404, detail="分析记录不存在")
        return feedback

    @app.get("/api/models", response_model=ModelsResponse)
    def list_models(
        session=Depends(require_session),
        repo: TextLabRepository = Depends(get_repository),
    ):
        return repo.list_models(session.session_id)

    return app
