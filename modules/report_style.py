"""Shared, project-local typography and background choices for document rendering."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ReportStyle:
    """Store a font family, point size and background, using the renderer's defaults when unset."""

    font_family: str | None = None
    font_size: int | None = None
    background: str = "light"

    def __post_init__(self):
        family = self.font_family
        if family is not None and (not isinstance(family, str) or not family.strip()
                                   or not family.isprintable() or "<" in family or ">" in family):
            raise ValueError("Invalid report font family.")
        if self.font_size is not None and (type(self.font_size) is not int or not 1 <= self.font_size <= 144):
            raise ValueError("Invalid report font size.")
        if self.background not in ("light", "dark"):
            raise ValueError("Invalid report background.")

    @classmethod
    def from_dict(cls, data):
        """Validate the style object in a project manifest."""
        try:
            return cls(**data)
        except TypeError as exc:
            raise ValueError("Invalid report style.") from exc

    @property
    def colors(self):
        """Return the document foreground and page colors."""
        return ("#f1f3f4", "#202124") if self.background == "dark" else ("#1f2933", "#ffffff")
