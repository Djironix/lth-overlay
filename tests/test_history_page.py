"""History puslapis: grynos funkcijos (laikotarpiai, sumos, iRating pokyčiai, stulpeliai, top sąrašai)
ir Control Center puslapio „dūmų“ testas offscreen."""
import datetime as dt
import json
import os
import random

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from lth_overlays.control import history_page as H  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 21, 30)  # trečiadienis


def S(started, laps=3, lap_s=100.0, driven=None, car="BMW M4 GT3", track="Spa", **kw):
    """Sintetinė session.json santrauka. Be kw - senas formatas (be irating / track_m)."""
    m = {"track": track, "track_key": track.lower(), "car": car.lower(), "car_name": car, "type": "race",
         "started": started, "updated": started,
         "laps": {str(i + 1): [lap_s, True, False] for i in range(laps)}}
    if driven is not None:
        m["driven_s"] = driven
    m.update(kw)
    return m


def items_of(*ms):
    return [(f"/s/{i:03d}", m) for i, m in enumerate(ms)]


# ---------------------------------------------------------------- pagalbinės
def test_session_helpers_and_old_format():
    m = S("2026-12-01 20:00", laps=4, lap_s=90.0)
    assert H.session_start(m) == dt.datetime(2026, 12, 1, 20, 0)
    assert H.session_laps(m) == 4
    assert H.session_seconds(m) == pytest.approx(360.0)  # be driven_s - ratų suma
    assert H.session_seconds(dict(m, driven_s=500)) == 500
    assert H.session_irating(m) == 0 and H.session_distance_m(m) is None
    assert H.session_distance_m(dict(m, track_m=7004)) == pytest.approx(4 * 7004)
    # atsarginis "updated", tik data, sugadinti duomenys
    assert H.session_start({"started": None, "updated": "2026-11-02 10:15"}) == dt.datetime(2026, 11, 2, 10, 15)
    assert H.session_start({"started": "2026-11-03"}) == dt.datetime(2026, 11, 3)
    assert H.session_start({"started": "garbage"}) is None
    assert H.session_laps({"laps": {"1": "bad", "2": [], "3": [80, True, False]}}) == 1
    assert H.session_irating({"irating": "abc"}) == 0 and H.session_irating({"irating": -5}) == 0


def test_period_start_edges():
    assert H.period_start("week", NOW) == dt.datetime(2026, 12, 10)
    assert H.period_start("month", NOW) == dt.datetime(2026, 11, 17)
    assert H.period_start("year", NOW) == dt.datetime(2026, 1, 1)
    assert H.period_start("year", dt.datetime(2026, 1, 15)) == dt.datetime(2025, 2, 1)
    assert H.period_start("all", NOW) is None
    inside = S("2026-12-10 00:00", laps=1)
    outside = S("2026-12-09 23:59", laps=2)
    s = H.history_stats(items_of(inside, outside), "week", NOW)
    assert s["laps"] == 1 and s["sessions"] == 1
    assert H.history_stats(items_of(inside, outside), "month", NOW)["laps"] == 3


def test_empty_list_every_period():
    for period, n in (("week", 7), ("month", 30), ("year", 12), ("all", 0)):
        s = H.history_stats([], period, NOW)
        assert s["has_any"] is False and s["sessions"] == 0
        assert s["time_s"] == 0 and s["laps"] == 0 and s["distance_m"] is None
        assert s["irating"] is None and s["irating_delta"] is None and s["irating_series"] == []
        assert s["top_cars"] == [] and s["top_tracks"] == [] and s["license"] == ""
        assert len(s["buckets"]) == n and all(b["seconds"] == 0 for b in s["buckets"])
    assert H.history_stats([], "bogus", NOW)["period"] == "month"


def test_old_sessions_without_new_keys():
    its = items_of(S("2026-12-15 20:00", laps=5, driven=600), S("2026-12-14 20:00", laps=2, lap_s=120))
    s = H.history_stats(its, "week", NOW)
    assert s["laps"] == 7 and s["time_s"] == pytest.approx(840)
    assert s["distance_m"] is None  # track_m nežinomas - plytelė slepiama
    assert s["irating"] is None and s["irating_delta"] is None
    assert s["has_any"] is True


def test_sessions_without_telemetry_files_count():
    """traces=False (be .lthlap failų) - vis tiek laikas, ratai ir iRating."""
    its = items_of(S("2026-12-15 20:00", laps=3, driven=300, traces=False, irating=2100),
                   S("2026-12-16 20:00", laps=2, driven=200, traces=True, irating=2120))
    s = H.history_stats(its, "week", NOW)
    assert s["laps"] == 5 and s["time_s"] == 500 and s["irating_delta"] == 20


def test_distance_partial_known():
    its = items_of(S("2026-12-15 20:00", laps=10, track_m=5000), S("2026-12-14 20:00", laps=4))
    assert H.history_stats(its, "week", NOW)["distance_m"] == pytest.approx(50000)


