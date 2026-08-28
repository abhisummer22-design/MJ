"""Declarative base class for SQLAlchemy 2.x persistence models."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Shared SQLAlchemy Declarative Base metadata for all persistence models."""
