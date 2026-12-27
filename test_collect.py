import contextlib, io, unittest, unittest.mock, urllib.error
import collect
from collect import DAY, Problem, entry, match, standing, table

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
        self.assertEqual((list(new["leagues"]), fresh, failed), (["epl"], 0, list(collect.LEAGUES)))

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