def test_irating_changes_skip_gaps():
    its = items_of(S("2026-12-01 20:00", irating=2000), S("2026-12-02 20:00", irating=0),
                   S("2026-12-03 20:00"), S("2026-12-04 20:00", irating=2045),
                   S("2026-12-05 20:00", irating=2010))
    ch = H.irating_changes(list(reversed(its)))  # tvarka nesvarbi
    assert [(c[1], c[2]) for c in ch] == [(2000, 45), (2045, -35), (2010, None)]
    s = H.history_stats(its, "all", NOW)
    assert s["irating"] == 2010
    assert s["irating_delta"] == 10  # 45 - 35
    assert [v for _, v in s["irating_series"]] == [2000, 2045, 2010]


def test_irating_delta_only_counts_sessions_in_period():
    its = items_of(S("2026-11-01 20:00", irating=1800), S("2026-12-01 20:00", irating=1900),
                   S("2026-12-12 20:00", irating=1950), S("2026-12-15 20:00", irating=1930),
                   S("2026-12-16 20:00", irating=1990, license="A 3.41"))
    week = H.history_stats(its, "week", NOW)
    # savaitė: 12-12 (+(-20)), 12-15 (+60), 12-16 (nežinoma) => +40; lapkričio / gruodžio 1 d. pokyčiai nepriskiriami
    assert week["irating_delta"] == 40 and week["irating"] == 1990
    assert len(week["irating_series"]) == 3 and week["license"] == "A 3.41"
    assert H.history_stats(its, "month", NOW)["irating_delta"] == 90  # nuo 12-01: 1900 -> 1990
    assert H.history_stats(its, "all", NOW)["irating_delta"] == 190
    single = H.history_stats(items_of(S("2026-12-16 20:00", irating=1990)), "week", NOW)
    assert single["irating"] == 1990 and single["irating_delta"] is None


def test_week_and_month_buckets():
    its = items_of(S("2026-12-16 08:00", driven=600), S("2026-12-16 20:00", driven=300),
                   S("2026-12-10 00:00", driven=120), S("2026-11-17 12:00", driven=60))
    w = H.history_stats(its, "week", NOW)["buckets"]
    assert [b["label"] for b in w] == ["Thu", "Fri", "Sat", "Sun", "Mon", "Tue", "Wed"]
    assert w[-1]["current"] and not any(b["current"] for b in w[:-1])
    assert w[-1]["seconds"] == 900 and w[0]["seconds"] == 120 and sum(b["seconds"] for b in w) == 1020
    m = H.history_stats(its, "month", NOW)["buckets"]
    assert len(m) == 30 and m[0]["label"] == "17" and m[0]["seconds"] == 60 and m[-1]["label"] == "16"


def test_year_buckets_cross_new_year():
    now = dt.datetime(2026, 2, 10, 12, 0)
    its = items_of(S("2025-03-05 10:00", driven=100), S("2026-02-01 10:00", driven=50),
                   S("2025-02-28 10:00", driven=999))  # už laikotarpio
    s = H.history_stats(its, "year", now)
    b = s["buckets"]
    assert [x["label"] for x in b][:2] == ["Mar", "Apr"] and b[-1]["label"] == "Feb" and b[-1]["current"]
    assert b[0]["seconds"] == 100 and b[-1]["seconds"] == 50 and s["time_s"] == 150


def test_all_buckets_scale_with_span():
    def labels(first):
        return H.history_stats(items_of(S(first, driven=60), S("2026-12-16 10:00", driven=60)), "all", NOW)["buckets"]
    daily = labels("2026-12-12 10:00")
    assert len(daily) == 7 and daily[-1]["current"]
    weekly = labels("2026-09-01 10:00")
    assert weekly[0]["tip"].startswith("Week of") and weekly[-1]["start"] == dt.datetime(2026, 12, 14)
    assert sum(b["seconds"] for b in weekly) == 120
    monthly = labels("2025-03-01 10:00")
    assert monthly[0]["label"] == "Mar" and monthly[-1]["label"] == "Dec" and len(monthly) == 22
    yearly = labels("2020-05-01 10:00")
    assert [b["label"] for b in yearly] == [str(y) for y in range(2020, 2027)]
    assert sum(b["seconds"] for b in yearly) == 120


def test_undated_sessions_only_in_all():
    bad = S("x", driven=500)
    bad["updated"] = ""
    its = items_of(bad, S("2026-12-15 10:00", driven=100))
    assert H.history_stats(its, "week", NOW)["time_s"] == 100
    assert H.history_stats(its, "all", NOW)["time_s"] == 600


