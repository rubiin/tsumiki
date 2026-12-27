"""Tests for the weather service's retry loop.

The harness borrows the real fetch method: only the HTTP session and the sleep
are stubbed, so the backoff is observed rather than assumed.
"""

import unittest
from unittest import mock

import httpx

from services import weather as weather_module
from services.weather import WeatherService

_PAYLOAD = {
    "current_weather": {
        "time": "2024-01-01T10:00",
        "temperature": 10,
        "windspeed": 5,
        "weathercode": 0,
    },
    "hourly": {
        "time": ["2024-01-01T10:00", "2024-01-01T11:00"],
        "relative_humidity_2m": [50, 55],
        "temperature_2m": [10.0, 11.0],
        "weathercode": [0, 1],
    },
    "daily": {
        "sunrise": ["2024-01-01T06:00"],
        "sunset": ["2024-01-01T18:00"],
    },
}


class _OpenMeteoHarness:
    """Real Open-Meteo fetch logic with geocoding and transport stubbed out."""

    _fetch_openmeteo_weather = WeatherService._fetch_openmeteo_weather
    _map_weather_code = WeatherService._map_weather_code
    _get_weather_description = WeatherService._get_weather_description
    _openmeteo_hour_index = staticmethod(WeatherService._openmeteo_hour_index)
    _openmeteo_current = WeatherService._openmeteo_current
    _openmeteo_hourly = WeatherService._openmeteo_hourly
    _daily_time_value = staticmethod(WeatherService._daily_time_value)
    _openmeteo_daily = WeatherService._openmeteo_daily

    def __init__(self):
        self.api_url = "https://api.open-meteo.com/v1/forecast"

    def _geocode_location(self, _location):
        return (52.0, 13.0)


def _session(*payloads):
    session = mock.Mock()
    responses = []
    for payload in payloads:
        response = mock.Mock()
        response.json.return_value = payload
        responses.append(response)
    session.get.side_effect = responses
    return session


class RetryBackoffTest(unittest.TestCase):
    """Every attempt has to pay the backoff, not just the failing transport."""

    def setUp(self):
        patcher = mock.patch.object(weather_module.time, "sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def _fetch(self, *payloads, retries=3, delay=2.0):
        session = _session(*payloads)
        with mock.patch("utils.functions.get_http_client", return_value=session):
            result = _OpenMeteoHarness()._fetch_openmeteo_weather(
                "Berlin", retries=retries, delay=delay
            )
        return result, session

    def test_an_empty_payload_backs_off_before_retrying(self):
        """Three back-to-back requests is the opposite of a retry strategy."""
        result, session = self._fetch({}, {}, {})

        self.assertIsNone(result)
        self.assertEqual(3, session.get.call_count)
        self.assertEqual(
            [mock.call(2.0), mock.call(4.0), mock.call(6.0)],
            self.sleep.call_args_list,
        )

    def test_a_half_empty_payload_backs_off_too(self):
        result, session = self._fetch({"current_weather": {}}, {}, {})

        self.assertIsNone(result)
        self.assertEqual(3, session.get.call_count)
        self.assertEqual(3, self.sleep.call_count)

    def test_a_transient_empty_payload_still_returns_data(self):
        result, session = self._fetch({}, _PAYLOAD)

        self.assertIsNotNone(result)
        self.assertEqual(2, session.get.call_count)
        self.assertEqual([mock.call(2.0)], self.sleep.call_args_list)
        self.assertEqual("Berlin", result["location"])
        self.assertEqual("10", result["current"]["temp_C"])

    def test_a_transport_failure_still_backs_off(self):
        session = mock.Mock()
        session.get.side_effect = [
            httpx.RequestError("down"),
            httpx.RequestError("down"),
        ]
        with (
            mock.patch("utils.functions.get_http_client", return_value=session),
            mock.patch.object(weather_module, "logger") as logger,
        ):
            result = _OpenMeteoHarness()._fetch_openmeteo_weather(
                "Berlin", retries=2, delay=1.5
            )

        self.assertIsNone(result)
        self.assertEqual([mock.call(1.5), mock.call(3.0)], self.sleep.call_args_list)
        # loguru does not interpolate %s, so the cause has to be in the message.
        logged = " ".join(
            " ".join(str(part) for part in call.args)
            for call in logger.exception.call_args_list
        )
        self.assertIn("down", logged)


class ForecastEntryProjectionTest(unittest.TestCase):
    """Coherent forecast entries are projected at the forecast location's local time."""

    def test_skips_the_current_in_progress_hour_and_stops_at_midnight(self):
        hourly = [
            {
                "time": "2024-01-01T12:00",
                "weatherCode": "113",
                "tempC": "20",
                "tempF": "68",
            },
            {
                "time": "2024-01-01T13:00",
                "weatherCode": "116",
                "tempC": "21",
                "tempF": "70",
            },
            {
                "time": "2024-01-01T23:00",
                "weatherCode": "119",
                "tempC": "12",
                "tempF": "54",
            },
            {
                "time": "2024-01-02T00:00",
                "weatherCode": "122",
                "tempC": "10",
                "tempF": "50",
            },
        ]

        entries = WeatherService.project_forecast_entries(
            hourly,
            "2024-01-01T12:45",
            temperature_unit="celsius",
        )

        self.assertEqual(["13:00", "23:00"], [entry["time"] for entry in entries])

    def test_returns_only_up_to_four_upcoming_entries(self):
        hourly = [
            {
                "time": "2024-01-01T13:00",
                "weatherCode": "113",
                "tempC": "20",
                "tempF": "68",
            },
            {
                "time": "2024-01-01T14:00",
                "weatherCode": "116",
                "tempC": "21",
                "tempF": "70",
            },
            {
                "time": "2024-01-01T15:00",
                "weatherCode": "119",
                "tempC": "19",
                "tempF": "66",
            },
            {
                "time": "2024-01-01T16:00",
                "weatherCode": "122",
                "tempC": "18",
                "tempF": "64",
            },
            {
                "time": "2024-01-01T17:00",
                "weatherCode": "143",
                "tempC": "17",
                "tempF": "63",
            },
        ]

        entries = WeatherService.project_forecast_entries(
            hourly,
            "2024-01-01T12:45",
            temperature_unit="fahrenheit",
        )

        self.assertEqual(4, len(entries))
        self.assertEqual(
            ["68°F", "70°F", "66°F", "64°F"],
            [entry["temperature"] for entry in entries],
        )


class GeocodeFailureLogTest(unittest.TestCase):
    """The offline path must log the reason instead of dropping the format arg."""

    def test_the_geocode_failure_logs_its_cause(self):
        session = mock.Mock()
        session.get.side_effect = httpx.RequestError("no network")
        service = WeatherService.__new__(WeatherService)
        service.geocode_url = "https://geocoding-api.open-meteo.com/v1/search"

        with (
            mock.patch("utils.functions.get_http_client", return_value=session),
            mock.patch.object(weather_module, "logger") as logger,
        ):
            coords = service._geocode_location("Berlin")

        self.assertIsNone(coords)
        logger.exception.assert_called_once()
        message = logger.exception.call_args.args[0]
        self.assertIn("no network", message)


if __name__ == "__main__":
    unittest.main()
