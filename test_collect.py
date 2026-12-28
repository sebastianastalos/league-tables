import contextlib, io, unittest, unittest.mock, urllib.error
import collect
from collect import DAY, EUROPE, PHASE, PHASE_TEAMS, Problem, entry, match, phase, standing, table, tables, with_form

NOW = 1_800_000_000
HOUR = 3600


def row(rank, team, won, drawn, lost, scored, conceded, points=None):
    return dict(intRank=str(rank), idTeam=str(team), strTeam=f"Team {team}", intWin=str(won), intDraw=str(drawn), intLoss=str(lost), intGoalsFor=str(scored),
                intGoalsAgainst=str(conceded), intPoints=str(3 * won + drawn if points is None else points), strBadge="https://example.com/a.png")


def game(number, start, home, away, score=None, status=None, round=1):
    import datetime
    when = datetime.datetime.fromtimestamp(start, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    a, b = score or (None, None)
    return dict(idEvent=str(number), strTimestamp=when, idHomeTeam=str(home), idAwayTeam=str(away), intRound=str(round), intHomeScore=a, intAwayScore=b, strStatus=status or ("FT" if score else "NS"))


# Team 1 lost three points to the league.
MORNING = [row(1, 2, 1, 1, 0, 3, 1), row(2, 1, 1, 0, 0, 2, 0, 1), row(3, 3, 0, 1, 1, 1, 3), row(4, 4, 0, 0, 1, 0, 2)]
EVENING = [row(1, 2, 1, 1, 1, 3, 4), row(2, 4, 1, 0, 1, 3, 2), row(3, 1, 1, 0, 0, 2, 0, 1), row(4, 3, 0, 1, 1, 1, 3)]
PLAYED = [game(101, NOW - 7 * DAY, 1, 4, (2, 0)), game(102, NOW - 6 * DAY, 2, 3, (2, 0)), game(103, NOW - 5 * DAY, 3, 2, (1, 1))]
KICK = NOW - 3 * HOUR


YEAR = "2026-2027"
AUTUMN = 1_789_000_000  # 10 September 2026


def european(league, days, score=lambda number, home, away: (1, 0)):
    """A whole league phase, as many matchdays of it played. Every team meets some at odd distances in a circle, so each matchday has all of them."""
    rounds, rows = PHASE[league], []
    for pair in range(rounds // 2):
        for home in range(PHASE_TEAMS):
            number, away, day = len(rows), (home + 2 * pair + 1) % PHASE_TEAMS, 2 * pair + 1 + home % 2
            rows.append(game(1000 + number, AUTUMN + day * 7 * DAY, home + 1, away + 1, score(number, home + 1, away + 1) if day <= days else None, round=day))
    return [named(row) for row in rows]


def named(row):
    return {**row, "strSeason": YEAR, "strHomeTeam": f"Team {row['idHomeTeam']}", "strAwayTeam": f"Team {row['idAwayTeam']}", "strHomeTeamBadge": "https://example.com/a.png", "strAwayTeamBadge": None}


def before(made, moment):
    """What a reader does."""
    if moment > made["until"] or any(kick < moment for kick in made["next"]):
        return None
    steps = [step for step in made["steps"] if step["after"] < moment]
    return [[made["teams"][i][0], *rest] for i, *rest in steps[-1]["rows"]] if steps else None


class Entries(unittest.TestCase):
    def test_nothing_after_a_moment_changes_the_table_before_it(self):
        cases = [(MORNING, game(104, KICK, 4, 2)), (MORNING, game(104, KICK, 4, 2, (1, 0), "2H")), (MORNING, game(104, KICK, 4, 2, (3, 0))), (EVENING, game(104, KICK, 4, 2, (3, 0)))]
        for published, today in cases:
            made = entry(published, PLAYED + [today], 4328, NOW)
            self.assertEqual(before(made, KICK), [[2, 2, 2, 4], [1, 1, 2, 1], [3, 2, -2, 1], [4, 1, -2, 0]])
        self.assertEqual(before(made, KICK + 1), [[2, 3, -1, 4], [4, 2, 1, 3], [1, 1, 2, 1], [3, 2, -2, 1]])

    def test_no_table_once_a_match_is_missing_from_it(self):
        made = entry(MORNING, PLAYED + [game(104, KICK, 4, 2), game(105, NOW + DAY, 1, 2)], 4328, NOW)
        self.assertEqual(made["next"], [KICK, NOW + DAY])
        self.assertIsNone(before(made, KICK + 1))
        self.assertIsNone(before(entry(MORNING, PLAYED, 4328, NOW), NOW + 9 * DAY))

    def test_no_table_rather_than_a_wrong_one(self):
        wrong = {
            "the results contradict the table": (MORNING, [game(101, NOW - 7 * DAY, 1, 4, (5, 0))] + PLAYED[1:]),
            "a team nobody knows": (MORNING, PLAYED + [game(105, NOW - 4 * DAY, 1, 99, (1, 0))]),
            "a result is missing": (MORNING, PLAYED[1:]),
            "a result never arrived": (MORNING, PLAYED + [game(100, NOW - 9 * DAY, 1, 3)]),
            "the same match twice": (MORNING, PLAYED + PLAYED[:1]),
            "days old and still not in the table": (MORNING, PLAYED + [game(105, NOW - 4 * DAY, 1, 4, (1, 0))]),
            "a row is missing": (MORNING[:3] + [row(5, 5, 0, 0, 0, 0, 0)], PLAYED),
        }
        for name, (published, matches) in wrong.items():
            with self.subTest(name), self.assertRaises(Problem):
                entry(published, matches, 4328, NOW)

    def test_what_does_not_count(self):
        for extra in [game(100, NOW - 9 * DAY, 1, 3, status="PST"), game(100, NOW - 9 * DAY, 1, 3, (9, 0), round=200), game(100, NOW - DAY, 1, 3, (9, 0), round=0)]:
            self.assertEqual([r[0] for r in before(entry(MORNING, PLAYED + [extra], 4328, NOW), NOW)], [2, 1, 3, 4])

    def test_the_published_table_may_be_a_day_behind(self):
        made = entry(MORNING, PLAYED + [game(105, NOW - DAY, 4, 1, (2, 0))], 4328, NOW)
        self.assertEqual([r[0] for r in before(made, NOW)], [2, 4, 1, 3])

    def test_a_season_that_has_not_begun(self):
        self.assertIsNone(entry([row(i, i, 0, 0, 0, 0, 0) for i in range(1, 5)], [game(1, NOW + 40 * DAY, 1, 2)], 4328, NOW))
        self.assertIsNone(entry([], [], 4328, NOW))


class Forms(unittest.TestCase):
    def test_the_last_five_stop_where_the_table_does(self):
        made = with_form(entry(EVENING, PLAYED + [game(104, KICK, 4, 2, (3, 0))], 4328, NOW), PLAYED + [game(104, KICK, 4, 2, (3, 0))])
        self.assertEqual({row[0]: row[4] for row in before(made, KICK)}, {1: "W", 2: "WD", 3: "LD", 4: "L"})
        self.assertEqual({row[0]: row[4] for row in before(made, KICK + 1)}, {1: "W", 2: "WDL", 3: "LD", 4: "LW"})

    def test_only_five_and_the_newest_last(self):
        results = [(3, 0), (0, 1), (2, 2), (1, 0), (1, 0), (0, 3)]
        schedule = [game(i, NOW - (30 - i) * DAY, 1, 2, score) for i, score in enumerate(results, 1)] + [game(9, NOW - 20 * DAY, 1, 2, status="PST"), game(10, NOW - 19 * DAY, 1, 2, (5, 0), round=200)]
        made = with_form({"teams": [[1, "a", None], [2, "b", None]], "steps": [{"after": NOW, "rows": [[1, 6, 0, 0], [0, 6, 0, 0]]}]}, schedule)
        self.assertEqual([row[4] for row in made["steps"][0]["rows"]], ["WDLLW", "LDWWL"])

    def test_the_older_file_has_none_of_it(self):
        made = entry(MORNING, PLAYED, 4328, NOW)
        self.assertEqual(tables({"made": NOW, "leagues": {"epl": with_form(made, PLAYED), "ucl": with_form(made, PLAYED)}}), {"made": NOW, "leagues": {"epl": made}})


class Europe(unittest.TestCase):
    def made(self, league, schedule, now):
        rows, matches = phase(schedule, league)
        return entry(rows, matches, league, now)

    def test_only_the_league_phase_counts(self):
        for league, rounds in PHASE.items():
            schedule = european(league, 3)
            now = AUTUMN + 25 * DAY
            made = self.made(league, schedule, now)
            others = [game(1, AUTUMN - 60 * DAY, 1, 2, (9, 0), round=1), game(2, AUTUMN - 15 * DAY, 99, 1, (9, 0), "AET", round=0), game(3, AUTUMN + 24 * DAY, 1, 2, (9, 0), round=32),
                      game(4, AUTUMN + 24 * DAY, 1, 2, (9, 0), "AET", round=16), game(5, AUTUMN + 24 * DAY, 1, 2, (9, 0), round=125)]
            self.assertEqual(self.made(league, schedule + [named(row) for row in others], now), made)
            self.assertEqual((len(made["teams"]), {row[1] for row in before(made, now)}), (36, {3}))

    def test_no_table_from_fixtures_that_are_not_whole(self):
        schedule = european(4480, 3)
        moved = [{**schedule[0], "strStatus": "PST", "intHomeScore": None, "intAwayScore": None}] + schedule[1:]
        self.assertEqual((phase([], 4480), phase([named(game(1, AUTUMN - 60 * DAY, 1, 2, (1, 0)))], 4480)), (([], []), ([], [])))
        self.assertEqual(len(phase(moved, 4480)[1]), 144)
        self.assertEqual(len(phase(moved + [{**schedule[0], "idEvent": "9"}], 4480)[1]), 144)
        for wrong in [schedule[1:], schedule + [{**schedule[0], "idEvent": "9"}], schedule[1:] + [{**schedule[0], "idAwayTeam": "99"}], schedule[1:] + [{**schedule[0], "strTimestamp": "2026-09-10T"}]]:
            with self.assertRaises(Problem):
                phase(wrong, 4480)

    def test_no_table_while_a_result_is_missing(self):
        schedule, now = european(4480, 3), AUTUMN + 21 * DAY + 5 * HOUR
        schedule = [{**row, "strStatus": "2H"} if row is next(r for r in schedule if r["intRound"] == "3") else row for row in schedule]
        made = self.made(4480, schedule, now)
        self.assertIsNone(before(made, now))
        self.assertEqual({row[1] for row in before(made, AUTUMN + 21 * DAY)}, {2})

    def test_what_splits_teams_level_on_goals(self):
        def order(results, teams):
            records = {team: [0] * 5 for team in teams}
            games = [dict(home=h, away=a, goals=(x, y)) for h, a, x, y in results]
            for one in games:
                collect.count(records, one)
            rest = collect.further(records, games, 8)
            return sorted(teams, key=lambda team: rest[team])
        self.assertEqual(order([(1, 3, 2, 2), (4, 2, 2, 2)], [1, 2, 4, 3])[0], 2, "Away goals")
        self.assertEqual(order([(1, 3, 1, 0), (2, 4, 0, 0)], [2, 1, 3, 4])[0], 1, "Wins")
        self.assertEqual(order([(1, 3, 1, 0), (4, 1, 2, 1), (2, 3, 0, 1), (4, 2, 0, 1)], [1, 2, 3, 4])[0], 2, "Away wins")
        # Both won 1-0 at home. Team 4 has a win of its own and team 3 has not, which counts only once everything is played.
        records = {1: [1, 0, 0, 1, 0], 2: [1, 0, 0, 1, 0], 3: [0, 1, 1, 0, 1], 4: [1, 0, 1, 1, 1]}
        games = [dict(home=1, away=3, goals=(1, 0)), dict(home=2, away=4, goals=(1, 0))]
        self.assertEqual(collect.further(records, games, 8)[1], collect.further(records, games, 8)[2])
        records = {team: [won, drawn, 2 - won - drawn, a, b] for team, (won, drawn, _, a, b) in records.items()}
        ended = collect.further(records, games, 2)
        self.assertLess(ended[2], ended[1], "Opponents")


class Orders(unittest.TestCase):
    def names(self, results, league, ranks=None, teams=4):
        records = {i: [0] * 5 for i in range(1, teams + 1)}
        for home, away, a, b in results:
            collect.add(records[home], a, b)
            collect.add(records[away], b, a)
        order = ranks or sorted(records)
        published = [standing(row(i + 1, team, *records[team])) for i, team in enumerate(order)]
        matches = [match(game(i + 1, NOW - 90 * DAY + i * HOUR, home, away, (a, b))) for i, (home, away, a, b) in enumerate(results)]
        return [r[0] for r in table(published, matches, league, NOW, NOW)]

    def test_teams_level_in_spain_are_split_by_their_meetings_once_all_are_played(self):
        results = [(1, 2, 1, 0), (2, 1, 0, 1), (2, 3, 5, 0), (3, 2, 0, 5)]
        self.assertEqual(self.names(results, 4335)[:2], [1, 2])
        self.assertEqual(self.names(results, 4328)[:2], [2, 1])
        self.assertEqual(self.names([(1, 2, 1, 0), (2, 3, 5, 0)], 4335)[:2], [2, 1])

    def test_wins_come_first_in_brazil(self):
        # Team 1 won once and lost twice. Team 2 drew three times.
        results = [(1, 3, 1, 0), (1, 3, 0, 1), (1, 3, 0, 1), (2, 4, 0, 0), (2, 4, 0, 0), (2, 4, 0, 0)]
        self.assertLess(self.names(results, 4351).index(1), self.names(results, 4351).index(2))
        self.assertLess(self.names(results, 4328).index(2), self.names(results, 4328).index(1))

    def test_a_sixth_can_have_fewer_points_than_a_seventh_in_scotland(self):
        results = [(a, b, 1, 0) for a, b in [(1, 2), (3, 4), (5, 6), (7, 8)] for _ in range(34)]
        order = [1, 3, 5, 2, 4, 6, 7, 8]
        self.assertEqual(self.names(results, 4330, order, 8), order)
        self.assertEqual(self.names(results, 4328, order, 8).index(7), 3)


class Collecting(unittest.TestCase):
    def test_a_league_that_fails_keeps_what_it_had_until_that_is_too_old(self):
        class Down:
            def league(self, number):
                raise Problem("down")
        old = {"epl": {"until": NOW + 1}, "wsl": {"until": NOW - 1}, "gone": {"until": NOW + 1}}
        with contextlib.redirect_stdout(io.StringIO()):
            new, fresh, failed = collect.collect(Down(), old, lambda: NOW)
        self.assertEqual((list(new["leagues"]), fresh, failed), (["epl"], 0, [*collect.LEAGUES, *EUROPE]))

    def test_when_a_run_fails(self):
        def wrong(days, fresh=17, failed=("epl",)):
            return collect.is_wrong({"made": NOW, "leagues": {"epl": {"made": NOW - int(days * DAY)}}}, fresh, list(failed))
        self.assertEqual([wrong(days) for days in (0.3, 1.9, 2.1, 2.9, 3.1)], [False, False, True, True, False])
        self.assertFalse(wrong(2.5, failed=()), "Between seasons")
        self.assertFalse(wrong(0, failed=("wsl",)), "Never had one")
        self.assertTrue(wrong(0, fresh=0, failed=()))
        self.assertTrue(wrong(0, failed=list(collect.LEAGUES)[:5]))

    def test_the_key_is_never_printed(self):
        def fail(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 500, f"at {request.full_url}", {}, None)
        out = io.StringIO()
        with unittest.mock.patch("urllib.request.urlopen", fail), unittest.mock.patch("time.sleep"), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            collect.collect(collect.Service("ownerkey"), {})
            with self.assertRaises(Problem) as caught:
                collect.Service("ownerkey").ask("/ownerkey/x", "table")
        self.assertIn("HTTPError 500", out.getvalue())
        self.assertNotIn("ownerkey", out.getvalue() + str(caught.exception) + repr(caught.exception.__cause__))
        for bad in ["", "a b", "../x", "a\nb"]:
            with self.assertRaises(Problem):
                collect.Service(bad)


if __name__ == "__main__":
    unittest.main()
