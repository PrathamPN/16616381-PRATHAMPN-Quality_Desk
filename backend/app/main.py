from __future__ import annotations

import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request

from .api import router
from .db import ROOT_DIR, connect, init_db, resolve_db_path, seed

STATIC_DIR = ROOT_DIR / "backend" / "static"


def create_app(db_file: str | Path | None = None,
               dispatch_api_key: str | None = None) -> FastAPI:
    db_path = resolve_db_path(db_file)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = connect(db_path)
        try:
            init_db(conn)
            seed(conn, dispatch_api_key)
        finally:
            conn.close()
        yield

    app = FastAPI(
        title="Quality Inspection & Scrap Containment Desk",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.db_path = db_path
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def timing_header(request: Request, call_next):
        import time

        started = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.3f}"
        return response

    @app.exception_handler(sqlite3.OperationalError)
    async def sqlite_busy_handler(request: Request, exc: sqlite3.OperationalError):
        # Never turn a locked database into an allow decision: surface an error.
        return JSONResponse(status_code=503, content={"detail": f"Database unavailable: {exc}"})

    app.include_router(router)

    assets = STATIC_DIR / "assets"
    if STATIC_DIR.is_dir():
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/") or full_path == "api":
                raise HTTPException(404, "Not found")
            candidate = (STATIC_DIR / full_path).resolve()
            try:
                candidate.relative_to(STATIC_DIR.resolve())
            except ValueError:
                raise HTTPException(404, "Not found")
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(STATIC_DIR / "index.html")
    else:

        @app.get("/", include_in_schema=False)
        def index():
            return {
                "service": "Quality Inspection & Scrap Containment Desk",
                "api": "/docs",
                "note": "Frontend not built yet. Run 'npm run build' in frontend/.",
            }

    return app


app = create_app()
