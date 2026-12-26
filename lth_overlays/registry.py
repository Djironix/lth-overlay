"""Visų valdiklių registras: vienas tiesos šaltinis.

Kiekvienas valdiklis aprašomas WidgetSpec: pavadinimas, kategorija, aprašymas,
numatyta vieta ir dydis, ir nustatymų laukai (Field). Iš to generuojami:
- numatyti nustatymai (config.DEFAULT_WIDGETS),
- Control Center nustatymų formos (be rankinio UI kodo kiekvienam valdikliui).

Naujas valdiklis = klasė widgets/ aplanke + vienas WidgetSpec čia.
"""
from __future__ import annotations

import copy
import importlib
from dataclasses import dataclass, field

# ---------------------------------------------------------------- stulpeliai
STANDINGS_COLUMNS = {
    "pos": ("Position", True),
    "change": ("Change this lap", True),
    "number": ("Car number", True),
    "flag": ("Country flag", True),
    "name": ("Name", True),
    "team": ("Team name (team events)", False),
    "brand": ("Car (manufacturer badge)", True),
    "carname": ("Car model name", False),
    "pit": ("Pit / status", True),
    "gap": ("Gap to leader", True),
    "interval": ("Interval", True),
    "last": ("Last lap", True),
    "best": ("Best lap", True),
    "start": ("Positions since start", False),
    "license": ("License (coloured)", True),
    "irating": ("iRating", True),
    "irchange": ("iRating change (projected)", False),
    "tire": ("Tyres", True),
    "pitstops": ("Pit stops", False),
    "lapsdone": ("Laps completed", False),
    "laps": ("Last laps", False),
    "delta": ("Delta per lap (cars near you)", False),
}

RELATIVE_COLUMNS = {
    "pos": ("Position", True),
    "number": ("Car number", True),
    "flag": ("Country flag", True),
    "name": ("Name", True),
    "team": ("Team name (team events)", False),
    "brand": ("Car (manufacturer badge)", True),
    "carname": ("Car model name", False),
    "status": ("Pit / status", True),
    "license": ("License (coloured)", True),
    "irating": ("iRating", True),
    "irchange": ("iRating change (projected)", False),
    "last": ("Last lap", False),
    "best": ("Best lap", False),
    "change": ("Change this lap", False),
    "start": ("Positions since start", False),
    "leadergap": ("Gap to class leader", False),
    "interval": ("Interval to car ahead in class", False),
    "tire": ("Tyres", False),
    "pitstops": ("Pit stops", False),
    "lapsdone": ("Laps completed", False),
    "laps": ("Last laps", False),
    "delta": ("Delta per lap", True),
    "catch": ("Laps to catch", False),
    "gap": ("Gap", True),
}


# Inputs valdiklio dalys (tvarka iš kairės į dešinę)
WHEEL_STYLES = {  # nupiešti (atsarginiai, kai nėra nuotraukų)
    "gt3": "Basic GT3",
    "gt3_round": "Basic GT3 round top",
    "formula": "Basic formula",
    "round": "Basic round",
}
WHEEL_AUTO = ("Fanatec CSL GT3", "Fanatec GT3 Endurance", "Simucube Savu Pro")  # "auto": pirmas rastas


def wheel_folder() -> str:
    """Vairų nuotraukos (PNG, vairas tiesiai): %APPDATA%\\LTH Overlays\\wheels."""
    import os
    import sys
    if sys.platform == "win32":  # kaip config.app_dir (config importuoja registrą, todėl ne iš jo)
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "LTH Overlays", "wheels")


def wheel_files() -> dict:
    """Vairų nuotraukos: kartu su programa (data/wheels) + žmogaus savos (%APPDATA%, turi pirmenybę)."""
    import os
    out = {}
    for d in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "wheels"), wheel_folder()):
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for f in names:
            if f.lower().endswith((".png", ".webp")):
                out[os.path.splitext(f)[0]] = os.path.join(d, f)
    return dict(sorted(out.items(), key=lambda kv: kv[0].lower()))


def _wheel_options() -> dict:
    return {"auto": "Auto", **{"file:" + n: n for n in wheel_files()}, **WHEEL_STYLES}


WHEEL_OPTIONS = _wheel_options()  # failai perskaitomi paleidžiant programą

INPUT_PARTS = {
    "graph": ("Traces", True),
    "bars": ("Pedal bars", True),
    "abs": ("ABS light", False),
    "wheel": ("Steering wheel", True),
}

# Informacija antraštėje / apatinėje juostoje (Standings, Relative)
INFO_ITEMS = {
    "session": ("Time or laps left", True),
    "position": ("My position", True),
    "sof": ("Strength of field", True),
    "lap": ("Lap", False),
    "track_temp": ("Track temperature", False),
    "air_temp": ("Air temperature", False),
    "wetness": ("Track wetness", False),
    "precip": ("Rain", False),
    "clock": ("Time of day (sim)", False),
    "local": ("PC clock", False),
    "incidents": ("My incidents", False),
    "ir_proj": ("My projected iRating change", False),
    "fuel": ("Fuel", False),
    "bias": ("Brake bias", False),
    "last": ("My last lap", False),
    "best": ("My best lap", False),
    "delta": ("Delta to best", False),
    "track": ("Track name", False),
}
FOOTER_ITEMS = {k: (v[0], False) for k, v in INFO_ITEMS.items()}

