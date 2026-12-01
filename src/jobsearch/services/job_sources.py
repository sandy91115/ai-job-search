"""Installed job-source adapter discovery and the adapter contract."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from typing import Protocol

from jobsearch.core.config import Settings
from jobsearch.integrations.greenhouse import GreenhouseSource
from jobsearch.schemas import JobSearchFilters

ENTRY_POINT_GROUP = "jobsearch.job_sources"


class JobSourceAdapter(Protocol):
    """An installed adapter searches one portal and returns its raw job records."""

    name: str

    def search(self, filters: JobSearchFilters) -> Iterable[Mapping[str, object]]: ...


@dataclass(frozen=True)
class AdapterLoadFailure:
    name: str
    error_type: str


@dataclass(frozen=True)
class SourceRegistry:
    adapters: tuple[JobSourceAdapter, ...]
    failures: tuple[AdapterLoadFailure, ...]

    @classmethod
    def discover(cls, settings: Settings | None = None) -> "SourceRegistry":
        adapters: list[JobSourceAdapter] = (
            [GreenhouseSource(settings.workspace, board) for board in settings.greenhouse_boards]
            if settings is not None
            else []
        )
        failures: list[AdapterLoadFailure] = []
        names = {adapter.name for adapter in adapters}
        points: list[EntryPoint] = sorted(
            entry_points().select(group=ENTRY_POINT_GROUP), key=lambda point: point.name
        )
        for point in points:
            try:
                loaded = point.load()
                adapter = (
                    loaded()
                    if isinstance(loaded, type)
                    or (callable(loaded) and not hasattr(loaded, "search"))
                    else loaded
                )
                name = str(getattr(adapter, "name", point.name)).strip()
                if not name or len(name) > 100 or name in names:
                    raise ValueError("invalid or duplicate adapter name")
                if not callable(getattr(adapter, "search", None)):
                    raise TypeError("adapter does not implement search(filters)")
                names.add(name)
                adapters.append(adapter)
            except Exception as error:
                failures.append(AdapterLoadFailure(point.name[:100], type(error).__name__[:160]))
        return cls(tuple(adapters), tuple(failures))
