from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .api import accounts, commerce, health
from .services.catalog import CommerceError
from .core.database import settings

app = FastAPI(title=settings.app_name)
app.include_router(health.router)
app.include_router(accounts.router)
app.include_router(commerce.router)


@app.exception_handler(CommerceError)
async def commerce_error(request: Request, exc: CommerceError):
    return JSONResponse(status_code=exc.status, content={
        "detail": {"code": exc.code, "message": exc.message}
    })


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI's default errors include raw input, potentially including passwords.
    errors = [{"loc": e["loc"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})
