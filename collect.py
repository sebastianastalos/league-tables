"""Collects football league tables into one file, v1/tables.json.

A table is given for every kick-off of the last few days, so that a reader can take the one from before a moment of its own, such as last midnight where
it is. The service has only the newest table, so the results are added up here and have to agree with it.

Everything printed is public. The key is in one of the addresses, so no address and no error text is ever printed.
"""
import datetime, json, os, sys, time, urllib.error, urllib.request

HOST = "https://www.thesportsdb.com"
FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "v1", "tables.json")
# The American league is left out: its table is two conferences.
LEAGUES = {
    "epl": 4328, "championship": 4329, "league1": 4396, "league2": 4397, "spfl": 4330, "wsl": 4849, "laliga": 4335, "laliga2": 4400, "seriea": 4332,
    "bundesliga": 4331, "bundesliga2": 4399, "ligue1": 4334, "ligue2": 4401, "eredivisie": 4337, "primeira": 4344, "superlig": 4339, "brasileirao": 4351, "saudi": 4668, "aleague": 4356,
}
# Teams level on points are split by the matches between them, once all of those are played. Everywhere else by goal difference.
BY_MEETINGS = {4335, 4400, 4332, 4344, 4339, 4668}
# These count wins before goal difference.
BY_WINS = {4351}
# The Scottish Premiership parts in two after this many matches, and then sixth can have fewer points than seventh.
SPLIT = {4330: (33, 6)}
OFF = {"PST", "POST", "POSTPONED", "CANC", "CANCELLED", "ABD", "ABANDONED", "SUSP"}
OVER = {"FT", "MATCH FINISHED", "AWD"}
DAY = 86400
# How far back the tables go, how far ahead the kick-offs go, and how far the published table may be behind.
BACK, AHEAD, DELAY = 3 * DAY, 8 * DAY, 3 * DAY


class Problem(Exception):
    """Its text is printed, so it never holds anything from a request."""


