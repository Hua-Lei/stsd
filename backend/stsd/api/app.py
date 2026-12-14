'''HTTP 应用工厂。

入口层只做三件事：把请求翻译成模块门面的命令、把读模型原样交回、把
异常映射成统一的错误响应。工作单元、会话和业务规则都在模块内部，这一层
看不到它们。

``create_app`` 在构造时装配 ``AppContext``，在执行器需要后台轮询时由
FastAPI 的 lifespan 启动和停止它。测试可以传 ``start_worker=False``，用
``executor.run_once()`` 手动推进队列。
'''

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from stsd.agent.ports import LLMClient
from stsd.api.errors import install_error_handlers
from stsd.api.routers import (
    access,
    agent,
    analysis,
    execution,
    library,
    llm_config,
    results,
    system,
    tasks,
)
from stsd.bootstrap import bootstrap
from stsd.config import get_engine, get_session_factory
from stsd.library import ImplementationFileStore


def create_app(
    *,
    engine: Engine | None = None,
    session_factory: sessionmaker[Session] | None = None,
    file_store: ImplementationFileStore | None = None,
    llm: LLMClient | None = None,
    start_worker: bool = True,
) -> FastAPI:
    '''装配 FastAPI 应用；不传数据库时使用 ``STSD_DB_URL``。'''

    owns_engine = engine is None and session_factory is None
    if engine is None:
        engine = (
            get_engine()
            if session_factory is None
            else _engine_of(session_factory)
        )
    if session_factory is None:
        session_factory = get_session_factory(engine)

    context = bootstrap(
        session_factory=session_factory,
        file_store=file_store,
        llm=llm,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if start_worker:
            context.executor.start()
        try:
            yield
        finally:
            context.shutdown()
            if owns_engine:
                engine.dispose()

    app = FastAPI(
        title='STSD API',
        description='LLM 辅助的 Web API 测试管理平台',
        version='0.1.0',
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.context = context

    install_error_handlers(app)
    for router in (
        system.router,
        llm_config.router,
        access.router,
        library.router,
        tasks.router,
        execution.router,
        results.router,
        analysis.router,
        agent.router,
    ):
        app.include_router(router)

    return app


def _engine_of(session_factory: sessionmaker[Session]) -> Engine:
    bind = session_factory.kw.get('bind')
    if not isinstance(bind, Engine):
        raise TypeError(
            'create_app needs an Engine or a session factory bound to one'
        )
    return bind
