"""Serves several profiles from one process. A proxy forwards attribute access to the current profile's core."""
from __future__ import annotations

import contextvars
import threading
from pathlib import Path

from . import profiles
from .config import active_profile, load_config
from .service import Chimera

_current: contextvars.ContextVar[str | None] = contextvars.ContextVar("chimera_profile", default=None)


class Registry:
    def __init__(self, base: Chimera, config_path: str | Path | None = None):
        self.base = base
        self.root = base.cfg.root
        self.config_path = config_path or (self.root / "chimera.toml")
        self.default_slug = base.cfg.profile.slug
        self._cores: dict[str, Chimera] = {self.default_slug: base}
        self._lock = threading.Lock()

    @property
    def active(self) -> str:
        return self.default_slug

    def known(self, slug: str) -> bool:
        return slug == "default" or (self.root / "profiles" / slug / "profile.toml").exists()

    def get(self, slug: str | None = None) -> Chimera:
        slug = slug or _current.get() or self.default_slug
        with self._lock:
            core = self._cores.get(slug)
            if core is None:
                if not self.known(slug):
                    raise KeyError(slug)
                cfg = load_config(self.config_path, profile=slug, root=self.root)
                core = Chimera(cfg, llm=self.base.llm)
                self._cores[slug] = core
            return core

    def forget(self, slug: str) -> None:
        with self._lock:
            self._cores.pop(slug, None)

    def switch(self, slug: str) -> Chimera:
        core = self.get(slug)
        self.default_slug = slug
        profiles.set_active(self.root, slug)
        return core

    def use(self, slug: str | None):
        return _current.set(slug)

    def reset(self, token) -> None:
        _current.reset(token)

    def listing(self) -> list[dict]:
        return profiles.list_profiles(self.root, active=self.default_slug)


class CoreProxy:
    """Behaves like a Chimera; resolves to the profile chosen for this request (or the switched default)."""
    def __init__(self, registry: Registry):
        object.__setattr__(self, "_registry", registry)

    def __getattr__(self, name):
        return getattr(self._registry.get(), name)
