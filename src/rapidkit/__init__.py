"""Reusable FastAPI and SQLModel application infrastructure."""

from importlib.metadata import version

__version__ = version("rapidkit-orm")

from rapidkit.application import create_app
from rapidkit.config import Settings
from rapidkit.db import Database, Repository
from rapidkit.models import BaseModel, OwnedModel
from rapidkit.ownership import DataContext

__all__ = [
    "__version__",
    "BaseModel",
    "DataContext",
    "Database",
    "OwnedModel",
    "Repository",
    "Settings",
    "create_app",
]
