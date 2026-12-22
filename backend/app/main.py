from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .api import accounts, agent, commerce, health
from .core.database import settings
from .mcp import server
from .services.catalog import CommerceError

app = FastAPI(title=settings.app_name, lifespan=server.lifespan)
app.include_router(server.router)
app.include_router(health.router)
app.include_router(accounts.router)
app.include_router(commerce.router)
app.include_router(agent.router)


@app.exception_handler(CommerceError)
async def commerce_error(request: Request, exc: CommerceError):
    return JSONResponse(status_code=exc.status, content={
        "detail": {"code": exc.code, "message": exc.message}
    })


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI's default errors include raw input, potentially including passwords.
    # Unknown field names are also caller-controlled.
    errors = [{"loc": e["loc"][:-1] if e["type"] == "extra_forbidden" else e["loc"],
               "type": e["type"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})