def whole(value, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def standing(row):
    """The published row as (team, name, badge, rank, record, deducted), or None."""
    values = [whole(row.get(k), 0, 999) for k in ("intRank", "intWin", "intDraw", "intLoss", "intGoalsFor", "intGoalsAgainst")]
    team, points, name = whole(row.get("idTeam"), 1, 999_999_999), whole(row.get("intPoints"), -99, 999), (row.get("strTeam") or "").strip()
    if None in values or team is None or points is None or not name:
        return None
    rank, *record = values
    badge = row.get("strBadge") or ""
    return dict(team=team, name=name, badge=badge if badge.startswith("https://") else None, rank=rank, record=record, deducted=3 * record[0] + record[1] - points)


def match(row):
    """A match that counts, or None. Play-offs and finals are numbered from 125, or not at all."""
    ids = [whole(row.get(k), 1, 999_999_999) for k in ("idEvent", "idHomeTeam", "idAwayTeam")]
    if None in ids or whole(row.get("intRound"), 1, 99) is None:
        return None
    try:
        start = datetime.datetime.fromisoformat((row.get("strTimestamp") or "").replace(" ", "T"))
    except ValueError:
        return None
    start = int((start if start.tzinfo else start.replace(tzinfo=datetime.timezone.utc)).timestamp())
    status, a, b = (row.get("strStatus") or "").strip().upper(), whole(row.get("intHomeScore"), 0, 99), whole(row.get("intAwayScore"), 0, 99)
    return dict(id=ids[0], home=ids[1], away=ids[2], start=start, off=status in OFF, goals=(a, b) if status in OVER and a is not None and b is not None else None)


def add(record, scored, conceded):
    """A record is [won, drawn, lost, scored, conceded]."""
    record[0 if scored > conceded else 1 if scored == conceded else 2] += 1
    record[3] += scored
    record[4] += conceded


def count(records, game):
    a, b = game["goals"]
    if game["home"] in records:
        add(records[game["home"]], a, b)
    if game["away"] in records:
        add(records[game["away"]], b, a)


def played(record):
    return sum(record[:3])


def meetings(points, games):
    """What teams level on points did against each other, where they have all met twice."""
    level, out = {}, {}
    for team, total in points.items():
        level.setdefault(total, set()).add(team)
    for teams in level.values():
        among = [g for g in games if g["home"] in teams and g["away"] in teams]
        if len(teams) > 1 and len(among) == len(teams) * (len(teams) - 1):
            records = {team: [0] * 5 for team in teams}
            for game in among:
                count(records, game)
            out.update(records)
    return out


def table(published, matches, league, before, now):
    """Rows of (team, played, difference, points) in order, from the matches that started before a moment. None if they and the published table disagree.

    Nothing that happens after that moment may change the answer.
    """
    records, since, games = {row["team"]: [0] * 5 for row in published}, {}, []
    for game in matches:
        if game["start"] >= before:
            if game["start"] <= now:
                for team in (game["home"], game["away"]):
                    since[team] = since.get(team, 0) + 1
        elif game["goals"]:
            count(records, game)
            games.append(game)
        elif not game["off"]:
            return None
    if not games:
        return None
    for row in published:
        own = records[row["team"]]
        extra = played(own) - played(row["record"])
        if -extra > since.get(row["team"], 0):
            return None
        if extra < 0:
            continue
        # The published table may be older than the results. Then it has to be theirs without the newest of them, or something else was counted.
        mine = sorted((g for g in games if row["team"] in (g["home"], g["away"])), key=lambda g: g["start"])
        older, newest = mine[:len(mine) - extra], mine[len(mine) - extra:]
        if any(now - g["start"] >= DELAY for g in newest):
            return None
        was = {row["team"]: [0] * 5}
        for game in older:
            count(was, game)
        if was[row["team"]] != row["record"]:
            return None

    points = {row["team"]: 3 * records[row["team"]][0] + records[row["team"]][1] - row["deducted"] for row in published}
    after, places = SPLIT.get(league, (999, 0))
    halved = any(played(record) > after for record in records.values())
    met = meetings(points, games) if league in BY_MEETINGS else {}

    def order(row):
        own, other = records[row["team"]], met.get(row["team"], [0] * 5)
        return (halved and row["rank"] > places, -points[row["team"]], -(3 * other[0] + other[1]), other[4] - other[3], -own[0] if league in BY_WINS else 0, own[4] - own[3], -own[3], row["name"])

    return [(row["team"], played(records[row["team"]]), records[row["team"]][3] - records[row["team"]][4], points[row["team"]]) for row in sorted(published, key=order)]


def entry(standings, schedule, league, now):
    """What the file has for a league. None before its first match.

    `steps` are tables with the kick-off each one comes after, oldest first. `next` are the kick-offs that no step has yet, up to `until`. So the table before
    a moment is the last step from before it, unless a kick-off in `next` is from before it too, or it is past `until`.
    """
    if not standings:
        return None
    published, matches = [standing(row) for row in standings], [m for m in map(match, schedule) if m]
    teams = {row["team"] for row in published if row}
    # A table with a hole in it is worse than none.
    if len(published) < 4 or None in published or len(teams) != len(published) or sorted(row["rank"] for row in published) != list(range(1, len(published) + 1)):
        raise Problem("the published table is not whole")
    if len({m["id"] for m in matches}) != len(matches) or any(m[side] not in teams for m in matches for side in ("home", "away")):
        raise Problem("the results are not of these teams")
    begun = any(played(row["record"]) for row in published)
    kicks = sorted({m["start"] for m in matches if not m["off"]})
    waiting = min((m["start"] for m in matches if not m["off"] and not m["goals"]), default=now + AHEAD)
    first = now - BACK
    known, coming = [k for k in kicks if first < k < waiting], [k for k in kicks if waiting <= k < now + AHEAD]
    published.sort(key=lambda row: row["rank"])
    index, steps = {row["team"]: i for i, row in enumerate(published)}, []
    # From the newest back. A step that cannot be made ends it, because a reader would take the one before it instead.
    for start in reversed([first] + known) if waiting > first else []:
        rows = table(published, matches, league, start + 1, now)
        if not rows:
            break
        steps.insert(0, {"after": start, "rows": [[index[team], *rest] for team, *rest in rows]})
    if not steps:
        if not begun:
            return None
        raise Problem("the results and the published table disagree")
    return {"made": now, "until": now + AHEAD, "teams": [[row["team"], row["name"], row["badge"]] for row in published], "steps": steps, "next": coming}


class Service:
    def __init__(self, key):
        if not key.isalnum() or not key.isascii():
            raise Problem("no usable key")
        self.key = key

    def ask(self, path, name, headers=None):
        for attempt in range(3):
            time.sleep(1.2 if attempt == 0 else 20)
            try:
                request = urllib.request.Request(HOST + path, headers={"User-Agent": "league-tables", **(headers or {})})
                with urllib.request.urlopen(request, timeout=30) as answer:
                    rows = json.loads(answer.read(8_000_000)).get(name)
                if isinstance(rows, list):
                    return [row for row in rows if isinstance(row, dict)]
                reason = "an empty answer"
            except Exception as error:
                # Its text has the address in it, and that has the key.
                reason = f"{type(error).__name__} {getattr(error, 'code', '')}".strip()
                if isinstance(error, urllib.error.HTTPError):
                    # Left open, Python warns about it with that text.
                    error.close()
        raise Problem(f"{name}: {reason}") from None

    def league(self, number):
        header = {"X-API-KEY": self.key}
        season = str((self.ask(f"/api/v2/json/lookup/league/{number}", "lookup", header) or [{}])[0].get("strCurrentSeason") or "")
        if not (4 <= len(season) <= 9 and season.isascii() and season.replace("-", "").isdigit()):
            raise Problem("no season")
        schedule = self.ask(f"/api/v2/json/schedule/league/{number}/{season}", "schedule", header)
        return self.ask(f"/api/v1/json/{self.key}/lookuptable.php?l={number}&s={season}", "table"), schedule


def collect(service, old, clock=time.time):
    """The new file, how many leagues are fresh in it, and the ones that failed. A league that fails keeps what it had: `next` and `until` say when that is too old."""
    leagues, fresh, failed = {}, 0, []
    for key, number in LEAGUES.items():
        try:
            answer = service.league(number)
            made = entry(*answer, number, int(clock()))
            fresh += made is not None
            print(f"{key}: {len(made['teams'])} teams, {len(made['steps'])} steps" if made else f"{key}: not begun")
        except Problem as problem:
            made = None
            failed.append(key)
            print(f"{key}: {problem}")
        except Exception as error:
            made = None
            failed.append(key)
            print(f"{key}: {type(error).__name__}")
        made = made or old.get(key)
        if made and made["until"] > clock():
            leagues[key] = made
    return {"made": int(clock()), "leagues": leagues}, fresh, failed


def is_wrong(new, fresh, failed):
    """Whether to fail the run, which sends a mail. One league can disagree with itself for a day. Several at once means the key or the service."""
    # For one day only, so that a league nobody can mend does not send three mails a day for good.
    stuck = [key for key in failed if 2 * DAY <= new["made"] - new["leagues"].get(key, new)["made"] < 3 * DAY]
    return len(failed) >= 5 or not fresh or bool(stuck)


def main():
    try:
        with open(FILE, encoding="utf-8") as file:
            old = json.load(file)["leagues"]
    except (OSError, ValueError, KeyError):
        old = {}
    try:
        service = Service(os.environ.get("TABLES_KEY", "").strip())
    except Problem as problem:
        sys.exit(str(problem))
    new, fresh, failed = collect(service, old)
    os.makedirs(os.path.dirname(FILE), exist_ok=True)
    with open(FILE, "w", encoding="utf-8") as file:
        json.dump(new, file, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(new['leagues'])} leagues in the file, {len(failed)} failed")
    sys.exit(1 if is_wrong(new, fresh, failed) else 0)


if __name__ == "__main__":
    main()
