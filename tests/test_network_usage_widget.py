import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from widgets.stats import NetworkUsagePopover, NetworkUsageWidget


class NetworkUsagePopoverStyleTest(unittest.TestCase):
    """The popover exposes its scoped visual sections for theming."""

    def test_popover_has_header_metric_cards_and_chart_surface(self):
        parent = SimpleNamespace(format_speed=lambda speed: f"{speed} B/s")
        popover = NetworkUsagePopover(parent=parent)
        classes = set()
        widgets = [popover]

        while widgets:
            widget = widgets.pop()
            classes.update(widget.get_style_context().list_classes())
            get_children = getattr(widget, "get_children", None)
            if get_children is not None:
                widgets.extend(get_children())

        self.assertTrue(
            {
                "network-usage-popover",
                "network-usage-title",
                "network-usage-metric",
                "network-usage-chart",
            }.issubset(classes)
        )


class NetworkUsagePopoverSamplingTest(unittest.TestCase):
    """Popover graph sampling follows visibility."""

    def test_graph_receives_samples_only_while_popover_is_visible(self):
        popover = Mock()
        popover.get_visible.return_value = True
        graph_content = Mock()
        widget = SimpleNamespace(popup=popover, _network_popover=graph_content)

        NetworkUsageWidget._update_popover_sample(widget, 2048, 1024)

        graph_content.update_rates.assert_called_once_with(2048, 1024)

        popover.get_visible.return_value = False
        graph_content.update_rates.reset_mock()

        NetworkUsageWidget._update_popover_sample(widget, 4096, 2048)

        graph_content.update_rates.assert_not_called()


if __name__ == "__main__":
    unittest.main()
