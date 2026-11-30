import os, time
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from fastapi.responses import JSONResponse
from .rag import answer, build_index

app = FastAPI(title="liyu-rag-qa")
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, lambda r, e: JSONResponse(status_code=429, content={"detail": "问太快了，歇一分钟再来"}))
app.add_middleware(CORSMiddleware, allow_origins=["https://ai.liyu777.dpdns.org", "https://liyu-rag-qa.pages.dev"], allow_methods=["POST", "GET"], allow_headers=["*"])

class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)

@app.get("/health")
def health():
    return {"ok": True}

@app.post("/chat")
@limiter.limit("10/minute")
def chat(request: Request, body: ChatIn):
    t = time.time()
    r = answer(body.question.strip())
    r["latency_s"] = round(time.time() - t, 2)
    return r

@app.post("/admin/reindex")
def reindex(req: Request):
    if req.headers.get("x-admin-token") != os.getenv("ADMIN_TOKEN", ""):
        return JSONResponse(status_code=403, content={"detail": "forbidden"})
    return {"chunks": build_index()}