WEATHER_FIELDS = {
    "wetness": ("Track wetness", True),
    "track_temp": ("Track temperature", True),
    "air_temp": ("Air temperature", True),
    "precip": ("Rain", True),
    "skies": ("Sky", True),
    "wind": ("Wind", True),
    "humidity": ("Humidity", True),
    "track_usage": ("Track usage", True),
    "fog": ("Fog", False),
    "time": ("Time of day", True),
    "trend": ("Trend", True),
}

ENGINEER_TYPES = {
    "ahead": ("Car ahead (once per lap)", True),
    "behind": ("Car behind closing", True),
    "slow_car": ("Slow car ahead", True),
    "weather": ("Track getting wetter / drying", True),
    "best_lap": ("Personal best lap", True),
    "time": ("5 minutes / last lap", True),
    "faster_class": ("Faster class from behind", True),
}

TEAM_FUEL_ROWS = {
    "laps": ("Laps of fuel", True),
    "per_lap": ("Per lap", True),
    "finish": ("To finish", True),
    "add": ("Add at stop", True),
    "pit_menu": ("Set in pit menu", False),
    "last": ("Last lap", True),
    "stint": ("Stint", True),
    "inc": ("Incidents (driver / team)", False),
}

NAME_MODES = {"abbrev": "J. Smith", "full": "John Smith", "last": "Smith", "three": "SMI"}


# ---------------------------------------------------------------- aprašai
@dataclass
class Field:
    key: str
    label: str
    kind: str  # bool, int, float, percent, choice, columns, checks, items, text
    default: object = None
    min: float | None = None
    max: float | None = None
    step: float | None = None
    options: dict | None = None  # choice: {reikšmė: pavadinimas}
    spec: dict | None = None  # columns / checks: {raktas: (pavadinimas, numatyta)}
    group: str = "Content"
    help: str = ""
    suffix: str = ""


@dataclass
class WidgetSpec:
    name: str
    title: str
    category: str
    description: str
    module: str
    cls: str
    icon: str
    geometry: dict  # x, y, width, height (height None = pagal turinį)
    visible: bool = False
    fields: list = field(default_factory=list)
    rate: int = 2  # UI atnaujinimas kas N × 0,1 s
    needs_inputs: bool = False  # reikia 60 Hz input'ų buferio
    has_header: bool = True
    base: str = ""  # kopijai - originalaus valdiklio pavadinimas

    def load(self):
        cls = getattr(importlib.import_module(self.module), self.cls)
        if self.base:  # kopija: ta pati klasė, bet savi nustatymai (NAME)
            key = (cls, self.name)
            sub = _COPY_CLASSES.get(key)
            if sub is None:
                sub = type(f"{cls.__name__}_{self.name}", (cls,), {"NAME": self.name})
                _COPY_CLASSES[key] = sub
            return sub
        return cls


_COPY_CLASSES = {}


CATEGORIES = ("Timing", "Race", "Car", "Track", "Stream", "System")
# Main widgets (shown first in Widgets after the ones you have on): what most drivers run
MAIN_WIDGETS = ("standings", "relative", "delta_bar", "track_map", "inputs", "fuel", "session", "lap_timer",
                "weather", "flags", "radar", "pit_helper")


def _cols(spec):
    return {k: v[1] for k, v in spec.items()}


COMMON_FIELDS = [
    Field("visible", "Show this widget", "bool", False, group="Visibility"),
    Field("hide_in_garage", "Hide in garage", "bool", False, group="Visibility"),
    Field("hide_when_spectating", "Hide when spectating", "bool", False, group="Visibility"),
    Field("sessions", "Show in", "checks", None, group="Visibility",
          spec={"practice": ("Practice", True), "qualify": ("Qualifying", True), "warmup": ("Warmup", True),
                "race": ("Race", True)}),
    Field("scale", "Size", "percent", 1.0, 0.5, 3.0, 0.05, group="Look"),
    Field("minimal", "Minimal look", "bool", False, group="Look",
          help="No title or frame"),
    Field("opacity", "Background opacity", "percent", 1.0, 0.0, 1.0, 0.05, group="Look"),
    Field("outline_mode", "Outline", "choice", "global", group="Look",
          options={"global": "Global", "off": "Off", "custom": "Custom"}),
    Field("outline_width", "Outline width", "float", 1.5, 0.5, 6.0, 0.5, suffix=" px", group="Look"),
    Field("outline_color", "Outline colour", "color", "#ECBE58", group="Look"),
    Field("outline_opacity", "Outline opacity", "percent", 0.8, 0.1, 1.0, 0.05, group="Look"),
]
HEADER_FIELD = Field("show_header", "Show header", "bool", True, group="Look")


