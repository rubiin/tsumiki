from fabric.widgets.box import Box
from fabric.widgets.label import Label


def list_row_label(
    text: str,
    *,
    style_classes: list[str] | str | None = None,
    ellipsization: str = "end",
    **kwargs,
) -> Label:
    """Build a consistently aligned label for a list row."""
    return Label(
        label=text,
        h_align="start",
        v_align="center",
        h_expand=True,
        ellipsization=ellipsization,
        style_classes=style_classes,
        **kwargs,
    )


def list_row_text(
    title: str,
    subtitle: str | None = None,
    *,
    title_classes: list[str] | str | None = None,
    subtitle_classes: list[str] | str | None = None,
    ellipsization: str = "end",
    spacing: int = 1,
    justification: str | None = None,
) -> tuple[Box, Label, Label | None]:
    """Build a title and optional subtitle in a shared vertical text column."""
    label_kwargs = {"justification": justification} if justification else {}
    title_label = list_row_label(
        title,
        style_classes=title_classes,
        ellipsization=ellipsization,
        **label_kwargs,
    )
    subtitle_label = (
        list_row_label(
            subtitle,
            style_classes=subtitle_classes,
            ellipsization=ellipsization,
            **label_kwargs,
        )
        if subtitle is not None
        else None
    )
    labels = (
        (title_label, subtitle_label)
        if subtitle_label is not None
        else (title_label,)
    )
    column = Box(
        orientation="v",
        spacing=spacing,
        h_expand=True,
        v_align="center",
        children=labels,
    )
    return column, title_label, subtitle_label
