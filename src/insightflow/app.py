from fastapi import FastAPI

from insightflow.api.feedback import router as feedback_router
from insightflow.api.subscriptions import router as subscriptions_router
from insightflow.api.wecom import router as wecom_router
from insightflow.config import Settings, get_settings
from insightflow.db.session import create_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the HTTP application without performing external I/O."""

    app = FastAPI(title="InsightFlow")
    app.state.settings = settings or get_settings()
    app.state.session_factory = create_session_factory(app.state.settings.database_url)
    app.include_router(subscriptions_router)
    app.include_router(feedback_router)
    app.include_router(wecom_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "insightflow"}

    return app
