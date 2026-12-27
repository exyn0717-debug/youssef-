"""Isolate the optional server from real credentials during tests."""
import os
import tempfile


os.environ["METHOD_ENV"] = "development"
os.environ["METHOD_SESSION_SECRET"] = "test-only-session-secret-with-32-characters"
os.environ["METHOD_DATA_DIR"] = tempfile.mkdtemp(prefix="eng-youssef-tests-")
os.environ.pop("GOOGLE_CLIENT_ID", None)
os.environ.pop("GOOGLE_CLIENT_SECRET", None)
os.environ.pop("GOOGLE_REDIRECT_URI", None)
os.environ.pop("METHOD_PUBLIC_ORIGIN", None)
