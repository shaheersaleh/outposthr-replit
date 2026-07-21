__all__ = ["create_router", "recover_resume_processing", "stop_resume_processing"]


def __getattr__(name: str):
    if name in __all__:
        from . import router

        return getattr(router, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
