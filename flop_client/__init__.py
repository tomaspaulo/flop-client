"""Flop-aware inference client with two strictly separated lanes."""

from .client import Client, ChatResult
from .config import Config

__all__ = ["Client", "ChatResult", "Config"]
__version__ = "0.1.0"
