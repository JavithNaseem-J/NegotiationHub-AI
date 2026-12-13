"""ASGI entry point; the reusable app factory lives in app.application."""

from app.application import create_app, selector_loop_factory

app = create_app()

__all__ = ["app", "create_app", "selector_loop_factory"]