def look_fields():
    """iRating, boksų ir vėliavų išvaizda (Standings ir Relative)."""
    return [
        Field("delta_mode", "Delta", "choice", "lap", group="Columns",
              options={"lap": "Once per lap", "live": "Live"}),
        Field("pit_style", "Pit column shows", "choice", "stop", group="Columns",
              options={"stop": "Last stop (L23 34s)", "since": "Laps since the stop",
                       "both": "Last stop + laps since"}),
        Field("status_icons", "Flag icons for black / meatball / DQ / blue", "bool", True, group="Columns"),
        Field("irating_style", "iRating shows as", "choice", "badge", group="Columns",
              options={"badge": "Coloured block", "text": "Plain text"}),
        Field("flag_style", "Country flags", "choice", "3d", group="Look", options={"3d": "3D waving", "flat": "Flat"}),
        Field("flag_frame", "Flag frame", "choice", "none", group="Look",
              options={"none": "None", "dark": "Dark", "white": "White", "accent": "Theme colour"}),
    ]


def brand_field():
    return Field("brand_style", "Car (manufacturer) shows", "choice", "logo", group="Columns",
                 options={"logo": "Logo", "badge": "Coloured badge (POR, BMW...)"},
                 help="Own logos: Appearance > Car logos")


def laps_fields():
    """Last laps stulpelio nustatymai (Standings ir Relative)."""
    return [
        Field("laps_n", "Last laps: how many", "choice", "5", group="Columns", options={"5": "5 laps", "10": "10 laps"}),
        Field("laps_style", "Last laps: show as", "choice", "delta", group="Columns",
              options={"delta": "Difference (+0.4 / -0.2)", "squares": "Coloured squares", "times": "Lap times"}),
        Field("laps_ref", "Last laps: compare with", "choice", "my_pace", group="Columns",
              options={"my_pace": "My pace (last 5 clean laps)", "my_last": "My last lap",
                       "their_best": "Their own best lap", "their_avg": "Their own average"}),
    ]

