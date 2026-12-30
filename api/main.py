"""HTTP API. The person always comes from the session, never from the request."""
import logging
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from starlette.exceptions import HTTPException as AnyHTTPError

from api import invoices, sessions
from api.database import as_person, make_engine
from api.passwords import MAX_LENGTH
from api.sessions import Person
from api.settings import Settings

COOKIE = "accountantai_session"
log = logging.getLogger("accountantai")


class SignIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=MAX_LENGTH)


class PersonOut(BaseModel):
    full_name: str
    email: str
    role: str


class CompanyOut(BaseModel):
    id: UUID
    name: str
    tax_id: str


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="AccountantAI")
    engine = app.state.engine = make_engine(settings.database_url)

    @app.exception_handler(AnyHTTPError)
    async def http_error(_: Request, e: AnyHTTPError) -> JSONResponse:
        return JSONResponse({"error": e.detail}, e.status_code, e.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        # The default answer repeats what was sent, which could include a password.
        return JSONResponse({"error": "invalid_request", "fields": [str(x["loc"][-1]) for x in e.errors()]}, 422)

    @app.middleware("http")
    async def same_site_only(request: Request, call_next) -> Response:
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin is not None and origin not in settings.web_origins:
            return JSONResponse({"error": "wrong_origin"}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def signed_in(accountantai_session: Annotated[str | None, Cookie()] = None) -> Person:
        person = sessions.find_person(engine, accountantai_session) if accountantai_session else None
        if person is None:
            raise HTTPException(401, "not_signed_in")
        return person

    Signed = Annotated[Person, Depends(signed_in)]

    @app.get("/health")
    def health() -> dict[str, str]:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.post("/v1/session", status_code=204)
    def open_session(body: SignIn, response: Response) -> None:
        try:
            token = sessions.sign_in(engine, body.email, body.password)
        except sessions.TooManyAttempts:
            raise HTTPException(429, "too_many_attempts", {"Retry-After": str(sessions.WINDOW_MINUTES * 60)})
        except sessions.WrongCredentials:
            raise HTTPException(401, "wrong_credentials")
        response.set_cookie(COOKIE, token, max_age=sessions.SESSION_HOURS * 3600, httponly=True,
                            samesite="strict", secure=settings.secure_cookie, path="/")

    @app.get("/v1/session")
    def current_session(person: Signed) -> PersonOut:
        return PersonOut(full_name=person.full_name, email=person.email, role=person.role)

    @app.delete("/v1/session", status_code=204)
    def close_session(response: Response, accountantai_session: Annotated[str | None, Cookie()] = None) -> None:
        if accountantai_session:
            sessions.sign_out(engine, accountantai_session)
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict", secure=settings.secure_cookie)

    @app.get("/v1/companies")
    def companies(person: Signed) -> list[CompanyOut]:
        with as_person(engine, person.firm_id, person.id) as c:
            rows = c.execute(text("SELECT id, name, tax_id FROM company ORDER BY name")).all()
        return [CompanyOut(**r._mapping) for r in rows]

    @app.get("/v1/companies/{company}")
    def company_file(company: UUID, person: Signed) -> CompanyOut:
        with as_person(engine, person.firm_id, person.id, company) as c:
            row = c.execute(text("SELECT id, name, tax_id FROM company WHERE id = :c"), {"c": company}).one_or_none()
        if row is None:             # the same answer whether it does not exist or belongs to someone else
            log.warning("user %s refused for company %s", person.id, company)
            raise HTTPException(403, "company_not_allowed")
        return CompanyOut(**row._mapping)

    app.include_router(invoices.router(engine, settings.files_dir, signed_in))
    return app


def from_env() -> FastAPI:
    return create_app(Settings.from_env())
