"""Builds data/nfl.json for the StatLine page from free nflverse data.

Run: python build_data.py
Needs: pip install nflreadpy pandas pyarrow
"""
import json
import os
from datetime import date, datetime, timezone

import nflreadpy as nfl
import pandas as pd

import common

today = date.today()
SEASON = today.year if today.month >= 3 else today.year - 1
HISTORY = [SEASON - 2, SEASON - 1, SEASON]   # seasons used for matchup history
SERIES_SEASONS = [SEASON - 3, SEASON - 2, SEASON - 1, SEASON]


def pick(df, *names):
    """Return the first column name that exists (nflverse renamed some columns)."""
    for n in names:
        if n in df.columns:
            return n
    raise KeyError(f"None of {names} found in columns")


# ---------- Load data ----------
sched = nfl.load_schedules(SERIES_SEASONS).to_pandas()
weekly = nfl.load_player_stats(HISTORY).to_pandas()

TEAM = pick(weekly, "recent_team", "team")
NAME = pick(weekly, "player_display_name", "player_name")
OPP = "opponent_team"
if "season_type" in weekly.columns:
    weekly = weekly[weekly["season_type"] == "REG"]
for c in ["rushing_yards", "rushing_tds", "receiving_yards", "receiving_tds",
          "receptions", "targets", "passing_yards", "passing_tds",
          "completions", "carries", "fg_made"]:
    if c not in weekly.columns:
        weekly[c] = 0
    weekly[c] = weekly[c].fillna(0)
weekly["rb_tds"] = weekly["rushing_tds"] + weekly["receiving_tds"]

cur = weekly[weekly["season"] == SEASON]
games_played = cur.groupby(OPP)["week"].nunique()   # games each defense has faced


# ---------- Defense rankings (1 = allows the most) ----------
CATEGORIES = [
    ("pass yards", "QB", "passing_yards"),
    ("completions", "QB", "completions"),
    ("pass TDs", "QB", "passing_tds"),
    ("rush yards", "QB", "rushing_yards"),
    ("rush TDs", "QB", "rushing_tds"),
    ("rush attempts", "RB", "carries"),
    ("rush yards", "RB", "rushing_yards"),
    ("rush TDs", "RB", "rushing_tds"),
    ("receiving targets", "RB", "targets"),
    ("receptions", "RB", "receptions"),
    ("receiving yards", "RB", "receiving_yards"),
    ("receiving targets", "WR", "targets"),
    ("receptions", "WR", "receptions"),
    ("receiving yards", "WR", "receiving_yards"),
    ("receiving TDs", "WR", "receiving_tds"),
    ("receiving targets", "TE", "targets"),
    ("receptions", "TE", "receptions"),
    ("receiving yards", "TE", "receiving_yards"),
    ("receiving TDs", "TE", "receiving_tds"),
    ("field goals", "K", "fg_made"),
]

defense = {}   # team -> list of [label, "x.x/game", rank, position]
for label, pos, col in CATEGORIES:
    total = cur[cur["position"] == pos].groupby(OPP)[col].sum()
    per_game = (total / games_played).dropna()
    ranks = per_game.rank(ascending=False, method="min").astype(int)
    for team in per_game.index:
        defense.setdefault(team, []).append(
            [label, f"{per_game[team]:.1f}/game", int(ranks[team]), pos]
        )


# ---------- Upcoming games ----------
upcoming = sched[(sched["season"] == SEASON) & (sched["home_score"].isna())]
games_out = []
next_week = None
if not upcoming.empty:
    next_week = int(upcoming["week"].min())
    upcoming = upcoming[upcoming["week"] == next_week]


# ---------- Injuries ----------
try:
    INJ = nfl.load_injuries([SEASON]).to_pandas()
except Exception as e:
    print("Could not load injuries:", e)
    INJ = pd.DataFrame(columns=["team", "week", "report_status", "full_name", "position"])


def injuries_for(team):
    inj = INJ[(INJ["team"] == team) & (INJ["week"] == next_week)]
    inj = inj[inj["report_status"].isin(["Out", "Doubtful", "Questionable"])]
    rows = []
    for _, r in inj.iterrows():
        rows.append([r["full_name"], r["position"], r["report_status"],
                     str(r.get("report_primary_injury") or "undisclosed").lower()])
    return rows[:8]


# ---------- Past meetings ----------
def series(a, b):
    s = sched[((sched["home_team"] == a) & (sched["away_team"] == b)) |
              ((sched["home_team"] == b) & (sched["away_team"] == a))]
    s = s[s["home_score"].notna()].sort_values("gameday", ascending=False).head(3)
    meetings, wins_a = [], 0
    for _, g in s.iterrows():
        hs, as_ = int(g["home_score"]), int(g["away_score"])
        winner = g["home_team"] if hs > as_ else g["away_team"]
        wins_a += winner == a
        meetings.append([f"{int(g['season'])}, Week {int(g['week'])}",
                         f"{g['home_team']} {hs}, {g['away_team']} {as_}"])
    n = len(meetings)
    summary = f"{a} won {wins_a} of the last {n}" if n else "No recent meetings"
    return {"summary": summary, "meetings": meetings}


