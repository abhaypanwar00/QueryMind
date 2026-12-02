"""The HTTP API: `querymind serve` runs it with uvicorn; interactive docs are served at /docs.

app.py       the FastAPI application: routes, error handlers, sign-in, the web app's files
service.py   what the routes work with: the agent, the databases and the app database
schemas.py   request and response bodies
deps.py      route dependencies: the signed-in user, their own model key, rate limits
errors.py    short, safe error messages (model failures, invalid requests)
streaming.py server-sent events for answers streamed step by step
routes/      the routes, one module per area (system, databases, questions, chats, account)
"""

from querymind.api.app import create_app
from querymind.api.service import Service, build_service, database_names

__all__ = ["Service", "build_service", "create_app", "database_names"]
