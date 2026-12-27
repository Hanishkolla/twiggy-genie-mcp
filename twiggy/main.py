import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import commerce as C
from .agent import run
from .mcp_server import identity, mcp


@asynccontextmanager
async def lifespan(app):
    C.init()
    async with mcp.session_manager.run():
        yield


mcp_app = mcp.streamable_http_app()
app = FastAPI(title="Twiggy Commerce API", version="1.0.0", lifespan=lifespan)
from weakref import WeakValueDictionary

locks = WeakValueDictionary()


def bearer(request):
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("bearer "):
        raise HTTPException(
            401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"}
        )
    return h[7:].strip()


def uid(request: Request):
    try:
        return C.auth(bearer(request))
    except C.CommerceError:
        raise HTTPException(
            401,
            "Invalid or expired bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


@app.middleware("http")
async def mcp_auth(req, call_next):
    if req.url.path.rstrip("/") == "/mcp":
        try:
            user = uid(req)
        except HTTPException as e:
            return JSONResponse(
                {"detail": e.detail},
                401,
                headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
            )
        handle = identity.set(user)
        try:
            response = await call_next(req)
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            return response
        finally:
            identity.reset(handle)
    response = await call_next(req)
    if req.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if req.url.path == "/":
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(req, exc):
    # Never echo submitted password or token values in validation responses.
    errors = [
        {"field": ".".join(map(str, e["loc"])), "reason": e["type"]}
        for e in exc.errors()
    ]
    return JSONResponse({"detail": "Invalid request fields.", "errors": errors}, 422)


@app.exception_handler(C.CommerceError)
async def commerce_error(req, e):
    code = (
        429
        if e.code == "RATE_LIMIT"
        else 401
        if e.code in ("UNAUTHORIZED", "INVALID_LOGIN")
        else 404
        if e.code == "NOT_FOUND"
        else 409
    )
    return JSONResponse({"code": e.code, "detail": str(e)}, status_code=code)


class Signup(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=128)
    profile: C.Profile


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=128)


class CartEdit(BaseModel):
    diet: C.Diet | None = None
    exclude_allergens: list[str] | None = None
    max_eta: int | None = Field(default=None, ge=1)
    replace_dish_id: str | None = None
    dish_id: str
    quantity: int = Field(default=1, ge=0, le=100)
    operation: Literal["add", "set", "remove"] = "add"
    max_total: int | None = Field(default=None, ge=1)


class Placement(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class Message(BaseModel):
    revision: str | None = Field(default=None, max_length=80)
    text: str = Field(min_length=1, max_length=1200)


@app.get("/healthz")
def health():
    try:
        with C.db() as c:
            c.execute("SELECT id FROM users LIMIT 1").fetchone()
    except Exception:
        raise HTTPException(503, "Commerce storage unavailable") from None
    return {"status": "ok", "restaurants": len(C.RESTAURANTS), "dishes": len(C.DISHES)}


@app.post("/api/eval/token")
def eval_token(p: C.Profile):
    if os.getenv("TWIGGY_ENABLE_EVAL", "true").lower() != "true":
        raise HTTPException(404, "Disabled")
    return {"token": C.create_user(p)}


@app.post("/api/signup")
def signup(body: Signup):
    return {"token": C.create_user(body.profile, body.email, body.password)}


@app.post("/api/login")
def login(body: Login):
    return {"token": C.login(body.email, body.password)}


@app.get("/api/profile")
def profile(user=Depends(uid)):
    return C.get_profile(user)


@app.put("/api/profile")
def update(p: C.Profile, user=Depends(uid)):
    C.update_profile(user, p)
    return p


@app.get("/api/restaurants")
def restaurants(
    cuisine: str | None = None,
    query: str | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    veg: bool | None = None,
    user=Depends(uid),
):
    return {
        "restaurants": C.search(
            user,
            cuisine=cuisine,
            query=query,
            max_price=max_price,
            min_rating=min_rating,
            max_eta=max_eta,
            veg=veg,
        )
    }


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, user=Depends(uid)):
    return C.menu(user, restaurant_id)


@app.get("/api/cart")
def cart(user=Depends(uid)):
    return C.view_cart(user)


@app.post("/api/cart")
def cart_edit(body: CartEdit, user=Depends(uid)):
    return C.add(user, **body.model_dump())


@app.post("/api/order/preview")
def preview(user=Depends(uid)):
    return C.preview(user)


@app.post("/api/orders")
def place(body: Placement, user=Depends(uid)):
    return C.place(user, body.confirmation_id, body.confirm_high_value)


@app.get("/api/orders/{order_id}")
def track(order_id: str, user=Depends(uid)):
    return C.track(user, order_id)


@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str, user=Depends(uid)):
    return C.cancel(user, order_id)


@app.post("/api/chat/reset")
def reset_chat(user=Depends(uid)):
    with C.db(True) as c:
        C.invalidate(c, user)
        c.execute("DELETE FROM chat_state WHERE user_id=?", (user,))
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, user=Depends(uid)):
    with C.db(True) as c:
        c.execute("DELETE FROM tokens WHERE hash=?", (C.digest(bearer(request)),))
    return {"ok": True}


@app.post("/api/chat")
async def chat(body: Message, request: Request, user=Depends(uid)):
    async def stream():
        q = asyncio.Queue()

        async def emit(event):
            await q.put(event)

        async def worker():
            lock = locks.setdefault(user, asyncio.Lock())
            try:
                async with lock:
                    await run(
                        app, bearer(request), user, body.text, emit, body.revision
                    )
            except Exception:
                await emit(
                    {
                        "type": "message",
                        "text": "Something went wrong. No new order will be attempted automatically. Please check your cart and orders.",
                        "action": "error",
                    }
                )
            finally:
                await q.put(None)

        task = asyncio.create_task(worker())
        try:
            while (event := await q.get()) is not None:
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/orders/{order_id}/events")
async def order_events(order_id: str, user=Depends(uid)):
    C.track(user, order_id)

    async def stream():
        last = None
        while True:
            v = C.track(user, order_id)
            if v["status"] != last:
                yield "data: " + json.dumps(v) + "\n\n"
                last = v["status"]
            if last in ("DELIVERED", "CANCELLED"):
                break
            await asyncio.sleep(2)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class GroupRequest(BaseModel):
    invite: str = Field(min_length=10, max_length=100)
    dish_id: str | None = None


@app.post("/api/group/invite")
def group_invite(user=Depends(uid)):
    return C.invite(user)


@app.delete("/api/group/invite")
def close_invite(user=Depends(uid)):
    return C.invite(user, True)


@app.post("/api/group/choices")
def group_choices(body: GroupRequest, user=Depends(uid)):
    return C.group_access(user, body.invite)


@app.post("/api/group/add")
def contribute(body: GroupRequest, user=Depends(uid)):
    if not body.dish_id:
        raise HTTPException(422, "Choose a dish.")
    return C.group_access(user, body.invite, body.dish_id)


WEB = Path(__file__).resolve().parent.parent / "web"


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


app.mount("/assets", StaticFiles(directory=WEB), name="assets")
app.mount("/", mcp_app)
