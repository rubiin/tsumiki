import unittest

from utils.weather_icons import WEATHER_ICONS


class WeatherPayloadTest(unittest.TestCase):
    """Semantic aliases can share identical display data."""

    def test_thunder_quote_is_shared_by_semantic_payloads(self):
        self.assertEqual(WEATHER_ICONS["386"]["quote"], WEATHER_ICONS["389"]["quote"])


if __name__ == "__main__":
    unittest.main()
