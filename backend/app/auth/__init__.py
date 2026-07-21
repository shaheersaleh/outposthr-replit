"""Authentication feature package for the Outpost API.

Import the integration entry point from ``app.auth.router``. Keeping package
initialization lightweight lets the domain and security tests run independently
of the foundation-owned FastAPI application setup.
"""
