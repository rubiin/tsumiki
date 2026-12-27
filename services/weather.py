import json
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime

from fabric.utils import logger, os, time

from utils.constants import WEATHER_CACHE_FILE
from utils.decorators import run_worker_with_idle
from utils.functions import convert_to_12hr_format, read_json_file, write_json_file

from .base import SingletonService

_WEATHER_CODE_MAP = {
    0: 113,
    1: 116,
    2: 119,
    3: 122,
    45: 143,
    48: 143,
    51: 176,
    53: 176,
    55: 176,
    56: 182,
    57: 182,
    61: 293,
    63: 302,
    65: 308,
    66: 281,
    67: 284,
    71: 338,
    73: 371,
    75: 395,
    77: 371,
    80: 353,
    81: 356,
    82: 359,
    85: 368,
    86: 395,
    95: 389,
    96: 392,
    99: 395,
}
_WEATHER_DESCRIPTIONS = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow fall",
    73: "Moderate snow fall",
    75: "Heavy snow fall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


class WeatherService(SingletonService):
    """Lightweight singleton to fetch and cache weather from Open-Meteo or wttr.in."""

    def __init__(
        self,
        api_url: str = "https://api.open-meteo.com/v1/forecast",
        geocode_url: str = "https://geocoding-api.open-meteo.com/v1/search",
        provider: str = "open-meteo",  # "open-meteo" or "wttr"
        wttr_url_template: str = "https://wttr.in/{location}?format=j1",
    ):
        super().__init__()

        self.api_url = api_url
        self.geocode_url = geocode_url
        self.provider = provider.lower()
        self.wttr_url_template = wttr_url_template

    def _geocode_location(self, location: str) -> tuple[float, float] | None:
        """Convert location name to latitude and longitude using Nominatim."""
        import httpx

        from utils.functions import get_http_client

        session = get_http_client()
        params = {"name": location, "count": 10, "language": "en", "format": "json"}
        try:
            response = session.get(self.geocode_url, params=params, timeout=10.0)
            response.raise_for_status()
            data = response.json()
            data = data.get("results", [])
            if data:
                lat = float(data[0]["latitude"])
                lon = float(data[0]["longitude"])
                return lat, lon
        except (
            httpx.RequestError,
            KeyError,
            IndexError,
            ValueError,
            json.JSONDecodeError,
        ) as e:
            logger.exception(f"Error geocoding location: {e}")
        return None

    def _map_weather_code(self, code: int) -> int:
        """Map Open-Meteo weather codes to wttr.in compatible codes."""
        return _WEATHER_CODE_MAP.get(code, 113)

    def _get_weather_description(self, code: int) -> str:
        """Get weather description from Open-Meteo weather code."""
        return _WEATHER_DESCRIPTIONS.get(code, "Clear sky")

    def simple_weather_info(
        self, location: str, retries: int = 3, delay: float = 2.0
    ) -> dict | None:

        try:
            """Fetch weather data from the configured API provider."""
            if self.provider == "wttr":
                return self._fetch_wttr_weather(location, retries, delay)
            # open meteo is the default
            return self._fetch_openmeteo_weather(location, retries, delay)

        except Exception as e:
            logger.error(f"Failed to fetch weather: {e}")

    def _fetch_wttr_weather(
        self, location: str, retries: int = 3, delay: float = 2.0
    ) -> dict | None:
        """Fetch weather data from wttr.in API."""
        import httpx

        from utils.functions import get_http_client

        session = get_http_client()
        url = self.wttr_url_template.format(
            location=httpx.utils.quote(location.title())
        )

        for attempt in range(retries):
            try:
                response = session.get(url, timeout=10.0)
                response.raise_for_status()
                data = response.json()

                # Extract only necessary parts and discard rest
                weather = data.get("weather", [{}])
                return {
                    "location": (
                        data.get("nearest_area", [{}])[0]
                        .get("areaName", [{}])[0]
                        .get("value", location)
                        .capitalize()
                    ),
                    "current": data.get("current_condition", [{}])[0],
                    "hourly": weather[0].get("hourly", []),
                    "daily": self._wttr_daily(weather),
                    "astronomy": weather[0].get("astronomy", [{}])[0],
                }

            except (httpx.RequestError, KeyError, IndexError, json.JSONDecodeError):
                time.sleep(delay * (attempt + 1))

        return None

    @staticmethod
    def project_forecast_entries(
        hourly: list[dict],
        location_local_now: str,
        temperature_unit: str = "celsius",
    ) -> list[dict]:
        """Project provider hourly records into the next four local entries."""
        try:
            current = datetime.fromisoformat(location_local_now.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            current = None

        projected: list[dict] = []
        for entry in hourly:
            raw_time = str(entry.get("time", ""))
            try:
                if "T" in raw_time:
                    entry_time = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
                else:
                    entry_time = datetime.strptime(raw_time, "%H%M")
                    if current is not None:
                        entry_time = entry_time.replace(
                            year=current.year,
                            month=current.month,
                            day=current.day,
                        )
            except (TypeError, ValueError):
                continue

            if current is not None:
                if entry_time.replace(tzinfo=None) <= current.replace(tzinfo=None):
                    continue
                if entry_time.date() != current.date():
                    break

            display_time = entry_time.strftime("%H:%M")
            temperature = (
                f"{entry.get('tempC', '')}°C"
                if temperature_unit == "celsius"
                else f"{entry.get('tempF', '')}°F"
            )
            projected.append(
                {
                    "time": display_time,
                    "weatherCode": str(entry.get("weatherCode", "113")),
                    "temperature": temperature,
                }
            )
            if len(projected) == 4:
                break
        return projected

    @staticmethod
    def _openmeteo_hour_index(hourly: dict, current_time: str) -> int:
        if not current_time:
            return 0
        try:
            return hourly["time"].index(current_time)
        except ValueError:
            return 0

    @staticmethod
    def _daily_time_value(daily: dict, key: str) -> str:
        values = daily.get(key)
        if not values:
            return ""
        return values[0].split("T")[1]

    def _openmeteo_daily(self, daily: dict) -> list[dict]:
        items = []
        days = daily.get("time", [])
        for i in range(min(7, len(days))):
            code = (daily.get("weathercode") or [0] * len(days))[i]
            tmax = (daily.get("temperature_2m_max") or [0] * len(days))[i]
            tmin = (daily.get("temperature_2m_min") or [0] * len(days))[i]
            items.append(
                {
                    "date": days[i],
                    "weatherCode": str(self._map_weather_code(code)),
                    "maxC": str(int(tmax)),
                    "minC": str(int(tmin)),
                    "maxF": str(int(tmax * 9 / 5 + 32)),
                    "minF": str(int(tmin * 9 / 5 + 32)),
                }
            )
        return items

    def _wttr_daily(self, weather: list[dict]) -> list[dict]:
        items = []
        for day in weather[:7]:
            hourly = day.get("hourly", [])
            mid = hourly[min(4, len(hourly) - 1)] if hourly else {}
            code = str(mid.get("weatherCode", "113"))
            items.append(
                {
                    "date": day.get("date", ""),
                    "weatherCode": code,
                    "maxC": str(day.get("maxtempC", "")),
                    "minC": str(day.get("mintempC", "")),
                    "maxF": str(day.get("maxtempF", "")),
                    "minF": str(day.get("mintempF", "")),
                }
            )
        return items

    def _openmeteo_current(
        self, current_weather: dict, hourly: dict, current_index: int
    ) -> dict:
        temp_c = int(current_weather.get("temperature", 0))
        wind_ms = current_weather.get("windspeed", 0)
        return {
            "time": str(current_weather.get("time", "")),
            "weatherDesc": [
                {
                    "value": self._get_weather_description(
                        current_weather.get("weathercode", 0)
                    )
                }
            ],
            "humidity": str(hourly["relative_humidity_2m"][current_index]),
            "windspeedKmph": str(int(wind_ms * 3.6)),  # m/s to km/h
            "windspeedMiles": str(int(wind_ms * 2.237)),  # m/s to mph
            "temp_C": str(temp_c),
            "temp_F": str(int(temp_c * 9 / 5 + 32)),
            "weatherCode": str(
                self._map_weather_code(current_weather.get("weathercode", 0))
            ),
        }

    def _openmeteo_hourly(self, hourly: dict) -> list[dict]:
        items = []
        for i in range(min(24, len(hourly["time"]))):
            temp_c = int(hourly["temperature_2m"][i])
            items.append(
                {
                    "time": hourly["time"][i].split("T")[1].replace(":", ""),
                    "weatherCode": str(
                        self._map_weather_code(hourly["weathercode"][i])
                    ),
                    "tempC": str(temp_c),
                    "tempF": str(int(temp_c * 9 / 5 + 32)),
                }
            )
        return items

    def _fetch_openmeteo_weather(
        self, location: str, retries: int = 3, delay: float = 2.0
    ) -> dict | None:
        """Fetch weather data from Open-Meteo API."""
        import httpx

        from utils.functions import get_http_client

        session = get_http_client()
        coords = self._geocode_location(location)
        if not coords:
            return None

        lat, lon = coords
        params = {
            "latitude": lat,
            "longitude": lon,
            "current_weather": "true",
            "hourly": "temperature_2m,relative_humidity_2m,windspeed_10m,weathercode",
            "daily": "sunrise,sunset,weathercode,temperature_2m_max,temperature_2m_min",
            "timezone": "auto",
            "forecast_days": 7,
        }

        for attempt in range(retries):
            # Every attempt pays the backoff: an empty payload is the case most
            # likely to resolve itself on the next request.
            backoff = delay * (attempt + 1)
            try:
                response = session.get(self.api_url, params=params, timeout=10.0)
                response.raise_for_status()
                data = response.json()

                current_weather = data.get("current_weather", {})
                hourly = data.get("hourly", {})
                daily = data.get("daily", {})
                if not current_weather or not hourly:
                    time.sleep(backoff)
                    continue

                current_index = self._openmeteo_hour_index(
                    hourly, current_weather.get("time", "")
                )
                return {
                    "location": location.title(),
                    "current": self._openmeteo_current(
                        current_weather, hourly, current_index
                    ),
                    "hourly": self._openmeteo_hourly(hourly),
                    "daily": self._openmeteo_daily(daily),
                    "astronomy": {
                        "sunrise": convert_to_12hr_format(
                            self._daily_time_value(daily, "sunrise")
                        ),
                        "sunset": convert_to_12hr_format(
                            self._daily_time_value(daily, "sunset")
                        ),
                    },
                }

            except (
                httpx.RequestError,
                KeyError,
                IndexError,
                ValueError,
                json.JSONDecodeError,
            ) as e:
                logger.exception(f"Error fetching weather data: {e}")
                time.sleep(backoff)

        return None

    def get_weather(
        self, location: str, ttl: int = 3600, refresh: bool = False
    ) -> dict | None:
        now = time.time()

        if not refresh and os.path.exists(WEATHER_CACHE_FILE):
            try:
                if now - os.path.getmtime(WEATHER_CACHE_FILE) < ttl:
                    cached_data = read_json_file(WEATHER_CACHE_FILE)
                    if not isinstance(cached_data, dict):
                        raise ValueError("invalid cache payload")

                    # Check if cached provider and location match current ones
                    cached_provider = cached_data.get("provider")
                    cached_location = cached_data.get("cached_location")
                    if cached_provider == self.provider and cached_location == location:
                        return cached_data
                    # Provider or location mismatch, remove old cache
                    with suppress(OSError, PermissionError):
                        os.remove(WEATHER_CACHE_FILE)
            except (OSError, PermissionError, ValueError) as e:
                logger.warning(f"Failed to read cache file, will fetch fresh data: {e}")
                # Remove corrupted cache file
                with suppress(OSError, PermissionError):
                    os.remove(WEATHER_CACHE_FILE)
            except Exception as e:
                logger.exception(f"Unexpected error reading cache: {e}")
                # Remove potentially corrupted cache file
                with suppress(OSError, PermissionError):
                    os.remove(WEATHER_CACHE_FILE)

        weather = self.simple_weather_info(location)
        if weather:
            # Add provider and location to cached data
            weather["provider"] = self.provider
            weather["cached_location"] = location
            write_json_file(WEATHER_CACHE_FILE, weather)

        return weather

    def get_weather_async(
        self,
        location: str,
        callback: Callable[[dict | None], None],
        ttl: int = 3600,
        refresh: bool = False,
    ):
        run_worker_with_idle(
            self.get_weather, callback, location, ttl=ttl, refresh=refresh
        )

    def set_provider(self, provider: str):
        """Set the weather API provider ('open-meteo' or 'wttr')."""
        self.provider = provider.lower()
        # Cache will be invalidated automatically when provider mismatch is detected