W = WidgetSpec
WIDGETS: list[WidgetSpec] = [
    # ------------------------------------------------------------- Timing
    W("standings", "Standings", "Timing", "Full field with gaps, laps and pit info.",
      "lth_overlays.widgets.standings", "StandingsWidget", "list",
      {"x": 24, "y": 180, "width": 500, "height": None}, visible=True, rate=5, fields=[
          Field("class_mode", "Multiclass layout", "choice", "grouped",
                options={"grouped": "Grouped by class", "overall": "Overall", "mine": "My class only"}),
          Field("filter", "My class shows", "choice", "all",
                options={"all": "Everyone", "top_around": "Top N + around me", "around": "Around me only"}),
          Field("top_n", "Top N (my class)", "int", 3, 0, 20),
          Field("around_n", "Around me ±", "int", 5, 1, 20),
          Field("other_classes_n", "Other classes: top", "int", 3, 0, 20),
          Field("max_rows", "Max rows", "int", 26, 5, 72),
          Field("name_mode", "Names", "choice", "abbrev", options=NAME_MODES),
          Field("license_style", "License shows", "choice", "letter",
                options={"letter": "Letter (A)", "full": "Letter + SR (A 4.2)"}),
          Field("density", "Row height", "choice", "normal", group="Look",
                options={"roomy": "Roomy", "normal": "Normal", "compact": "Compact", "ultra": "Ultra"}),
          Field("row_style", "Rows", "choice", "alternate", group="Look",
                options={"alternate": "Alternating", "lines": "Lines", "class": "Class lines", "plain": "Plain"}),
          Field("flag_border", "Flag border", "int", 2, 0, 6, suffix=" px", group="Look",
                help="0 = off"),
          Field("blue_rows", "Blue rows", "bool", True, group="Look"),
          Field("columns", "Columns", "columns", None, spec=STANDINGS_COLUMNS, group="Columns"),
          Field("column_header", "Column titles", "bool", True, group="Columns"),
      ] + laps_fields() + [brand_field()] + look_fields() + [
          Field("header_items", "Header", "items", None, spec=INFO_ITEMS, group="Header & footer"),
          Field("footer_items", "Footer", "items", None, spec=FOOTER_ITEMS, group="Header & footer"),
          Field("header_align", "Header info position", "choice", "right", group="Header & footer",
                options={"left": "Left", "center": "Centre", "right": "Right"}),
          Field("footer_align", "Footer info position", "choice", "left", group="Header & footer",
                options={"left": "Left", "center": "Centre", "right": "Right"}),
      ]),
    W("relative", "Relative", "Timing", "Cars around you on track.",
      "lth_overlays.widgets.relative", "RelativeWidget", "relative",
      {"x": -480, "y": -340, "width": 420, "height": None}, visible=True, rate=1, fields=[
          Field("ahead", "Cars ahead", "int", 4, 1, 15),
          Field("behind", "Cars behind", "int", 4, 1, 15),
          Field("name_mode", "Names", "choice", "abbrev", options=NAME_MODES),
          Field("license_style", "License shows", "choice", "letter",
                options={"letter": "Letter (A)", "full": "Letter + SR (A 4.2)"}),
          Field("density", "Row height", "choice", "normal", group="Look",
                options={"roomy": "Roomy", "normal": "Normal", "compact": "Compact", "ultra": "Ultra"}),
          Field("row_style", "Rows", "choice", "alternate", group="Look",
                options={"alternate": "Alternating", "lines": "Lines", "class": "Class lines", "plain": "Plain"}),
          Field("flag_border", "Flag border", "int", 2, 0, 6, suffix=" px", group="Look",
                help="0 = off"),
          Field("blue_rows", "Blue rows", "bool", True, group="Look"),
          Field("columns", "Columns", "columns", None, spec=RELATIVE_COLUMNS, group="Columns"),
          Field("column_header", "Column titles", "bool", True, group="Columns"),
      ] + laps_fields() + [brand_field()] + look_fields() + [
          Field("header_items", "Header", "items", None, spec=INFO_ITEMS, group="Header & footer"),
          Field("footer_items", "Footer", "items", None, spec=FOOTER_ITEMS, group="Header & footer"),
          Field("header_align", "Header info position", "choice", "right", group="Header & footer",
                options={"left": "Left", "center": "Centre", "right": "Right"}),
          Field("footer_align", "Footer info position", "choice", "left", group="Header & footer",
                options={"left": "Left", "center": "Centre", "right": "Right"}),
      ]),
    W("battle", "Battle analysis", "Timing", "Where you gain or lose to the cars around you.", "lth_overlays.widgets.timing", "BattleWidget", "swords",
      {"x": -500, "y": -520, "width": 420, "height": None}, rate=5, fields=[
          Field("show_ahead", "Car ahead", "bool", True),
          Field("show_behind", "Car behind", "bool", True),
          Field("show_times", "Show sector times", "bool", False),
      ]),
    W("lap_history", "Lap history", "Timing", "Last laps, best, average.",
      "lth_overlays.widgets.timing", "LapHistoryWidget", "history",
      {"x": 24, "y": -360, "width": 300, "height": None}, rate=5, fields=[
          Field("rows", "Laps shown", "int", 8, 3, 15),
          Field("show_fuel", "Fuel per lap", "bool", True),
      ]),
    W("delta_bar", "Delta bar", "Timing", "Live delta.",
      "lth_overlays.widgets.timing", "DeltaBarWidget", "delta",
      {"x": -1, "y": 150, "width": 420, "height": 58}, rate=1, has_header=False, fields=[
          Field("reference", "Compare to", "choice", "best",
                options={"best": "My best lap", "optimal": "My optimal lap", "session_best": "Session best",
                         "session_last": "My last lap"}),
          Field("range", "Bar range", "float", 2.0, 0.5, 5.0, 0.5, suffix=" s"),
          Field("show_lap_time", "Current lap time", "bool", True),
          Field("smooth", "Smooth (up to 60 fps)", "bool", False,
                help="More CPU"),
          Field("smooth_hz", "Smooth rate", "choice", 60, options={30: "30 fps", 60: "60 fps", 120: "120 fps"}),
      ]),
    W("lap_timer", "Lap timer", "Timing", "Current lap, last, best, PB.",
      "lth_overlays.widgets.laps", "LapTimerWidget", "timer",
      {"x": -1, "y": 220, "width": 260, "height": None}, rate=2, fields=[
          Field("show_last", "Last lap", "bool", True),
          Field("show_best", "Best lap (session)", "bool", True),
          Field("show_pb", "Personal best (all time)", "bool", True),
          Field("show_pred", "Predicted lap", "bool", True),
          Field("smooth", "Smooth running time", "bool", True),
          Field("smooth_hz", "Smooth rate", "choice", 10, options={10: "10 fps", 20: "20 fps", 30: "30 fps"}),
      ]),
    W("sectors", "Sectors", "Timing", "Sector times vs your best.",
      "lth_overlays.widgets.laps", "SectorsWidget", "list",
      {"x": -1, "y": 340, "width": 360, "height": None}, rate=2, fields=[
          Field("show_optimal", "Optimal lap in the header", "bool", True),
      ]),
    W("session", "Session", "Timing", "Time / laps left, position, SOF.",
      "lth_overlays.widgets.timing", "SessionWidget", "clock",
      {"x": -300, "y": 280, "width": 270, "height": None}, rate=5, fields=[
          Field("show_track", "Track name", "bool", True),
          Field("show_position", "My position", "bool", True),
          Field("show_sof", "Strength of field", "bool", True),
          Field("show_clock", "Time of day", "bool", True),
      ]),
    # ------------------------------------------------------------- Race
    W("engineer", "Race engineer", "Race", "Short calls on the straights.", "lth_overlays.widgets.engineer", "EngineerWidget", "headset",
      {"x": -1, "y": 90, "width": 560, "height": None}, rate=2, has_header=False, fields=[
          Field("types", "Messages", "checks", None, spec=ENGINEER_TYPES),
      ]),
    W("flags", "Flags", "Race", "Flag banner.",
      "lth_overlays.widgets.race", "FlagsWidget", "flag",
      {"x": -1, "y": 230, "width": 380, "height": None}, rate=1, has_header=False, fields=[
          Field("style", "Style", "choice", "banner", group="Look",
                options={"banner": "Banner with text", "tile": "Flag tile", "wave": "Waving flag",
                         "led": "LED panel (trackside)", "light": "Marshal light", "strip": "Thin colour strip"}),
          Field("label", "Flag name", "bool", True, group="Look"),
          Field("only", "Shows these flags", "checks", None, spec={
              "yellow": ("Yellow / caution / debris", True), "blue": ("Blue", True),
              "black": ("Black / meatball / DQ", True), "red": ("Red", True), "white": ("White (last lap)", True),
              "checkered": ("Chequered", True), "start": ("Green / formation", True)}),
          Field("show_green", "Start flags", "bool", False),
          Field("hold", "Keep short flags for", "float", 4.0, 1.0, 15.0, 1.0, suffix=" s"),
          Field("blue_early", "Early blue", "bool", True),
          Field("blue_window", "Early blue within", "float", 1.5, 0.5, 4.0, 0.5, suffix=" s"),
          Field("blue_strict", "Only blue when a faster car is close", "bool", False),
          Field("blue_outside_race", "Blue in practice / qualifying", "bool", False),
      ]),
    W("radar", "Radar / Blind spot", "Race", "Cars alongside, as radar or blind spot.",
      "lth_overlays.widgets.race", "RadarWidget", "radar",
      {"x": -1, "y": -380, "width": 150, "height": 190}, rate=1, has_header=False, fields=[
          Field("style", "Style", "choice", "radar", group="Look",
                options={"radar": "Radar (top view)", "led": "Blind spot LED", "bars": "Blind spot bars",
                         "arrows": "Blind spot arrows"}),
          Field("side", "Side", "choice", "both", group="Look",
                options={"both": "Both sides", "left": "Left only", "right": "Right only"}),
          Field("range", "Range", "int", 20, 8, 50, suffix=" m"),
          Field("overlap_text", "Overlap (m)", "bool", True),
          Field("always", "Show when nobody is close", "bool", False),
      ]),
    W("overtake_alert", "Overtake alert", "Race", "Faster or slower class traffic.",
      "lth_overlays.widgets.alerts", "OvertakeAlertWidget", "alert",
      {"x": -1, "y": -470, "width": 340, "height": None}, rate=1, has_header=False, fields=[
          Field("range_behind", "Warn when behind within", "float", 3.0, 1.0, 8.0, 0.5, suffix=" s"),
          Field("slower_ahead", "Slower class ahead", "bool", True),
          Field("range_ahead", "Slower car ahead within", "float", 2.0, 0.5, 6.0, 0.5, suffix=" s"),
          Field("same_class_lapping", "Same-class leaders lapping me", "bool", False),
          Field("max_cars", "Cars shown", "int", 2, 1, 4),
      ]),
    W("rejoin", "Rejoin indicator", "Race", "Is it safe to rejoin.", "lth_overlays.widgets.alerts", "RejoinWidget", "route",
      {"x": -1, "y": -560, "width": 300, "height": None}, rate=1, has_header=False, fields=[
          Field("wait_s", "WAIT when a car is closer than", "float", 2.0, 0.5, 5.0, 0.5, suffix=" s"),
          Field("clear_s", "CLEAR when the gap is over", "float", 4.0, 1.0, 10.0, 0.5, suffix=" s"),
          Field("slow_kmh", "Also show when slower than", "int", 40, 10, 100, suffix=" km/h"),
      ]),
    W("pit_helper", "Pit helper", "Race", "Pit service and limiter.",
      "lth_overlays.widgets.race", "PitHelperWidget", "wrench",
      {"x": -1, "y": -560, "width": 300, "height": None}, rate=2, fields=[
          Field("always", "Show outside the pit lane too", "bool", False),
      ]),
    W("pit_commands", "Pit commands", "Race", "Set your stop with the mouse.", "lth_overlays.widgets.race",
      "PitCommandsWidget", "wrench", {"x": -320, "y": 560, "width": 300, "height": None}, rate=2, fields=[]),
    W("pit_strategy", "Pit window", "Race", "Pit loss and where you rejoin.", "lth_overlays.widgets.race", "PitStrategyWidget", "route",
      {"x": -300, "y": 440, "width": 270, "height": None}, rate=5, fields=[
          Field("service", "Planned service time", "float", 30.0, 0.0, 120.0, 1.0, suffix=" s",
                help="Fuel + tyres"),
      ]),
    W("incidents", "Incidents", "Race", "Incident count.",
      "lth_overlays.widgets.race", "IncidentsWidget", "alert",
      {"x": 540, "y": 24, "width": 180, "height": None}, rate=2, fields=[
          Field("limit", "Incident limit", "int", 0, 0, 200, help="0 = from session"),
          Field("display", "Show", "choice", "always",
                options={"always": "Always visible", "popup": "Only when I get an incident"}),
          Field("popup", "Popup time", "float", 5.0, 1.0, 15.0, 1.0, suffix=" s"),
      ]),
    W("stint", "Stint", "Race", "Stint time, laps, driver swaps.",
      "lth_overlays.widgets.race", "StintWidget", "timer",
      {"x": 540, "y": 120, "width": 200, "height": None}, rate=5, fields=[
          Field("show_drivers", "Driver change status", "bool", True),
      ]),
    W("team_fuel", "Team fuel", "Race", "Fuel of the teammate in the car.",
      "lth_overlays.widgets.team", "TeamFuelWidget", "fuel",
      {"x": 540, "y": 240, "width": 270, "height": None}, rate=5, fields=[
          Field("margin", "Safety margin", "float", 0.5, 0.0, 3.0, 0.1, suffix=" laps"),
          Field("unit", "Unit", "choice", "l", options={"l": "Litres", "gal": "Gallons"}),
          Field("rows", "Rows", "checks", None, spec=TEAM_FUEL_ROWS),
      ]),
    W("stint_plan", "Stint plan", "Race", "Who drives next and when.",
      "lth_overlays.widgets.team", "StintPlanWidget", "list",
      {"x": 540, "y": 500, "width": 320, "height": None}, rate=5, fields=[
          Field("after", "Stints ahead", "int", 2, 1, 10),
          Field("show_prev", "Previous stint", "bool", True),
          Field("clock", "Stint start", "choice", "local", options={"local": "PC clock", "race": "Race time"}),
          Field("show_warn", "Warnings", "bool", True),
      ]),
    W("formation", "Formation", "Race", "Grid row and line.",
      "lth_overlays.widgets.race", "FormationWidget", "grid",
      {"x": -1, "y": 300, "width": 260, "height": None}, rate=2, fields=[]),
    W("radio", "Radio", "Race", "Who is talking.", "lth_overlays.widgets.race", "RadioWidget", "mic",
      {"x": 24, "y": 120, "width": 260, "height": None}, rate=1, has_header=False, fields=[]),
    # ------------------------------------------------------------- Car
    W("fuel", "Fuel", "Car", "Fuel per lap, laps left, to add.",
      "lth_overlays.widgets.car", "FuelWidget", "fuel",
      {"x": 540, "y": -260, "width": 260, "height": None}, rate=5, fields=[
          Field("margin", "Safety margin", "float", 0.5, 0.0, 3.0, 0.1, suffix=" laps"),
          Field("unit", "Unit", "choice", "l", options={"l": "Litres", "gal": "Gallons"}),
          Field("teammate", "Teammate's fuel when I'm not driving", "bool", False),
      ]),
    W("fuel_strategy", "Fuel strategy", "Car", "When to pit and how much to save.",
      "lth_overlays.widgets.car", "FuelStrategyWidget", "fuel",
      {"x": 540, "y": -480, "width": 300, "height": None}, rate=5, fields=[
          Field("margin", "Safety margin", "float", 0.5, 0.0, 3.0, 0.25, suffix=" laps"),
          Field("max_save", "Show saving up to", "percent", 0.12, 0.03, 0.25, 0.01),
          Field("unit", "Unit", "choice", "l", options={"l": "Litres", "gal": "Gallons"}),
      ]),
    W("dash", "Dash", "Car", "Gear, speed, RPM, shift light.", "lth_overlays.widgets.car", "DashWidget",
      "gauge", {"x": -1, "y": -170, "width": 260, "height": None}, rate=1, has_header=False, fields=[
          Field("unit", "Speed unit", "choice", "kmh", options={"kmh": "km/h", "mph": "mph"}),
          Field("shift_pct", "Shift light at", "percent", 0.94, 0.7, 1.0, 0.01,
                help="94% = the car's own shift light. Lower is earlier"),
          Field("smooth", "Smooth (up to 60 fps)", "bool", True,
                help="More CPU"),
          Field("smooth_hz", "Smooth rate", "choice", 30, options={30: "30 fps", 60: "60 fps", 120: "120 fps"}),
      ]),
    W("inputs", "Inputs", "Car", "Pedals, steering, wheel.", "lth_overlays.widgets.car",
      "InputsWidget", "pedals", {"x": -760, "y": -170, "width": 420, "height": 110}, rate=1, needs_inputs=True,
      has_header=False, fields=[
          Field("seconds", "Trace length", "float", 4.0, 2.0, 6.0, 0.5, suffix=" s"),
          Field("parts", "Parts and their order", "items", None, spec=INPUT_PARTS,
                help="Drag to reorder"),
          Field("show_clutch", "Clutch", "bool", False),
          Field("show_steering", "Steering trace", "bool", True),
          Field("show_percent", "Pedal percentages", "bool", True),
          Field("show_speed", "Speed under the wheel", "bool", True),
          Field("gear_pos", "Gear", "choice", "wheel",
                options={"wheel": "On the wheel", "box": "Under ABS", "off": "Hidden"}),
          Field("wheel_style", "Wheel", "choice", "auto", options=WHEEL_OPTIONS, group="Look"),
          Field("wheel_image", "Own wheel image", "image", "", group="Look",
                help="Transparent PNG, wheel upright"),
          Field("unit", "Speed unit", "choice", "kmh", options={"kmh": "km/h", "mph": "mph"}),
          Field("smooth", "Smooth (up to 60 fps)", "bool", True,
                help="More CPU"),
          Field("smooth_hz", "Smooth rate", "choice", 60, options={30: "30 fps", 60: "60 fps", 120: "120 fps"}),
      ]),
    W("gforce", "G-force", "Car", "G meter.", "lth_overlays.widgets.car",
      "GForceWidget", "target", {"x": -900, "y": -200, "width": 140, "height": 140}, rate=1,
      has_header=False, fields=[
          Field("max_g", "Scale", "float", 3.0, 1.5, 5.0, 0.5, suffix=" g"),
          Field("trail", "Trail", "bool", True),
      ]),
    W("tyres", "Tyres", "Car", "Temps, wear, pressures.", "lth_overlays.widgets.car", "TyresWidget", "tyre",
      {"x": 540, "y": -460, "width": 240, "height": None}, rate=10, fields=[
          Field("show_wear", "Wear", "bool", True),
          Field("show_pressure", "Cold pressure", "bool", False),
      ]),
    W("car_settings", "Car setting changes", "Car", "Brake bias, TC, ABS changes.", "lth_overlays.widgets.car", "CarSettingsWidget", "sliders",
      {"x": -1, "y": 380, "width": 300, "height": None}, rate=1, has_header=False, fields=[
          Field("hold", "Popup time", "float", 3.0, 1.0, 8.0, 0.5, suffix=" s"),
      ]),
    W("engine_warn", "Engine warnings", "Car", "Water, oil, fuel pressure, stall.", "lth_overlays.widgets.car", "EngineWarningsWidget", "engine",
      {"x": -1, "y": 460, "width": 300, "height": None}, rate=5, has_header=False, fields=[
          Field("always", "Always show temperatures", "bool", False),
      ]),
    # ------------------------------------------------------------- Track
    W("track_map", "Track map", "Track", "Cars on the track outline.", "lth_overlays.widgets.track", "TrackMapWidget", "map",
      {"x": -300, "y": -640, "width": 260, "height": 260}, rate=2, fields=[
          Field("dot", "Car size", "float", 1.0, 0.5, 2.5, 0.1, suffix="×"),
          Field("numbers", "Car numbers", "bool", False),
          Field("blue_flags", "Blue ring on cars being lapped", "bool", True),
          Field("mirror", "Mirror", "bool", False),
          Field("rotate", "Rotate", "choice", "0", options={"0": "0°", "90": "90°", "180": "180°", "270": "270°"}),
          Field("smooth", "Smooth (up to 60 fps)", "bool", True),
          Field("smooth_hz", "Smooth rate", "choice", 30, options={30: "30 fps", 60: "60 fps", 120: "120 fps"}),
      ]),
    W("flat_map", "Flat track map", "Track", "Cars on a straight line.", "lth_overlays.widgets.track", "FlatMapWidget", "route",
      {"x": -1, "y": -80, "width": 520, "height": None}, rate=2, has_header=False, fields=[
          Field("center_me", "Keep me in the middle", "bool", False),
          Field("blue_flags", "Blue ring on cars being lapped", "bool", True),
          Field("dot", "Car size", "float", 1.0, 0.5, 2.5, 0.1, suffix="×"),
          Field("numbers", "Car numbers", "bool", False),
          Field("smooth", "Smooth (up to 60 fps)", "bool", True),
          Field("smooth_hz", "Smooth rate", "choice", 30, options={30: "30 fps", 60: "60 fps", 120: "120 fps"}),
      ]),
    W("weather", "Weather", "Track", "Wetness, temps, rain, wind.",
      "lth_overlays.widgets.weather", "WeatherWidget", "cloud",
      {"x": -300, "y": 24, "width": 270, "height": None}, visible=True, rate=10, fields=[
          Field("mode", "Mode", "choice", "expanded", options={"expanded": "Expanded", "compact": "Compact"}),
          Field("only_when_wet", "Only when the track is not dry", "bool", False),
          Field("rain_calls", "Rain calls above the widget", "bool", True),
          Field("fields", "Fields", "checks", None, spec=WEATHER_FIELDS),
          Field("compass", "Wind compass", "choice", "compass",
                options={"compass": "Compass (north up)", "arrow": "Small arrow"}),
      ]),
    W("rain_master", "Rain Master", "Track", "Rain calls by Regis / LTH Racing.",
      "lth_overlays.widgets.rain", "RainMasterWidget", "cloud",
      {"x": -340, "y": 300, "width": 320, "height": None}, rate=5, fields=[
          Field("mode", "Mode", "choice", "auto",
                options={"auto": "Expand when stopped", "compact": "Always compact", "expanded": "Always expanded"}),
          Field("track_tips", "Track tips", "bool", True),
          Field("max_tips", "Tips when expanded", "int", 6, 3, 14),
      ]),
    # ------------------------------------------------------------- Stream
    W("garage_cover", "Garage cover", "Stream", "Hides your setup on stream.", "lth_overlays.widgets.cover", "GarageCoverWidget", "eye_off",
      {"x": -1, "y": -1, "width": 900, "height": 520}, rate=5, has_header=False, fields=[
          Field("logo", "LTH logo", "bool", True),
          Field("text", "Text", "text", "Back on track soon"),
          Field("color", "Background", "color", "#0B0C10"),
          Field("image", "Image file (optional)", "text", "", help="PNG or JPG"),
      ]),
    W("chat", "Stream chat", "Stream", "Twitch / YouTube chat.",
      "lth_overlays.widgets.chat", "ChatWidget", "chat",
      {"x": 24, "y": -360, "width": 340, "height": 300}, rate=2, fields=[
          Field("hide_offline", "Only while the stream is live", "bool", True),
          Field("twitch", "Twitch channel", "text", "", help="Channel name or link"),
          Field("youtube", "YouTube", "text", "",
                help="Live link or @handle"),
          Field("max_messages", "Messages kept", "int", 30, 5, 100),
          Field("fade", "Hide messages after", "int", 0, 0, 300, suffix=" s", help="0 = never"),
          Field("show_platform", "Show Twitch / YouTube badge", "bool", True, group="Look"),
      ]),
    # ------------------------------------------------------------- System
    W("connection", "Connection", "System", "Connection warnings.",
      "lth_overlays.widgets.race", "ConnectionWidget", "wifi",
      {"x": 24, "y": 24, "width": 220, "height": None}, rate=5, has_header=False, fields=[
          Field("threshold", "Warn below quality", "percent", 0.9, 0.5, 1.0, 0.01),
          Field("always", "Always show", "bool", False),
      ]),
    W("perf", "Performance", "System", "CPU, GPU, RAM, FPS.",
      "lth_overlays.widgets.engineer", "PerfWidget", "cpu",
      {"x": 24, "y": 70, "width": 250, "height": None}, rate=10, has_header=False, fields=[
          Field("show_system", "PC CPU and RAM", "bool", True),
          Field("show_gpu", "GPU load and video memory", "bool", True),
          Field("show_fps", "iRacing FPS", "bool", True),
          Field("show_lth", "LTH Overlays CPU and RAM", "bool", True),
          Field("show_engine", "Timing engine cost", "bool", False),
          Field("bars", "Bars", "bool", True, group="Look"),
      ]),
]

