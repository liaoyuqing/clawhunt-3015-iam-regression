"""应用工厂。矩阵加载失败即启动失败；探针路由默认可由环境变量关闭。"""

from __future__ import annotations

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from . import __version__
from .api import demands, probe
from .db import get_session, make_engine, make_session_factory
from .iam.errors import IamError
from .iam.matrix import RoleMatrix
from .models import IamRole, IamSite, IamUser, ProbeRecord
from .settings import Settings


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    """engine 可注入：测试复用同一个连接池，避免每个应用实例重新建连。"""
    settings = settings or Settings.from_env()
    matrix = RoleMatrix.load(settings.role_matrix_path)
    owns_engine = engine is None
    if engine is None:
        engine = make_engine(settings)

    app = FastAPI(
        title="会员空间平台 · IAM 权限回归夹具",
        version=__version__,
        description="内置角色 opportunity_manager 的权限与数据范围回归服务",
    )
    app.state.settings = settings
    app.state.role_matrix = matrix
    app.state.engine = engine
    app.state.owns_engine = owns_engine
    app.state.session_factory = make_session_factory(engine)

    @app.exception_handler(IamError)
    async def handle_iam_error(request: Request, exc: IamError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_body())

    app.include_router(demands.router)
    if settings.enable_probe_route:
        app.include_router(probe.router)

    @app.get("/healthz", tags=["ops"])
    def healthz() -> dict[str, object]:
        return {
            "status": "ok",
            "version": __version__,
            "matrix_version": matrix.version,
            "probe_route": settings.enable_probe_route,
            "auth_mode": settings.auth_mode,
        }

    @app.get("/readyz", tags=["ops"])
    def readyz(session: Session = Depends(get_session)) -> dict[str, object]:
        labels = {"sites": IamSite, "users": IamUser, "roles": IamRole, "records": ProbeRecord}
        statement = select(
            *[
                select(func.count()).select_from(model).scalar_subquery().label(name)
                for name, model in labels.items()
            ]
        )
        row = session.execute(statement).one()
        return {
            "status": "ready",
            "matrix_version": matrix.version,
            **dict(zip(labels, (int(value) for value in row))),
        }

    return app


app = create_app()
