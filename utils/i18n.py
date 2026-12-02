"""Internationalization (i18n) support for Tsumiki."""

import os

from fabric.utils import logger

from utils.colors import Colors
from utils.singleton import SingletonMixin

DEFAULT_LANGUAGE = "en"


class I18n(SingletonMixin):
    """Internationalization manager that loads and provides translations."""

    __slots__ = ("_fallback", "_language", "_translations")

    def __init__(self):
        if not self._init_once():
            return

        self._translations: dict[str, str] = {}
        self._language: str = DEFAULT_LANGUAGE
        self._fallback: dict[str, str] = {}

    def load(self, language: str) -> None:
        """Load translations for the specified language."""
        self._language = language

        # Always load English as fallback
        if language != DEFAULT_LANGUAGE:
            self._fallback = self._load_language_file(DEFAULT_LANGUAGE)

        self._translations = self._load_language_file(language)

        logger.info(f"[I18n] Loaded translations for '{language}'")

    def _load_language_file(self, lang: str) -> dict[str, str]:
        """Load a language file from assets/i18n/."""
        from utils.constants import ASSETS_DIR
        from utils.functions import read_json_file

        file_path = os.path.join(ASSETS_DIR, "i18n", f"{lang}.json")

        if not os.path.exists(file_path):
            logger.warning(
                f"{Colors.WARNING}[I18n] Language file not found: {file_path}"
            )
            return {}

        data = read_json_file(file_path)
        if not isinstance(data, dict):
            logger.error(
                f"{Colors.ERROR}[I18n] Failed to load {file_path}: invalid JSON data"
            )
            return {}

        return self._flatten_dict(data)

    def _flatten_dict(self, d: dict, prefix: str = "") -> dict[str, str]:
        """Flatten a nested dictionary to dot-notation keys."""
        items: dict[str, str] = {}
        for key, value in d.items():
            new_key = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                items.update(self._flatten_dict(value, new_key))
            else:
                items[new_key] = str(value)
        return items

    def translate(self, key: str, **kwargs) -> str:
        """Translate a dot-notation *key*, falling back to English then to the key.

        **kwargs are interpolated with :meth:`str.format`; a bad format spec
        returns the untranslated text.
        """
        text = self._translations.get(key)

        if text is None:
            text = self._fallback.get(key)

        if text is None:
            return key

        if kwargs:
            try:
                return text.format(**kwargs)
            except (KeyError, ValueError):
                return text

        return text

    @property
    def language(self) -> str:
        """Get the current language code."""
        return self._language


# Module-level convenience function
def _(key: str, **kwargs) -> str:
    """Translate a key to the current language."""
    return get_i18n().translate(key, **kwargs)


def get_i18n() -> I18n:
    """Get the singleton I18n instance."""
    return I18n()