BY_NAME = {w.name: w for w in WIDGETS}


def fields_for(spec: WidgetSpec) -> list:
    out = list(COMMON_FIELDS)
    if spec.has_header:
        out.append(HEADER_FIELD)
    return out + list(spec.fields)


def defaults_for(spec: WidgetSpec) -> dict:
    d = dict(copy.deepcopy(spec.geometry))
    for f in fields_for(spec):
        if f.kind == "columns":
            d["columns"] = _cols(f.spec)
            d["order"] = list(f.spec)
        elif f.kind == "checks":
            d[f.key] = _cols(f.spec)
        elif f.kind == "items":  # įjungti + tvarka
            d[f.key] = _cols(f.spec)
            d[f.key + "_order"] = list(f.spec)
        else:
            d[f.key] = copy.deepcopy(f.default)
    d["visible"] = spec.visible
    return d


DEFAULT_WIDGETS = {w.name: defaults_for(w) for w in WIDGETS}


# ---------------------------------------------------------------- kopijos
# Bet kurį valdiklį galima nukopijuoti (pvz. dvi Flags plytelės skirtingose ekrano vietose).
NOT_COPYABLE = {"chat", "garage_cover", "perf", "connection"}


def copy_name(base: str, n: int) -> str:
    return f"{base}__{n}"


