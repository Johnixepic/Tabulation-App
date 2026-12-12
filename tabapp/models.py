"""Data model for the Local Tabulation app.

Scoring model (from Miss Totolan.xlsx):
  - Each Round has its own max_score (e.g. Talent=10, Interview=30, Swimsuit/Gown=25).
  - A round score = mean of valid judge inputs for a candidate in that round.
  - Grand total = sum of the five round averages; rank descending.

Live-board concurrency: writes are append-only + idempotent (unique round/candidate/judge);
aggregates are recomputed from the Score log so reads never scan it under load.
"""
import re

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    """admin (full control) or judge (unique, named, scoreable)."""

    ROLE_ADMIN = "admin"
    ROLE_JUDGE = "judge"
    ROLE_CHOICES = [
        (ROLE_ADMIN, "Admin"),
        (ROLE_JUDGE, "Judge"),
    ]
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default=ROLE_JUDGE)

    # Personal appearance / usability preferences (per device login account).
    # Every slug doubles as a CSS hook: body gets class "theme-<slug>" and
    # style.css carries the matching palette block. Keep slugs ≤ 16 chars.
    # Themes come in light/dark families: the navbar toggle flips within the
    # family (DARK_PARTNERS) so a hue survives the mode switch. Midnight is
    # Guild's dark sibling (they share the orange accent); every other light
    # theme has its own "<hue>-night" counterpart. Dark-family themes also get
    # the shared "theme-night" body class for the common dark chrome.
    THEME_GUILD = "guild"
    THEME_DARK = "dark"
    THEME_SAPPHIRE = "sapphire"
    THEME_EMERALD = "emerald"
    THEME_RUBY = "ruby"
    THEME_ROYAL = "royal"
    THEME_GOLD = "gold"
    THEME_ROSE = "rose"
    THEME_TEAL = "teal"
    THEME_MONO = "mono"
    THEME_SAPPHIRE_NIGHT = "sapphire-night"
    THEME_EMERALD_NIGHT = "emerald-night"
    THEME_RUBY_NIGHT = "ruby-night"
    THEME_ROYAL_NIGHT = "royal-night"
    THEME_GOLD_NIGHT = "gold-night"
    THEME_ROSE_NIGHT = "rose-night"
    THEME_TEAL_NIGHT = "teal-night"
    THEME_MONO_NIGHT = "mono-night"
    THEME_CHOICES = [
        (THEME_GUILD, "Programmers Guild (light)"),
        (THEME_DARK, "Midnight (dark)"),
        (THEME_SAPPHIRE, "Sapphire (light blue)"),
        (THEME_EMERALD, "Emerald (green)"),
        (THEME_RUBY, "Ruby (red)"),
        (THEME_ROYAL, "Royal (purple)"),
        (THEME_GOLD, "Gold (amber)"),
        (THEME_ROSE, "Rose (pink)"),
        (THEME_TEAL, "Teal (sea green)"),
        (THEME_MONO, "Monochrome (slate)"),
        (THEME_SAPPHIRE_NIGHT, "Sapphire Night (dark blue)"),
        (THEME_EMERALD_NIGHT, "Emerald Night (dark green)"),
        (THEME_RUBY_NIGHT, "Ruby Night (dark red)"),
        (THEME_ROYAL_NIGHT, "Royal Night (dark purple)"),
        (THEME_GOLD_NIGHT, "Gold Night (dark amber)"),
        (THEME_ROSE_NIGHT, "Rose Night (dark pink)"),
        (THEME_TEAL_NIGHT, "Teal Night (dark teal)"),
        (THEME_MONO_NIGHT, "Monochrome Night (dark slate)"),
    ]
    # Light <-> dark partner for the navbar mode toggle. Unknown slugs fall
    # back to the Guild/Midnight pair.
    DARK_PARTNERS = {
        THEME_GUILD: THEME_DARK,
        THEME_DARK: THEME_GUILD,
        THEME_SAPPHIRE: THEME_SAPPHIRE_NIGHT,
        THEME_SAPPHIRE_NIGHT: THEME_SAPPHIRE,
        THEME_EMERALD: THEME_EMERALD_NIGHT,
        THEME_EMERALD_NIGHT: THEME_EMERALD,
        THEME_RUBY: THEME_RUBY_NIGHT,
        THEME_RUBY_NIGHT: THEME_RUBY,
        THEME_ROYAL: THEME_ROYAL_NIGHT,
        THEME_ROYAL_NIGHT: THEME_ROYAL,
        THEME_GOLD: THEME_GOLD_NIGHT,
        THEME_GOLD_NIGHT: THEME_GOLD,
        THEME_ROSE: THEME_ROSE_NIGHT,
        THEME_ROSE_NIGHT: THEME_ROSE,
        THEME_TEAL: THEME_TEAL_NIGHT,
        THEME_TEAL_NIGHT: THEME_TEAL,
        THEME_MONO: THEME_MONO_NIGHT,
        THEME_MONO_NIGHT: THEME_MONO,
    }
    TEXT_SIZE_NORMAL = "normal"
    TEXT_SIZE_LARGE = "large"
    TEXT_SIZE_CHOICES = [
        (TEXT_SIZE_NORMAL, "Normal"),
        (TEXT_SIZE_LARGE, "Large"),
    ]

    theme = models.CharField(max_length=16, choices=THEME_CHOICES, default=THEME_GUILD)
    text_size = models.CharField(max_length=6, choices=TEXT_SIZE_CHOICES, default=TEXT_SIZE_NORMAL)

    @classmethod
    def is_dark_theme(cls, theme):
        """True for Midnight and every "<hue>-night" sibling."""
        return bool(theme) and (theme == cls.THEME_DARK or theme.endswith("-night"))

    @classmethod
    def toggle_theme(cls, theme):
        """The light/dark partner of ``theme`` within its family.

        Unknown slugs (e.g. hand-edited DB values) fall back to the default
        Guild <-> Midnight pair so the toggle never dead-ends.
        """
        return cls.DARK_PARTNERS.get(theme, cls.THEME_DARK)

    def is_admin(self):
        return self.role == self.ROLE_ADMIN




