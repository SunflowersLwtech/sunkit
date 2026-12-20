# Tests for seat-offclaude with a stand-in magpie (plugin options + usage CSV from files): python3 seat-offclaude.test.py
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HEAD = ("time,agent,requested_model,provider,model,served_model,status,session,error_message")
S1, S2, S3 = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"
NOW = 1794794700000  # 2026-11-16T10:05:00+08:00: the rows below are read against this, not the clock


class SeatOffClaude(unittest.TestCase):
    def setUp(self):
        self.var = os.path.join(tempfile.mkdtemp(), "var")  # the asked-<name> stamps, never the host's /var/lib/seat-offclaude

    def run_it(self, csv_text, opts=None, args=()):
        d = self.d = tempfile.mkdtemp()
        with open(os.path.join(d, "usage.csv"), "w") as f:
            f.write(csv_text)
        with open(os.path.join(d, "opts.json"), "w") as f:
            json.dump(opts or {"sessions": [S1], "seatUntil": 0}, f)
        fake = os.path.join(d, "magpie")
        with open(fake, "w") as f:  # answers every usage read with the whole file, as magpie would for a window that holds it all
            f.write("#!%s\nimport sys\na=sys.argv[1:]\nd=%r\nopen(d+'/calls','a').write(' '.join(a)+'\\n')\n"
                    "print(open(d+('/opts.json' if a[0]=='plugin' else '/usage.csv')).read(), end='')\n" % (sys.executable, d))
        os.chmod(fake, 0o755)
        return subprocess.run([sys.executable, "-I", os.path.join(HERE, "seat-offclaude"), *args],
                              env=dict(os.environ, SO_MAGPIE=fake, SO_VAR=self.var, SO_NOW=str(NOW)),
                              capture_output=True, text=True, timeout=60)

    def usage_reads(self):
        with open(os.path.join(self.d, "calls")) as f:
            return [l.split() for l in f if l.startswith("usage")]

    def test_off_claude_turns_of_watched_sessions_are_listed(self):
        rows = [HEAD,
                "2026-11-16T10:00:00+08:00,claude,group/flash-ds,devin,swe-2,swe-2,200,%s," % S1,
                "2026-11-16T10:00:05+08:00,claude,claude/claude-opus-5-5,claude,claude-opus-5-5,claude-opus-5-5,200,%s," % S1,
                "2026-11-16T10:00:09+08:00,claude,group/flash-ds,devin,swe-2,swe-2,200,%s," % S2,          # not watched
                "2026-11-16T10:00:10+08:00,claude,group/secretary-seat,devin,swe-2,swe-2,200,%s," % S3,     # the secretary's
                "2026-11-16T10:00:11+08:00,claude,group/flash-ds,devin,swe-2,,429,%s,limit" % S1]           # not answered
        r = self.run_it("\n".join(rows) + "\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(d["rows"], 5)
        self.assertEqual(d["rows_wide"], 5)
        got = {e["session"]: (e["turns"], e["secretary"]) for e in d["sessions"]}
        self.assertEqual(got, {S1: (1, False), S3: (1, True)})

    def test_one_read_of_two_hours_gives_rows_and_rows_wide(self):
        # 2026-12-17: an hour with no one at work held nothing from :22 to :58, the sweep read 0 rows three rounds
        # running and called it blind; the two hours around held fleet-watch's probes. rows is the last 15 minutes
        # of the one read, rows_wide all of it, and only the 15 minutes are searched for turns off Claude.
        rows = [HEAD,
                "2026-11-16T10:00:00+08:00,claude,group/flash-ds,devin,swe-2,swe-2,200,%s," % S1,
                "2026-11-16T01:55:00Z,claude,claude/claude-opus-5-5,claude,claude-opus-5-5,claude-opus-5-5,200,%s," % S2,  # 09:55 +08, magpie writes some times in Z
                "2026-11-16T09:49:00+08:00,claude,group/flash-ds,devin,swe-2,swe-2,200,%s," % S1,   # 16 minutes before: wide only
                "2026-11-16T00:20:00Z,claude,claude/claude-opus-5-5,claude,claude-opus-5-5,claude-opus-5-5,200,%s," % S2]  # 08:20 +08
        r = self.run_it("\n".join(rows) + "\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(self.usage_reads(), [["usage", "--csv", "--last", "120m"]], "one read of two hours, not one per window")
        self.assertEqual((d["minutes"], d["rows"], d["minutes_wide"], d["rows_wide"]), (15, 2, 120, 4))
        self.assertEqual([(e["session"], e["turns"]) for e in d["sessions"]], [(S1, 1)],
                         "a turn off Claude 16 minutes ago is not news of the last 15")

    def test_a_quiet_quarter_in_two_busy_hours(self):
        rows = [HEAD, "2026-11-16T08:17:32+08:00,claude,group/flash-ds,devin,swe-2,swe-2,200,%s," % S2,
                "2026-11-16T01:21:00Z,claude,claude/claude-opus-5-5,claude,claude-opus-5-5,claude-opus-5-5,200,%s," % S1]
        r = self.run_it("\n".join(rows) + "\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["rows"], d["rows_wide"]), (0, 2))

    def test_a_longer_window_is_its_own_wide_one(self):
        r = self.run_it(HEAD + "\n2026-11-16T07:30:00+08:00,claude,group/flash-ds,devin,swe-2,swe-2,200,%s,\n" % S1, args=("--minutes", "180"))
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual(self.usage_reads(), [["usage", "--csv", "--last", "180m"]])
        self.assertEqual((d["minutes"], d["rows"], d["minutes_wide"], d["rows_wide"]), (180, 1, 180, 1))
        self.assertEqual(len(d["sessions"]), 1)

    def test_the_secretary_is_found_in_the_last_minutes_only(self):
        # S3 asked as the secretary 40 minutes ago (wide only) and got a turn off Claude 5 minutes ago: not watched
        rows = [HEAD,
                "2026-11-16T09:25:00+08:00,claude,group/secretary-seat,claude,claude-opus-5-5,claude-opus-5-5,200,%s," % S3,
                "2026-11-16T10:00:00+08:00,claude,group/flash-ds,devin,swe-2,swe-2,200,%s," % S3]
        r = self.run_it("\n".join(rows) + "\n", opts={"sessions": [], "seatUntil": 0})
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["rows"], d["rows_wide"], d["watched"], d["sessions"]), (1, 2, 0, []))

    def test_a_time_it_cannot_read_exits_non_zero_not_quiet(self):
        # read as old, a time magpie started writing another way would turn every window quiet and nothing would say so
        for t in ("16/11/2026 10:00:00", "2026-11-16T10:00:00", ""):
            r = self.run_it(HEAD + "\n%s,claude,group/flash-ds,devin,swe-2,swe-2,200,%s,\n" % (t, S1))
            self.assertEqual(r.returncode, 2, "time %r read as: %s" % (t, r.stdout))
            self.assertIn("not understood", r.stderr)
            self.assertEqual(r.stdout, "")
            self.assertIsNone(self.stamp("sweep"), "a run that answered nothing must not read as the sweep still coming")

    def test_a_missing_column_exits_non_zero_not_all_clear(self):
        for drop in ("served_model", "session", "status"):
            cols = [c for c in HEAD.split(",") if c != drop]
            r = self.run_it(",".join(cols) + "\n" + ",".join("x" for _ in cols) + "\n")
            self.assertEqual(r.returncode, 2, "%s missing read as all clear: %s" % (drop, r.stdout))
            self.assertIn("lacks %s" % drop, r.stderr)
            self.assertEqual(r.stdout, "")

    def test_no_csv_at_all_exits_non_zero(self):
        r = self.run_it("")
        self.assertEqual(r.returncode, 2, r.stdout)

    def stamp(self, name):
        try:
            with open(os.path.join(self.var, "asked-" + name)) as f:
                return int(f.read())
        except OSError:
            return None

    def test_a_run_notes_who_asked(self):
        # seat-guard tells when the stuck-sweep stops coming; the sweep passes no --by, so its runs are "sweep"
        r = self.run_it(HEAD + "\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(self.stamp("sweep"), "the stuck-sweep's run left no asked-sweep stamp")
        with open(os.path.join(self.var, "asked-sweep"), "w") as f:
            f.write("1")  # an old visit
        r = self.run_it(HEAD + "\n", args=("--by", "seat-guard"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNotNone(self.stamp("seat-guard"))
        self.assertEqual(self.stamp("sweep"), 1, "seat-guard's own run must not count as the stuck-sweep coming")

    def test_a_failed_run_notes_nothing(self):
        r = self.run_it("time,session\nx,y\n")
        self.assertEqual(r.returncode, 2)
        self.assertIsNone(self.stamp("sweep"), "a run that answered nothing must not read as the sweep still coming")

    def test_a_bad_name_is_refused(self):
        r = self.run_it(HEAD + "\n", args=("--by", "../etc/x"))
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.var) and os.listdir(self.var), "no stamp for a refused name")

    def test_a_quiet_window_says_zero_rows(self):
        r = self.run_it(HEAD + "\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["rows"], d["rows_wide"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
