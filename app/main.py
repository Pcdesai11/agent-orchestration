"""Vercel and other hosts look for a FastAPI instance in app/main.py."""

from app.api.main import app

__all__ = ["app"]
