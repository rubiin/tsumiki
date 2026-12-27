import unittest
from unittest import mock

from shared import list_row


class ListRowTextTest(unittest.TestCase):
    """List-row text keeps label options and optional subtitle in one place."""

    def test_builds_title_and_subtitle_with_shared_layout_options(self):
        title = mock.Mock(name="title-label")
        subtitle = mock.Mock(name="subtitle-label")
        column = mock.Mock(name="column")
        with (
            mock.patch.object(
                list_row, "Label", side_effect=[title, subtitle]
            ) as label,
            mock.patch.object(list_row, "Box", return_value=column) as box,
        ):
            actual_column, actual_title, actual_subtitle = list_row.list_row_text(
                "Title",
                "Subtitle",
                title_classes=["title"],
                subtitle_classes=["subtitle"],
                ellipsization="none",
                spacing=3,
                justification="left",
            )

        self.assertIs(column, actual_column)
        self.assertIs(title, actual_title)
        self.assertIs(subtitle, actual_subtitle)
        self.assertEqual("Title", label.call_args_list[0].kwargs["label"])
        self.assertEqual(["title"], label.call_args_list[0].kwargs["style_classes"])
        self.assertEqual("Subtitle", label.call_args_list[1].kwargs["label"])
        self.assertEqual(["subtitle"], label.call_args_list[1].kwargs["style_classes"])
        self.assertEqual("none", label.call_args_list[0].kwargs["ellipsization"])
        self.assertEqual("left", label.call_args_list[1].kwargs["justification"])
        self.assertEqual((title, subtitle), box.call_args.kwargs["children"])
        self.assertEqual(3, box.call_args.kwargs["spacing"])

    def test_title_only_has_no_subtitle_label(self):
        with (
            mock.patch.object(list_row, "Label", return_value=mock.Mock()) as label,
            mock.patch.object(list_row, "Box", return_value=mock.Mock()),
        ):
            _column, _title, subtitle = list_row.list_row_text("Title")

        self.assertIsNone(subtitle)
        label.assert_called_once()


if __name__ == "__main__":
    unittest.main()
