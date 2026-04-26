from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ws.voice import router as ws_router
from app.api.models import router as models_router

app = FastAPI(title="Voice Agent")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(ws_router)
app.include_router(models_router, prefix="/api")
