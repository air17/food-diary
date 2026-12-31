"""Strict private interchange and HTTP input models. Nutrient values are per stated basis."""

from datetime import date
from math import isfinite
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from .fiber import FiberSettings

# Only these six are collected by the app. Older private archives/Health clients
# still round-trip their prior sugar/salt measurements; no destructive migration.
TRACKED = ("kcal", "protein", "fat", "carbs", "sat_fat", "fiber")
ARCHIVE_ONLY = ("sugar", "salt")
NAMES = TRACKED + ARCHIVE_ONLY
CORE_NUTRIENTS = ("kcal", "protein", "fat", "carbs", "sat_fat")
NutKey = Literal["kcal", "protein", "fat", "carbs", "sat_fat", "fiber", "sugar", "salt"]
Number = Annotated[float, Field(ge=0, le=999999, allow_inf_nan=False)]
Qty = Annotated[float, Field(gt=0, le=999999, allow_inf_nan=False)]
Key = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[\w.:-]+$")]
Short = Annotated[str, Field(min_length=1, max_length=180)]
Note = Annotated[str, Field(max_length=1800)]
Unit = Literal["g", "ml", "pc"]
State = Literal["confirmed", "assumed"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def tracked_view(value):
    """Project a catalogue/day onto active metrics without modifying its persisted snapshot."""
    if isinstance(value, dict):
        return {
            k: [x for x in v if x not in ARCHIVE_ONLY]
            if k == "estimated" and isinstance(v, list)
            else tracked_view(v)
            for k, v in value.items()
            if k not in ARCHIVE_ONLY
        }
    if isinstance(value, list):
        return [tracked_view(v) for v in value]
    return value


class Nutrition(Model):
    kcal: Number | None = None
    protein: Number | None = None
    fat: Number | None = None
    carbs: Number | None = None
    sat_fat: Number | None = None
    fiber: Number | None = None
    sugar: Number | None = None
    salt: Number | None = None

    @model_validator(mode="after")
    def numbers(self):
        for v in self.model_dump().values():
            if v is not None and not isfinite(v):
                raise ValueError("Non-finite nutrient")
        return self


class Serving(Model):
    name: Short
    quantity: Qty
    learned: bool = Field(default=False, exclude_if=lambda v: not v)


class Ingredient(Model):
    food_id: Key
    quantity: Qty


class Recipe(Model):
    id: Key
    name: Short
    unit: Unit
    base_qty: Qty
    recipe: list[Ingredient] = Field(min_length=1, max_length=100)


class Food(Model):
    ingredients: str = Field(default="", max_length=1800, exclude_if=lambda s: not s)
    archived: bool = False
    recipe: list[Ingredient] = Field(default_factory=list, max_length=100)
    id: Key
    name: Short
    aliases: list[Short] = Field(default_factory=list, max_length=60)
    base_qty: Qty
    unit: Unit
    nutrients: Nutrition
    estimated: list[NutKey] = Field(default_factory=list, max_length=8)
    source: Note = ""
    servings: list[Serving] = Field(default_factory=list, max_length=30)


class Entry(Model):
    # Absent on old files/snapshots. Never infer their civil date from the clock.
    calendar_day: date | None = Field(default=None, exclude_if=lambda v: v is None)
    occurred_at: AwareDatetime | None = Field(default=None, exclude_if=lambda v: v is None)
    external_id: Key
    day: date
    food_id: Key
    local_time: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    timezone: str | None = Field(default=None, max_length=100)
    quantity: Qty
    meal: str = Field(default="Без приёма", max_length=100)
    status: State = "confirmed"
    source: Note = ""
    note: Note = ""
    nutrients: Nutrition | None = None
    estimated: list[NutKey] | None = Field(default=None, max_length=8)


class FoodEntry(Model):
    food: Food
    entry: Entry

    @model_validator(mode="after")
    def matched(self):
        if self.food.id != self.entry.food_id or self.food.archived or self.entry.nutrients is not None:
            raise ValueError("Invalid new food and entry")
        return self


class Profile(Model):
    timezone: str = "UTC"
    goal_review_time: str = Field(
        default="21:00", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$", max_length=5
    )
    kcal_goal: float | None = Field(default=2000, gt=0, le=50000, allow_inf_nan=False)
    protein_min: Qty | None = None
    protein_max: Qty | None = None
    fat_min: Qty | None = None
    fat_max: Qty | None = None
    carbs_min: Qty | None = None
    carbs_max: Qty | None = None
    sat_fat_max: Qty | None = 22
    fiber_min: Qty | None = 25
    rules: list[Note] = Field(default_factory=list, max_length=250)

    @field_validator("protein_min", "protein_max", mode="before")
    @classmethod
    def old_unset_value(cls, v):
        return None if v == 0 else v

    @model_validator(mode="after")
    def valid(self):
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError) as err:
            raise ValueError("Неизвестный часовой пояс") from err
        for key in ("protein", "fat", "carbs"):
            low, high = getattr(self, f"{key}_min"), getattr(self, f"{key}_max")
            if low is not None and high is not None and low > high:
                raise ValueError("Нижняя граница не может быть выше верхней")
        return self


class BaselineField(Model):
    estimated: bool = False
    value: float = Field(ge=0, allow_inf_nan=False)
    missing: int = Field(ge=0)
    # A changed serving with an unknown nutrient can't have a precise numeric delta.
    unknown_signature: str = Field(pattern=r"^(?:|[0-9a-f]{64})$")


class SummaryBase(Model):
    fields: dict[NutKey, BaselineField]
    ambiguous: bool = False

    @model_validator(mode="after")
    def all_nutrients(self):
        if set(self.fields) != set(NAMES):
            raise ValueError("Неполная основа архивного итога")
        return self


class Summary(Model):
    completeness: Literal["final", "partial", "unknown"] = "unknown"
    entry_baseline: SummaryBase | None = None
    day: date
    nutrients: Nutrition
    estimated: list[NutKey] = Field(default_factory=list, max_length=8)
    source: Note = ""


class Review(Model):
    source: Note = ""
    text: Note


class Transfer(Model):
    version: Literal[1]
    profile: Profile | None = None
    fiber_settings: FiberSettings | None = None
    foods: list[Food] = Field(default_factory=list, max_length=30000)
    entries: list[Entry] = Field(default_factory=list, max_length=300000)
    summaries: list[Summary] = Field(default_factory=list, max_length=36500)
    review: list[Review] = Field(default_factory=list, max_length=100000)


class Login(Model):
    password: str = Field(min_length=1, max_length=512)


class Command(Model):
    submitted_at: AwareDatetime | None = (
        None  # Device instant for meal defaults, never for audit/rate limits.
    )
    reply_to: Key | None = None
    key: str = Field(min_length=8, max_length=120, pattern=r"^[a-zA-Z0-9._:-]+$")
    text: str = Field(min_length=1, max_length=3000)
    day: date


class EntryEdit(Model):
    calendar_day: date | None = None
    occurred_at: AwareDatetime | None = None
    revision: int = Field(ge=1)
    local_time: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    quantity: Qty
    day: date
    meal: str = Field(default="Без приёма", max_length=100)
    status: State = "confirmed"
    note: Note = ""
