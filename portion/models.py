"""Strict private interchange and HTTP input models. Nutrient values are per stated basis."""

from datetime import date
from math import isfinite
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

NAMES = ("kcal", "protein", "fat", "carbs", "sat_fat", "fiber", "sugar", "salt")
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


class Profile(Model):
    timezone: str = "UTC"
    kcal_goal: float = Field(default=2000, gt=0, le=50000)
    protein_min: Number = 0
    protein_max: Number = 0
    rules: list[Note] = Field(default_factory=list, max_length=250)

    @model_validator(mode="after")
    def valid(self):
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError) as err:
            raise ValueError("Неизвестный часовой пояс") from err
        if self.protein_min > self.protein_max:
            raise ValueError("Проверь диапазон белка")
        return self


class Summary(Model):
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
    foods: list[Food] = Field(default_factory=list, max_length=30000)
    entries: list[Entry] = Field(default_factory=list, max_length=300000)
    summaries: list[Summary] = Field(default_factory=list, max_length=36500)
    review: list[Review] = Field(default_factory=list, max_length=100000)


class Login(Model):
    password: str = Field(min_length=1, max_length=512)


class Command(Model):
    reply_to: Key | None = None
    key: str = Field(min_length=8, max_length=120, pattern=r"^[a-zA-Z0-9._:-]+$")
    text: str = Field(min_length=1, max_length=3000)
    day: date


class EntryEdit(Model):
    revision: int = Field(ge=1)
    local_time: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    quantity: Qty
    day: date
    meal: str = Field(default="Без приёма", max_length=100)
    status: State = "confirmed"
    note: Note = ""
