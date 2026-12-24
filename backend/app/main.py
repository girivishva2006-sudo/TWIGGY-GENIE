from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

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


# Serve the compiled frontend in production.
# Development continues to use the Vite dev server.
frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"

if (frontend_dist / "index.html").is_file():
    assets_dir = frontend_dist / "assets"

    if assets_dir.is_dir():
        app.mount(
            "/assets",
            StaticFiles(directory=assets_dir),
            name="frontend-assets",
        )

    @app.get("/", include_in_schema=False)
    async def frontend_index():
        return FileResponse(
            frontend_dist / "index.html",
            headers={"Cache-Control": "no-cache"},
        )

    @app.api_route(
        "/{full_path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        include_in_schema=False,
    )
    async def frontend_route(full_path: str, request: Request):
        if request.method not in {"GET", "HEAD"}:
            return JSONResponse(
                status_code=404,
                content={"detail": "Not Found"},
            )

        prefix = full_path.split("/", 1)[0]

        if prefix in {
            "api", "mcp", "health", "assets",
            "docs", "redoc", "openapi.json",
        }:
            return JSONResponse(
                status_code=404,
                content={"detail": "Not Found"},
            )

        candidate = (frontend_dist / full_path).resolve()

        if not candidate.is_relative_to(frontend_dist.resolve()):
            return JSONResponse(
                status_code=404,
                content={"detail": "Not Found"},
            )

        if candidate.is_file():
            return FileResponse(candidate)

        if Path(full_path).suffix:
            return JSONResponse(
                status_code=404,
                content={"detail": "Not Found"},
            )

        return FileResponse(
            frontend_dist / "index.html",
            headers={"Cache-Control": "no-cache"},
        )