# ---------- Player history vs this opponent ----------
KEY = [("QB", "passing_yards", "pass yds"), ("RB", "rushing_yards", "rush yds"),
       ("WR", "receiving_yards", "rec yds")]


def history(team, opp):
    out = []
    mine = cur[cur[TEAM] == team]
    for pos, col, label in KEY:
        top = mine[mine["position"] == pos].groupby(NAME)[col].sum()
        if top.empty:
            continue
        name = top.idxmax()
        h = weekly[(weekly[NAME] == name) & (weekly[OPP] == opp)]
        if len(h):
            out.append([name, f"{len(h)} games", f"{h[col].mean():.0f} {label}/game"])
    return out


def team_games(team):
    """This team's 20 most recent finished games (newest first), with betting lines when nflverse has them."""
    s = sched[((sched["home_team"] == team) | (sched["away_team"] == team)) & sched["home_score"].notna()]
    out = []
    for _, g in s.sort_values("gameday", ascending=False).head(20).iterrows():
        home = g["home_team"] == team
        pf, pa = (g["home_score"], g["away_score"]) if home else (g["away_score"], g["home_score"])
        sl, tl = g.get("spread_line"), g.get("total_line")
        # nflverse: a positive spread_line means the HOME team was favored by that many points
        exp = None if sl is None or pd.isna(sl) else (float(sl) if home else -float(sl))
        out.append({"home": bool(home), "pf": float(pf), "pa": float(pa), "exp": exp,
                    "tot": None if tl is None or pd.isna(tl) else float(tl)})
    return out


for _, g in upcoming.iterrows():
    a, h = g["away_team"], g["home_team"]
    try:
        when = f"{pd.to_datetime(g['gameday']):%A} {g.get('gametime', '')}".strip()
    except Exception:
        when = ""
    sl, tl = g.get("spread_line"), g.get("total_line")
    sl = None if sl is None or pd.isna(sl) else float(sl)
    tl = None if tl is None or pd.isna(tl) else float(tl)
    line = None
    if sl is not None or tl is not None:
        line = {"spread": common.line_text(None if sl is None else -sl, h, a), "total": tl}
    games_out.append({
        "away": a, "home": h, "when": when, "line": line,
        "trends": {"away": common.trend_rows(team_games(a), False, None if not sl else sl < 0),
                   "home": common.trend_rows(team_games(h), True, None if not sl else sl > 0)},
        "defense": {"away": defense.get(a, []), "home": defense.get(h, [])},
        "injuries": {"away": injuries_for(a), "home": injuries_for(h)},
        "series": series(a, h),
        "history": {"away": history(a, h), "home": history(h, a)},
    })

# ---------- Player logs (for the Player checker) ----------
STAT_COLS = ["passing_yards", "passing_tds", "completions", "rushing_yards", "carries",
             "receptions", "receiving_yards", "targets", "tds"]
w = weekly.copy()
w["tds"] = w["rushing_tds"] + w["receiving_tds"]
w = w.sort_values(["season", "week"])
cur_w = w[w["season"] == SEASON].copy()
cur_w["usage"] = cur_w["carries"] + cur_w["targets"]
ROLES = {"QB": ("passing_yards", 1), "RB": ("usage", 3), "WR": ("targets", 4), "TE": ("targets", 2)}


def week_label(r):
    wk = int(r["week"])
    return f"W{wk}" if int(r["season"]) == SEASON else f"'{int(r['season']) % 100} W{wk}"


players_out = []
for pos, (rank_col, n_keep) in ROLES.items():
    sub = cur_w[cur_w["position"] == pos]
    if sub.empty:
        continue
    ranked = pd.DataFrame({"tot": sub.groupby(NAME)[rank_col].sum(),
                           "team": sub.groupby(NAME)[TEAM].last()}).sort_values("tot", ascending=False)
    for team, grp in ranked.groupby("team"):
        for name in grp.head(n_keep).index:
            allg = w[w[NAME] == name]
            last7 = allg.tail(7).iloc[::-1]
            this_season = cur_w[cur_w[NAME] == name]
            players_out.append({
                "n": name, "t": team, "p": pos,
                "a": [round(float(this_season[c].mean()), 1) for c in STAT_COLS],
                "g": [[week_label(r), r[OPP]] + [int(r[c]) for c in STAT_COLS] for _, r in last7.iterrows()],
            })

os.makedirs("data", exist_ok=True)
with open("data/nfl.json", "w") as f:
    json.dump({
        "updated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "season": SEASON, "week": next_week, "games": games_out, "players": players_out,
        "news": common.fetch_news("football/nfl"),
    }, f, separators=(",", ":"))
print(f"Wrote {len(games_out)} games and {len(players_out)} players for season {SEASON}, week {next_week}")
