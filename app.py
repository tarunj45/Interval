"""Vercel entry point for the Interval Flask app."""

import os

os.environ.setdefault("INTERVAL_RUNTIME", "vercel")

from backend.app import app
