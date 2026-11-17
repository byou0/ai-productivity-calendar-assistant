from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.database import initialize_database
from backend.api.items import router
from backend.api.captures import router as captures_router
from backend.api.reminders import router as reminders_router
from backend.api.chat import router as chat_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize once per application startup, preserving saved rows.
    initialize_database()
    yield


app = FastAPI(lifespan=lifespan)
app.include_router(router)
app.include_router(captures_router)
app.include_router(reminders_router)
app.include_router(chat_router)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
async def root():
    return {"message": "Function FastAPI"}