def _default_brand_palette():
    """Serializable default palette for Brand.palette.

    Lives at module scope so Django's migration serializer can emit it into a
    migration file (a staticmethod / lambda cannot be serialized).

    Default = the Programmers Guild look: tinted canvas (#f5f6f8) with white
    card surfaces, black structure, orange emblem accent. Mirrors the :root
    defaults in style.css so pages render identically before/after branding
    loads.
    """
    return {
        "primary": "#111827",
        "accent": "#f97316",
        "bg": "#f5f6f8",
        "surface": "#ffffff",
        "text": "#111827",
    }


# The six palette keys every ColorTheme swatch carries (CSS custom-property
# names without the leading "--"). Order is canonical: structure first, then
# canvas/surfaces, then text.
THEME_PALETTE_KEYS = ("primary", "accent", "bg", "surface", "surface-2", "text")

# 3- or 6-digit hex colors (#abc / #a1b2c3), the only shapes a CSS custom
# property may carry here — anything else could break out of the declaration.
HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")


class Brand(models.Model):
    """Singleton: per-event branding + board visibility. Admin-configurable."""

    palette = models.JSONField(default=_default_brand_palette)
    pageant_name = models.CharField(max_length=120, default="Pageant Tabulation")
    slogan = models.CharField(max_length=200, blank=True)
    logo = models.ImageField(upload_to="brand/", blank=True, null=True)
    background = models.ImageField(
        upload_to="brand/bg/", blank=True, null=True,
        help_text="Full-bleed background image for the live board.",
    )

    board_public = models.BooleanField(
        default=False,
        help_text="If off, only staff/admin may view the live board.",
    )

    # Two-stage competition: top finalists advance from Stage 1 to Stage 2.
    # Most events run a single stage, so the mode is opt-in (off by default).
    two_stage_enabled = models.BooleanField(
        default=False,
        help_text="On: rounds split into Prelims/Finals, top N advance via "
                  "'Advance Finalists', Stage 2 scored on the cast only. "
                  "Off: one stage; every round is scorable by every candidate.",
    )
    finalist_count = models.PositiveIntegerField(
        default=3,
        help_text="How many candidates advance from Stage 1 to the finals.",
    )
    carryover_percent = models.PositiveIntegerField(
        default=0,
        help_text="Percent of each candidate's Stage 1 total that carries over into "
                  "their Stage 2 (final) ranking. 0 = finals scored from scratch.",
    )

    class Meta:
        verbose_name = "Brand settings"
        verbose_name_plural = "Brand settings"

    def __str__(self):
        return self.pageant_name or "Brand"

    def clean(self):
        """Reject non-object palettes at the source (Django admin validates forms).

        The palette feeds every render as CSS custom properties; a bare string
        or list would poison them all. An empty object is allowed — it renders
        with the stylesheet defaults. Runtime save() paths don't validate, so
        services.serialize_palette remains the last-resort read guard.
        """
        super().clean()
        if not isinstance(self.palette, dict) or not all(
            isinstance(v, str) for v in self.palette.values()
        ):
            raise ValidationError({
                "palette": (
                    "Palette must be a JSON object of string values, e.g. "
                    '{"primary": "#111827", "accent": "#f97316"}.'
                )
            })