def add_copy(base: str, name: str | None = None) -> WidgetSpec:
    """Užregistruoja kopiją (idempotentiška). Grąžina jos aprašą."""
    if name and name in BY_NAME:
        return BY_NAME[name]
    src = BY_NAME[base]
    while src.base:
        src = BY_NAME[src.base]
    if name is None:
        n = 2
        while copy_name(src.name, n) in BY_NAME:
            n += 1
        name = copy_name(src.name, n)
    n = name.rsplit("__", 1)[-1]
    geo = dict(src.geometry)
    geo["x"] = int(geo.get("x", 0)) + (40 if int(geo.get("x", 0)) >= 0 else -40)
    geo["y"] = int(geo.get("y", 0)) + (40 if int(geo.get("y", 0)) >= 0 else -40)
    spec = WidgetSpec(name, f"{src.title} {n}", src.category, src.description, src.module, src.cls, src.icon, geo,
                      visible=False, fields=src.fields, rate=src.rate, needs_inputs=src.needs_inputs,
                      has_header=src.has_header, base=src.name)
    WIDGETS.append(spec)
    BY_NAME[name] = spec
    DEFAULT_WIDGETS[name] = defaults_for(spec)
    return spec


def remove_copy(name: str):
    spec = BY_NAME.get(name)
    if spec is None or not spec.base:
        return
    WIDGETS.remove(spec)
    BY_NAME.pop(name, None)
    DEFAULT_WIDGETS.pop(name, None)


def ordered_specs() -> list:
    """Valdikliai sąrašams: kiekviena kopija iškart po savo originalo."""
    out = []
    for w in WIDGETS:
        if w.base:
            continue
        out.append(w)
        out.extend(c for c in WIDGETS if c.base == w.name)
    return out


def sort_specs(specs, mode: str, is_on) -> list:
    """Widgets page order. main: on-screen first, then MAIN_WIDGETS, then the rest (registry order inside);
    az: by title; cat: by category, then title. Copies stay right after their base widget."""
    specs = list(specs)
    idx = {sp.name: i for i, sp in enumerate(specs)}

    def base(sp):
        return getattr(sp, "base", None) or sp.name

    if mode == "az":
        return sorted(specs, key=lambda sp: (sp.title.lower(), idx[sp.name]))
    if mode == "cat":
        order = {c: i for i, c in enumerate(CATEGORIES)}
        return sorted(specs, key=lambda sp: (order.get(sp.category, 99), sp.title.lower(), idx[sp.name]))
    main = {n: i for i, n in enumerate(MAIN_WIDGETS)}
    return sorted(specs, key=lambda sp: (0 if is_on(sp.name) else 1 if base(sp) in main else 2,
                                         main.get(base(sp), 99), idx[sp.name]))