def test_top_cars_and_tracks():
    its = items_of(S("2026-12-15 10:00", driven=600, car="BMW M4 GT3", track="Spa"),
                   S("2026-12-14 10:00", driven=300, car="Porsche 911", track="Monza"),
                   S("2026-12-13 10:00", driven=200, car="BMW M4 GT3", track="Monza"),
                   S("2026-12-12 10:00", driven=50, car="Ferrari 296", track="Suzuka"),
                   S("2026-12-11 10:00", driven=40, car="Audi R8", track="Imola"),
                   {"started": "2026-12-11 11:00", "laps": {}, "car": "", "track": ""})
    s = H.history_stats(its, "week", NOW)
    cars = s["top_cars"]
    assert [c[0] for c in cars] == ["BMW M4 GT3", "Porsche 911", "Ferrari 296"]
    assert cars[0][2] == pytest.approx(800 / 1190)
    assert [t[0] for t in s["top_tracks"]] == ["Spa", "Monza", "Suzuka"]  # 600 > 500 > 50
    assert H.top_shares([("a", 0)]) == []


def test_monotone_tangents_no_overshoot():
    xs = [0, 1, 2, 3, 4, 5]
    ys = [10, 20, 20, 5, 6, 30]
    m = H.monotone_tangents(xs, ys)
    assert m[1] == 0 and m[2] == 0 and m[3] == 0  # ekstremumai / plokščia - horizontali liestinė
    for i in range(len(xs) - 1):  # Bezier valdymo taškai lieka tarp kaimyninių reikšmių
        h = xs[i + 1] - xs[i]
        lo, hi = min(ys[i], ys[i + 1]), max(ys[i], ys[i + 1])
        assert lo - 1e-9 <= ys[i] + m[i] * h / 3 <= hi + 1e-9
        assert lo - 1e-9 <= ys[i + 1] - m[i + 1] * h / 3 <= hi + 1e-9
    assert H.monotone_tangents([0], [1]) == [0.0]


def test_formatters_and_key():
    assert H.fmt_duration(3 * 3600 + 5 * 60) == "3h 05m" and H.fmt_duration(0) == "0h 00m"
    assert H.fmt_short_duration(45 * 60) == "45m" and H.fmt_short_duration(7200) == "2h"
    assert H.fmt_km(None) == "–" and H.fmt_km(54321) == "54.3 km" and H.fmt_km(1234567) == "1,235 km"
    assert H.fmt_delta(12) == "+12" and H.fmt_delta(-7) == "−7" and H.fmt_delta(0) == "±0"
    assert H.fmt_delta(None) == ""
    assert H.fmt_date("2026-12-14", dt.date(2026, 12, 16)) == "14 Dec"
    assert H.fmt_date("2025-01-02", dt.date(2026, 12, 16)) == "2 Jan 2025"
    assert H.license_color("A 3.41") == "info" and H.license_color("") == "muted"
    a = items_of(S("2026-12-15 10:00"))
    b = items_of(dict(S("2026-12-15 10:00"), updated="2026-12-15 10:30"))
    assert H.items_key(a) == H.items_key(items_of(S("2026-12-15 10:00"))) and H.items_key(a) != H.items_key(b)