class ColorTheme(models.Model):
    """A saved color palette the admin can apply to the event brand.

    Apply *copies* the palette onto Brand.palette — there is no foreign key,
    so deleting a theme never touches the live brand and the event palette
    stays the source of truth for anonymous big screens and default-theme
    users. Per-user personal themes (User.theme) still override it on each
    logged-in user's own screens.
    """

    name = models.CharField(max_length=60, unique=True)
    palette = models.JSONField(
        default=dict,
        help_text=(
            "JSON object with the six swatch keys: " + ", ".join(THEME_PALETTE_KEYS)
            + ". Every value must be a hex color."
        ),
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "color theme"
        verbose_name_plural = "color themes"

    def __str__(self):
        return self.name

    def palette_items(self):
        """(key, value) pairs for all six swatches, in canonical order.

        Poison-resistant: a non-dict palette (hand-edited DB row) yields empty
        values instead of crashing the settings page that renders the chips.
        """
        palette = self.palette if isinstance(self.palette, dict) else {}
        return [(key, palette.get(key, "")) for key in THEME_PALETTE_KEYS]

    def clean(self):
        """Require all six swatch keys with hex values (Django admin validates forms).

        The theme manager UI always submits the full set; this guard exists so
        a hand-pasted palette in Django's admin gets an honest error instead of
        landing half-empty on the event brand after Apply.
        """
        super().clean()
        if not isinstance(self.palette, dict):
            raise ValidationError({"palette": "Palette must be a JSON object."})
        missing = [key for key in THEME_PALETTE_KEYS if key not in self.palette]
        if missing:
            raise ValidationError({
                "palette": f"Missing swatch key(s): {', '.join(missing)}."
            })
        bad = [
            key for key, value in self.palette.items()
            if key in THEME_PALETTE_KEYS and not (
                isinstance(value, str) and HEX_COLOR_RE.match(value)
            )
        ]
        if bad:
            raise ValidationError({
                "palette": (
                    f"Swatch value(s) must be hex colors like #1f6feb: "
                    f"{', '.join(sorted(bad))}."
                )
            })


class Candidate(models.Model):
    number = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=150)
    photo = models.ImageField(
        upload_to="candidates/", blank=True, null=True,
        help_text="Optional portrait, shown on the live board and results sheet.",
    )
    active = models.BooleanField(default=True)
    is_finalist = models.BooleanField(
        default=False,
        help_text="Advanced to Stage 2 (finals); set by the admin's Advance Finalists action.",
    )

    class Meta:
        ordering = ["number"]

    def __str__(self):
        return f"{self.number}. {self.name}"


class Round(models.Model):
    STAGE_PRELIM = 1
    STAGE_FINAL = 2
    STAGE_CHOICES = [
        (STAGE_PRELIM, "Stage 1: Preliminaries"),
        (STAGE_FINAL, "Stage 2: Finals"),
    ]

    name = models.CharField(max_length=100)
    description = models.TextField(
        blank=True, default="",
        help_text="Optional guidance for judges, shown on the score-entry screens.",
    )
    max_score = models.PositiveIntegerField(default=100)
    min_score = models.PositiveIntegerField(
        default=0,
        help_text="Lowest score a judge may enter for this round (input floor; 0 = no minimum).",
    )
    order = models.PositiveIntegerField(default=0)
    stage = models.IntegerField(
        choices=STAGE_CHOICES, default=STAGE_PRELIM,
        help_text="Stage 1 rounds select the finalists; Stage 2 rounds decide the winner.",
    )
    finalized = models.BooleanField(default=False, help_text="Round locked; scores frozen.")
    judges = models.ManyToManyField(
        "Judge", blank=True,
        help_text="Judges allowed to score this round. Empty = all judges.",
    )

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


class Judge(models.Model):
    """Unique named identity so every score is attributable."""

    name = models.CharField(max_length=150)
    email = models.EmailField(unique=True, help_text="Used to identify the judge for auditing.")
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, blank=True, null=True, on_delete=models.SET_NULL,
        related_name="judge_profile",
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Score(models.Model):
    """One valid input from one judge for one candidate in one round."""

    round_field = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="scores")
    candidate = models.ForeignKey(Candidate, on_delete=models.CASCADE, related_name="scores")
    judge = models.ForeignKey(Judge, on_delete=models.CASCADE, related_name="scores")
    value = models.DecimalField(max_digits=8, decimal_places=3)

    # Audit trail: who/when last touched this exact input.
    created_at = models.DateTimeField(default=timezone.now)
    edited_at = models.DateTimeField(null=True, blank=True)
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        # Enforce one input per judge/candidate/round -> idempotent writes.
        unique_together = ("round_field", "candidate", "judge")

    def __str__(self):
        return f"{self.judge} -> {self.candidate} ({self.round_field.name})"


class GrandTotalLog(models.Model):
    """Snapshot of the leaderboard, recomputed on each score write / board refresh."""

    computed_at = models.DateTimeField(default=timezone.now, unique=True)
    data = models.JSONField()

    class Meta:
        ordering = ["-computed_at"]
