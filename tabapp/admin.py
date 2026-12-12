"""Admin: staff-only control for roles, rounds, judges, candidates + branding."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import Group
from django.db import models
from django import forms

from tabapp.models import Brand, Candidate, ColorTheme, Judge, Round, Score, User



class UserAdmin(BaseUserAdmin):
    ordering = ["username"]
    list_display = ("username", "email", "role", "is_staff")
    list_filter = ("role", "is_staff", "is_active")
    fieldsets = (
        (None, {"fields": ("username", "email", "password1", "password2", "role")}),
        ("Permissions", {"fields": ("is_staff", "is_active", "groups", "user_permissions")}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("username", "email", "password1", "password2", "role"),
        }),
    )


admin.site.register(User, UserAdmin)
admin.site.unregister(Group)  # roles handled via the `role` field; keep it simple.


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ("pageant_name", "slogan", "board_public")


@admin.register(ColorTheme)
class ColorThemeAdmin(admin.ModelAdmin):
    list_display = ("name", "palette_summary")

    @admin.display(description="Palette")
    def palette_summary(self, obj):
        # Compact "key=value" trail of the six swatches for the list view.
        return ", ".join(f"{key}={value}" for key, value in obj.palette_items())


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ("number", "name", "active")
    list_filter = ("active",)


@admin.register(Round)
class RoundAdmin(admin.ModelAdmin):
    list_display = ("name", "max_score", "order", "finalized", "judges_display")
    list_filter = ("finalized",)
    filter_horizontal = ("judges",)

    @admin.display(description="Assigned judges")
    def judges_display(self, obj):
        return ", ".join(j.name for j in obj.judges.all()) or "All judges"


@admin.register(Judge)
class JudgeAdmin(admin.ModelAdmin):
    list_display = ("name", "email")
    search_fields = ("name", "email")


@admin.register(Score)
class ScoreAdmin(admin.ModelAdmin):
    list_display = ("judge", "candidate", "round_field", "value", "edited_at")
    search_fields = ("judge__name", "candidate__name", "round_field__name")
