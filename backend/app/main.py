from fastapi import FastAPI

from .api.health import router
from .core.config import Settings

settings = Settings()
app = FastAPI(title=settings.app_name)
app.include_router(router)