# ---------------------------------------------------------------- Qt
@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def oapp(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from PySide6.QtCore import QRect
    from lth_overlays.app import OverlayApp
    from lth_overlays.config import Config
    from lth_overlays.sources import DemoSource
    cfg = Config(str(tmp_path / "config.json"))
    app = OverlayApp(qapp, DemoSource, cfg, virtual_screen=QRect(0, 0, 1920, 1080))
    yield app
    for w in app.widgets.values():
        w.close()
    if app.control is not None:
        app.control.deleteLater()


def synthetic(n=60, now=None, seed=3):
    """~4 mėnesiai sesijų, iRating 1800 -> ~2350 su kilimais ir kritimais; pirmos 6 - senu formatu."""
    rnd = random.Random(seed)
    now = now or dt.datetime.now()
    t0 = now - dt.timedelta(days=120)
    times = sorted(t0 + dt.timedelta(seconds=rnd.uniform(0, 119 * 86400)) for _ in range(n - 1))
    times.append(now - dt.timedelta(hours=2))
    tracks = [("Circuit de Spa-Francorchamps", 7004), ("Autodromo Nazionale Monza", 5793),
              ("Watkins Glen International", 5430)]
    out, ir = [], 1800.0
    for i, t in enumerate(times):
        tr = tracks[i % 3]
        kw = {} if i < 6 else {"irating": int(ir), "license": "A 3.41", "track_m": tr[1], "series_id": 1,
                               "traces": False}
        out.append(S(t.strftime("%Y-%m-%d %H:%M"), laps=rnd.randint(5, 20), lap_s=125.0,
                     car=("BMW M4 GT3", "Porsche 911 GT3 R (992)")[i % 2], track=tr[0], best=120 + i % 7, **kw))
        ir += (1800 + 550 * i / (n - 1) - ir) * 0.5 + rnd.gauss(0, 35)
    return out


def write_sessions(root, summaries):
    os.makedirs(root, exist_ok=True)
    for i, m in enumerate(summaries):
        d = os.path.join(root, f"s{i:03d}")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "session.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(m, fh)
        ts = dt.datetime.strptime(m["started"], "%Y-%m-%d %H:%M").timestamp()
        os.utime(p, (ts, ts))


def _grab(cc, qapp, w, h):
    cc.resize(w, h)
    for _ in range(3):
        qapp.processEvents()
    img = cc.grab()
    assert not img.isNull() and img.width() >= 1000


def test_history_page_smoke(oapp, qapp, monkeypatch):
    from lth_overlays.control.history_page import HistoryPage
    oapp.config.data["onboarding_done"] = True
    oapp.open_control_center()
    cc = oapp.control
    page = HistoryPage(cc)
    cc._pages["history"] = page
    cc.stack.addWidget(page)
    cc._show(page, "records")
    # tuščia - švari instaliacija
    page.on_show()
    assert page.t_time.value.text() == "0h 00m" and page.t_laps.value.text() == "0"
    assert page.t_ir.value.text() == "–" and page.t_ir.delta.isHidden()
    assert page.tiles.shown[id(page.t_dist)] is False
    assert page.ir_chart.msg == H.NO_SESSIONS and page.bars.msg == H.NO_SESSIONS and page.shares.msg == H.NO_SESSIONS
    assert page.pb.rows == []
    for w, h in ((1280, 800), (1920, 1080)):
        _grab(cc, qapp, w, h)
    # su duomenimis
    data = synthetic()
    write_sessions(oapp.sessions.root, data)
    oapp.pbs.data = {"spa": {"bmw": {"lap": 137.123, "track": "Circuit de Spa-Francorchamps", "date": "2026-12-01",
                                     "car": "BMW M4 GT3"}},
                     "monza": {"p911": {"lap": 106.5, "track": "Monza", "date": "2026-11-20", "car": "Porsche"},
                               "bad": {"lap": None}}}
    calls = []
    real = H.history_stats
    monkeypatch.setattr(H, "history_stats", lambda *a, **k: calls.append(a[1]) or real(*a, **k))
    page.on_show()
    last_ir = max((m for m in data if m.get("irating")), key=lambda m: m["started"])["irating"]
    assert page.t_ir.value.text() == str(last_ir)
    assert page.t_laps.value.text() != "0" and page.ir_chart.msg == ""
    assert len(page.pb.rows) == 2 and page.pb.rows[0]["lap"] == "2:17.123"
    for period in ("week", "month", "year", "all"):
        page.seg.set_value(period)
        page._set_period(period)
        assert page.period == period and oapp.config.data["history_period"] == period
        for w, h in ((1280, 800), (1920, 1080)):
            _grab(cc, qapp, w, h)
    s_all = page.stats("all")
    assert s_all["irating_series"] and page.tiles.shown[id(page.t_dist)] is True
    assert sorted(calls) == sorted(set(calls))  # kiekvienas laikotarpis skaičiuotas tik kartą
    n = len(calls)
    page.on_show()  # duomenys nepasikeitė - jokio perskaičiavimo
    page._set_period("week")
    page._set_period("all")
    assert len(calls) == n
    # pasikeitus sesijoms - perskaičiuojama
    write_sessions(oapp.sessions.root, data + [S(dt.datetime.now().strftime("%Y-%m-%d %H:%M"), irating=2500)])
    page.on_show()
    assert len(calls) == n + 1 and page.t_ir.value.text() == "2500"
    cc.hide()


def test_history_page_irating_empty_state(qapp, tmp_path):
    """Be pilno OverlayApp: ctx tik su sessions / pbs (seni įrašai be irating)."""
    from types import SimpleNamespace
    from lth_overlays.pb import PersonalBests
    from lth_overlays.sessions import SessionStore
    from lth_overlays.control.history_page import HistoryPage
    from lth_overlays.control.style import qss
    root = str(tmp_path / "sessions")
    now = dt.datetime.now()
    write_sessions(root, [S((now - dt.timedelta(hours=k)).strftime("%Y-%m-%d %H:%M"), laps=4) for k in (1, 3)])
    ctx = SimpleNamespace(sessions=SessionStore(root), pbs=PersonalBests(str(tmp_path / "pb.json")),
                          config=SimpleNamespace(data={}))
    page = HistoryPage(SimpleNamespace(ctx=ctx))
    page.setStyleSheet(qss())
    page.resize(1280, 800)
    page.on_show()
    assert page.ir_chart.msg == H.NO_IRATING and page.t_laps.value.text() == "8"
    assert page.shares.msg == "" and page.bars.msg == ""
    assert not page.grab().isNull()
