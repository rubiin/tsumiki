from collections.abc import Callable
from contextlib import suppress

from fabric.utils import DesktopApp

MatchScore = Callable[[DesktopApp, str, float], float]
FindApp = Callable[[str], DesktopApp | None]
ReadJsonFile = Callable[[str], dict | list | None]
WriteJsonFile = Callable[[str, dict | list], object]


def _app_ignore_keys(app: DesktopApp) -> set[str]:
    """Names an ``ignored`` entry may use for *app*: desktop id, name, wm class."""
    keys = {
        value.casefold()
        for value in (app.name, app.display_name, app.window_class)
        if value
    }
    with suppress(Exception):
        # The desktop file id (e.g. "firefox.desktop") sits behind _app.
        desktop_id = app._app.get_id()
        if desktop_id:
            keys.add(desktop_id.casefold())
            keys.add(desktop_id.removesuffix(".desktop").casefold())
    return keys


class _SectionHeader:
    """Sentinel yielded by the default view to interleave a list header."""

    __slots__ = ("title",)

    def __init__(self, title: str):
        self.title = title


class AppSearch:
    """App source, ranking, default-view, and launch-count helpers."""

    @staticmethod
    def load_apps(source: list[DesktopApp], ignored: set[str]) -> list[DesktopApp]:
        """Return apps from *source* whose ignore keys are disjoint from *ignored*."""
        if not ignored:
            return source
        return [app for app in source if ignored.isdisjoint(_app_ignore_keys(app))]

    @staticmethod
    def filter_applications(
        apps: list[DesktopApp],
        query: str,
        threshold: float,
        match_score: MatchScore,
    ) -> list[DesktopApp]:
        """Return matching apps, best first; ties keep source order."""
        query_lower = query.casefold()
        if not query_lower:
            return list(apps)

        scored = [
            (match_score(app, query_lower, threshold), app)
            for app in apps
        ]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [app for score, app in scored if score > 0]

    @staticmethod
    def pinned_apps(
        find_app: FindApp,
        read_json: ReadJsonFile,
        pinned_file: str,
        limit: int,
    ) -> list[DesktopApp]:
        """Resolve pinned app ids to desktop apps, preserving pinned order."""
        ids = read_json(pinned_file)
        if not isinstance(ids, list):
            return []

        apps: list[DesktopApp] = []
        seen: set[str] = set()
        for app_id in ids:
            if len(apps) >= limit:
                break
            app = find_app(str(app_id))
            if app is None or not app.name or app.name in seen:
                continue
            seen.add(app.name)
            apps.append(app)
        return apps

    @staticmethod
    def frequent_apps(
        usage: dict[str, int],
        excluded: set[str],
        find_app: FindApp,
        limit: int,
    ) -> list[DesktopApp]:
        """Return most-launched apps, skipping names already shown."""
        apps: list[DesktopApp] = []
        seen = set(excluded)
        for name, count in sorted(
            usage.items(), key=lambda item: item[1], reverse=True
        ):
            if count <= 0 or len(apps) >= limit:
                break
            app = find_app(name)
            if app is None or not app.name or app.name in seen:
                continue
            seen.add(app.name)
            apps.append(app)
        return apps

    @staticmethod
    def default_view(
        all_apps: list[DesktopApp],
        find_app: FindApp,
        read_json: ReadJsonFile,
        pinned_file: str,
        usage: dict[str, int],
        pinned_limit: int,
        frequent_limit: int,
    ) -> tuple[list[DesktopApp | _SectionHeader], DesktopApp | None]:
        """Build empty-query Pinned, Frequent, All apps sections and Enter target."""
        pinned = AppSearch.pinned_apps(
            find_app, read_json, pinned_file, pinned_limit
        )
        pinned_names = {app.name for app in pinned if app.name}
        frequent = AppSearch.frequent_apps(
            usage, pinned_names, find_app, frequent_limit
        )
        frequent_names = {app.name for app in frequent if app.name}
        shown = pinned_names | frequent_names
        rest = [app for app in all_apps if app.name not in shown]

        items: list[DesktopApp | _SectionHeader] = []
        if pinned:
            items.append(_SectionHeader("Pinned"))
            items.extend(pinned)
        if frequent:
            items.append(_SectionHeader("Frequent"))
            items.extend(frequent)
        items.append(_SectionHeader("All apps"))
        items.extend(rest)
        return items, (pinned or frequent or rest or [None])[0]

    @staticmethod
    def load_usage(read_json: ReadJsonFile, usage_file: str) -> dict[str, int]:
        """Load positive integer launch counts keyed by app name."""
        data = read_json(usage_file)
        if not isinstance(data, dict):
            return {}
        return {
            str(key): int(value)
            for key, value in data.items()
            if isinstance(value, (int, float)) and int(value) > 0
        }

    @staticmethod
    def record_launch(
        usage: dict[str, int],
        app: DesktopApp,
        write_json: WriteJsonFile,
        usage_file: str,
    ) -> None:
        """Increment *app*'s launch count and persist it for the next session."""
        key = app.name or app.display_name
        if not key:
            return
        usage[key] = usage.get(key, 0) + 1
        with suppress(OSError):
            write_json(usage_file, usage)
