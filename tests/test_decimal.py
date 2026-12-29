"""std.decimal: exact money arithmetic, rounding, conversion and storage (SQLite always, PostgreSQL for real)."""
from contextlib import closing
import decimal
from fractions import Fraction
import json
import os
from pathlib import Path
import random
import sqlite3
import subprocess
import tempfile
import unittest

from yumiscript_core import db as D
from yumiscript_core import stdlib_decimal as M
from yumiscript_core.stdlib_data import json_encode
from pg_server import TempPostgres, available
from test_workflow import CLI

PG_SKIP = available()
P = M.parse
ORACLE = {"half_up": decimal.ROUND_HALF_UP, "half_even": decimal.ROUND_HALF_EVEN, "half_down": decimal.ROUND_HALF_DOWN,
          "up": decimal.ROUND_UP, "down": decimal.ROUND_DOWN, "ceiling": decimal.ROUND_CEILING, "floor": decimal.ROUND_FLOOR}


def exact(dec):
    return Fraction(str(dec))


class ParseTests(unittest.TestCase):
    def test_accepts_only_plain_decimal_text(self):
        for text, shown in (("12.50", "12.50"), ("-3", "-3"), ("0", "0"), ("007", "7"), ("0.000", "0.000"), ("-0.5", "-0.5"),
                            ("123456789012345678901234567890.123456789", "123456789012345678901234567890.123456789")):
            self.assertEqual(str(P(text)), shown)
        for bad in ("", " 1", "1 ", "+1", "1e3", "1E3", "1_000", ".5", "5.", "nan", "NaN", "inf", "-inf", "1,5", "--1", "-", "0x10",
                    "١٢٣", "1\n", "1.2.3", "1 000", "１２", None, [], {}, "9" * 1001):
            with self.assertRaises(ValueError, msg=repr(bad)[:30]):
                P(bad)
        self.assertEqual(str(P("9" * 1000))[:3], "999")

    def test_floats_are_refused_with_advice_not_converted(self):
        for value in (0.1, 1.0, float("nan"), float("inf")):
            with self.assertRaises(ValueError) as caught:
                P(value)
            self.assertIn("parse", str(caught.exception))

    def test_whole_numbers_and_existing_decimals_pass_through(self):
        self.assertEqual(str(P(5)), "5")
        self.assertEqual(str(P(-12)), "-12")
        d = P("1.5")
        self.assertIs(P(d), d)
        with self.assertRaises(ValueError):
            P(True)

    def test_there_is_no_negative_zero(self):
        self.assertEqual(str(P("-0.00")), "0.00")
        self.assertEqual(str(-P("0.00")), "0.00")
        self.assertEqual(str(P("-1") * 0), "0")
        self.assertEqual(str(P("-0.001") + P("0.001")), "0.000")
        self.assertEqual(str(M.round_to(P("-0.004"), 2)), "0.00")

    def test_values_are_immutable_and_hashable_by_value(self):
        d = P("1.50")
        with self.assertRaises(AttributeError):
            d._d = 0
        with self.assertRaises(AttributeError):
            d.other = 1
        self.assertEqual({P("1.5"): "a"}[P("1.50")], "a")
        self.assertEqual(len({P("2"), P("2.0"), P("2.00")}), 1)


class ArithmeticTests(unittest.TestCase):
    def test_add_sub_mul_are_exact_against_a_fraction_oracle(self):
        rng = random.Random(7)
        for _ in range(400):
            a = f"{rng.choice('-')[:rng.randint(0, 1)]}{rng.randint(0, 10**rng.randint(1, 25))}.{rng.randint(0, 10**rng.randint(1, 12)):0{rng.randint(1, 12)}d}"
            b = f"{rng.choice('-')[:rng.randint(0, 1)]}{rng.randint(0, 10**rng.randint(1, 25))}.{rng.randint(0, 10**rng.randint(1, 12)):0{rng.randint(1, 12)}d}"
            x, y = P(a), P(b)
            self.assertEqual(exact(x + y), Fraction(a) + Fraction(b), (a, b))
            self.assertEqual(exact(x - y), Fraction(a) - Fraction(b), (a, b))
            self.assertEqual(exact(x * y), Fraction(a) * Fraction(b), (a, b))
            self.assertEqual(exact(-x), -Fraction(a))

    def test_the_classic_float_problems_do_not_exist(self):
        self.assertEqual(str(P("0.1") + P("0.2")), "0.3")
        self.assertEqual(str(P("0.1") * 3), "0.3")
        self.assertEqual(M.compare(P("0.1") + P("0.2"), P("0.3")), 0)
        self.assertEqual(str(M.total([P("0.10")] * 10)), "1.00")
        self.assertEqual(str(P("1000000.01") * P("3")), "3000000.03")
        self.assertEqual(str(P("19.99") * 100), "1999.00")

    def test_scale_follows_the_digits_written(self):
        self.assertEqual(str(P("1.5") + P("2.25")), "3.75")
        self.assertEqual(str(P("1.50") + P("2.5")), "4.00")
        self.assertEqual(str(P("2.50") * P("2.0")), "5.000")
        self.assertEqual(M.scale(P("12.500")), 3)
        self.assertEqual(M.scale(P("12")), 0)
        self.assertEqual(str(M.strip(P("12.500"))), "12.5")
        self.assertEqual(str(M.strip(P("100"))), "100")
        self.assertEqual(str(M.strip(P("0.00"))), "0")

    def test_mixing_with_whole_numbers_is_allowed_but_never_with_floats_or_text(self):
        self.assertEqual(str(P("1.5") + 2), "3.5")
        self.assertEqual(str(2 + P("1.5")), "3.5")
        self.assertEqual(str(10 - P("1.5")), "8.5")
        self.assertEqual(str(3 * P("1.5")), "4.5")
        self.assertTrue(P("1.5") > 1 and P("2") == 2 and 3 > P("2.5"))
        for op in (lambda a: a + 1.5, lambda a: 1.5 + a, lambda a: a - 0.5, lambda a: a * 2.0, lambda a: a < 1.5, lambda a: a == 1.5,
                   lambda a: a != 1.5, lambda a: 1.5 >= a):
            with self.assertRaises(TypeError):
                op(P("1.5"))
        for op in (lambda a: a + "1", lambda a: a * None, lambda a: a < "2", lambda a: a + True):
            with self.assertRaises(TypeError):
                op(P("1.5"))
        self.assertFalse(P("1") == "1")

    def test_operators_that_would_round_silently_do_not_exist(self):
        a = P("10")
        for op in (lambda: a / 3, lambda: 3 / a, lambda: a // 3, lambda: a % 3, lambda: a ** 2, lambda: 2 ** a, lambda: divmod(a, 3)):
            with self.assertRaises(TypeError):
                op()

    def test_conversions_to_float_or_int_are_refused(self):
        a = P("1.5")
        for op in (float, int, round, __import__("math").floor, __import__("math").ceil, __import__("math").trunc, lambda x: range(x),
                   lambda x: [0, 1, 2][x]):
            with self.assertRaises(TypeError):
                op(a)
        with self.assertRaises(TypeError):
            round(a, 1)

    def test_huge_numbers_work_until_the_size_limit_and_then_fail_cleanly(self):
        big = P("9" * 900)
        self.assertEqual(exact(big * big), Fraction(int("9" * 900)) ** 2)
        with self.assertRaises(ValueError):
            P("9" * 1000) * P("9" * 1000) * P("9" * 1000)
        self.assertEqual(exact(P("1" + "0" * 999) + 1), Fraction(10 ** 999 + 1))
        with self.assertRaises(ValueError):
            M.from_minor(10 ** 3000, 0)

    def test_comparison_and_ordering_across_scales(self):
        self.assertEqual(M.compare(P("1.0"), P("1.00")), 0)
        self.assertEqual(M.compare(P("-2"), P("1")), -1)
        self.assertEqual(M.compare(P("1.001"), P("1")), 1)
        self.assertEqual(sorted([P("2"), P("-1.5"), P("0.0"), P("10")], key=lambda x: x), [P("-1.5"), P("0.0"), P("2"), P("10")])
        self.assertEqual((M.BINDINGS["min"](P("2"), P("3")), M.BINDINGS["max"](P("2"), P("3"))), (P("2"), P("3")))
        self.assertEqual(M.BINDINGS["sign"](P("-0.0001")), -1)
        self.assertTrue(M.BINDINGS["is_zero"](P("0.000")) and not M.BINDINGS["is_zero"](P("0.001")))
        self.assertTrue(not P("0.0") and bool(P("0.1")))

    def test_sum_of_a_list_and_type_errors(self):
        self.assertEqual(str(M.total([])), "0")
        self.assertEqual(str(M.total([P("1.10"), P("2.205"), P("-0.3")])), "3.005")
        with self.assertRaises(ValueError):
            M.total([P("1"), 2])
        with self.assertRaises(ValueError):
            M.total("12")
        with self.assertRaises(ValueError):
            M.BINDINGS["add"](P("1"), 2)  # the function form wants decimals on both sides: be explicit


class RoundingTests(unittest.TestCase):
    TIES = {  # value at 0 places -> expected for each mode
        "2.5": {"half_up": 3, "half_even": 2, "half_down": 2, "up": 3, "down": 2, "ceiling": 3, "floor": 2},
        "3.5": {"half_up": 4, "half_even": 4, "half_down": 3, "up": 4, "down": 3, "ceiling": 4, "floor": 3},
        "-2.5": {"half_up": -3, "half_even": -2, "half_down": -2, "up": -3, "down": -2, "ceiling": -2, "floor": -3},
        "-3.5": {"half_up": -4, "half_even": -4, "half_down": -3, "up": -4, "down": -3, "ceiling": -3, "floor": -4},
        "0.5": {"half_up": 1, "half_even": 0, "half_down": 0, "up": 1, "down": 0, "ceiling": 1, "floor": 0},
        "-0.5": {"half_up": -1, "half_even": 0, "half_down": 0, "up": -1, "down": 0, "ceiling": 0, "floor": -1},
        "2.4": {"half_up": 2, "half_even": 2, "half_down": 2, "up": 3, "down": 2, "ceiling": 3, "floor": 2},
        "2.6": {"half_up": 3, "half_even": 3, "half_down": 3, "up": 3, "down": 2, "ceiling": 3, "floor": 2},
        "-2.4": {"half_up": -2, "half_even": -2, "half_down": -2, "up": -3, "down": -2, "ceiling": -2, "floor": -3},
        "-2.6": {"half_up": -3, "half_even": -3, "half_down": -3, "up": -3, "down": -2, "ceiling": -2, "floor": -3},
        "2": {m: 2 for m in M.MODES},
        "-2": {m: -2 for m in M.MODES},
        "0": {m: 0 for m in M.MODES},
    }

    def test_every_mode_on_ties_and_neighbours_for_both_signs(self):
        for text, expected in self.TIES.items():
            for mode, want in expected.items():
                self.assertEqual(M.to_minor(P(text), 0, mode), want, (text, mode))
                self.assertEqual(str(M.round_to(P(text), 0, mode)), str(want), (text, mode))

    def test_matches_python_decimal_on_random_values_for_every_mode_and_place_count(self):
        rng = random.Random(11)
        for _ in range(600):
            text = f"{'-' if rng.random() < .5 else ''}{rng.randint(0, 10 ** rng.randint(1, 12))}.{rng.randint(0, 10 ** 9):09d}"
            places = rng.randint(0, 8)
            for mode, flag in ORACLE.items():
                want = decimal.Decimal(text).quantize(decimal.Decimal(1).scaleb(-places), rounding=flag)
                got = M.round_to(P(text), places, mode)
                self.assertEqual(Fraction(str(got)), Fraction(str(want)), (text, places, mode))
                self.assertEqual(M.scale(got), places)

    def test_rounding_to_more_places_only_adds_zeros(self):
        self.assertEqual(str(M.round_to(P("1.5"), 4)), "1.5000")
        self.assertEqual(str(M.round_to(P("7"), 2)), "7.00")

    def test_unknown_mode_or_bad_places_are_errors(self):
        for args in ((P("1"), 2, "banker"), (P("1"), -1), (P("1"), 1001), (P("1"), 1.5), (P("1"), "2"), (P("1"), True)):
            with self.assertRaises(ValueError, msg=str(args)):
                M.round_to(*args)
        with self.assertRaises(ValueError):
            M.round_to(1.5, 2)

    def test_division_rounds_once_from_the_exact_quotient(self):
        table = [("10", "3", 4, "half_up", "3.3333"), ("2", "3", 4, "half_up", "0.6667"), ("2", "3", 4, "down", "0.6666"),
                 ("-2", "3", 4, "half_up", "-0.6667"), ("2", "-3", 4, "floor", "-0.6667"), ("-2", "-3", 4, "ceiling", "0.6667"),
                 ("1", "8", 2, "half_even", "0.12"), ("1", "8", 2, "half_up", "0.13"), ("1", "8", 2, "half_down", "0.12"),
                 ("3", "8", 2, "half_even", "0.38"), ("-7", "2", 0, "half_even", "-4"), ("-7", "2", 0, "half_up", "-4"),
                 ("7", "2", 0, "half_even", "4"), ("5", "2", 0, "half_even", "2"), ("100", "7", 10, "half_even", "14.2857142857"),
                 ("0", "5", 2, "half_up", "0.00"), ("0.01", "3", 2, "up", "0.01"), ("0.01", "3", 2, "down", "0.00"),
                 ("1", "3", 0, "half_up", "0"), ("1", "1", 0, "half_up", "1"), ("1.5", "0.5", 1, "half_up", "3.0"),
                 ("10", "0.003", 3, "half_up", "3333.333")]
        for a, b, places, mode, want in table:
            self.assertEqual(str(M.div(P(a), P(b), places, mode)), want, (a, b, places, mode))

    def test_division_matches_a_fraction_oracle(self):
        rng = random.Random(3)
        for _ in range(400):
            a = f"{rng.randint(-10 ** 9, 10 ** 9)}.{rng.randint(0, 999):03d}"
            b = f"{rng.choice([-1, 1]) * rng.randint(1, 10 ** 6)}.{rng.randint(0, 99):02d}"
            if Fraction(b) == 0:
                continue
            places, mode = rng.randint(0, 9), rng.choice(M.MODES)
            scaled = Fraction(a) / Fraction(b) * 10 ** places
            with decimal.localcontext() as ctx:
                ctx.prec = 600
                want = (decimal.Decimal(scaled.numerator) / decimal.Decimal(scaled.denominator)).quantize(decimal.Decimal(1), rounding=ORACLE[mode])
            result = M.div(P(a), P(b), places, mode)
            self.assertEqual(M.to_minor(result, places), int(want), (a, b, places, mode))
            self.assertEqual(M.scale(result), places)

    def test_division_errors(self):
        with self.assertRaises(ValueError) as caught:
            M.div(P("1"), P("0.00"), 2)
        self.assertIn("zero", str(caught.exception))
        for args in ((1, P("2"), 2), (P("1"), 2.0, 2), (P("1"), P("2"), -1), (P("1"), P("2"), 2, "x")):
            with self.assertRaises(ValueError):
                M.div(*args)

    def test_splitting_money_without_losing_a_cent(self):
        total = P("100.00")
        share = M.div(total, P("3"), 2, "down")
        remainder = total - share * 3
        self.assertEqual((str(share), str(remainder)), ("33.33", "0.01"))
        self.assertEqual(share * 3 + remainder, total)


class MinorUnitTests(unittest.TestCase):
    def test_round_trip_and_exactness(self):
        for minor in (0, 1, -1, 5, 99, 100, 12345, -12345, 10 ** 30, -(10 ** 30) - 7):
            self.assertEqual(M.to_minor(M.from_minor(minor)), minor)
        self.assertEqual(str(M.from_minor(1250)), "12.50")
        self.assertEqual(str(M.from_minor(-5)), "-0.05")
        self.assertEqual(str(M.from_minor(5, 0)), "5")
        self.assertEqual(str(M.from_minor(1234, 3)), "1.234")
        self.assertEqual(M.to_minor(P("12.5")), 1250)
        self.assertEqual(M.to_minor(P("12")), 1200)
        self.assertEqual(M.to_minor(P("-0.07")), -7)
        self.assertEqual(M.to_minor(P("1.234"), 3), 1234)
        self.assertEqual(M.to_minor(P("1200"), 0), 1200)
        self.assertEqual(M.to_int(P("42.000")), 42)

    def test_inexact_values_are_an_error_unless_a_mode_is_given(self):
        for text in ("12.505", "0.001", "-0.005"):
            with self.assertRaises(ValueError) as caught:
                M.to_minor(P(text))
            self.assertIn("rounding mode", str(caught.exception))
        self.assertEqual(M.to_minor(P("12.505"), 2, "half_up"), 1251)
        self.assertEqual(M.to_minor(P("12.505"), 2, "half_even"), 1250)
        self.assertEqual(M.to_minor(P("-12.505"), 2, "floor"), -1251)
        with self.assertRaises(ValueError):
            M.to_int(P("1.5"))

    def test_argument_checks(self):
        for args in ((True,), (1.5,), ("5",), (5, -1), (5, 2.0), (5, 1001)):
            with self.assertRaises(ValueError, msg=str(args)):
                M.from_minor(*args)
        for args in ((5,), ("5",), (P("5"), -1), (P("5"), 2, "nope")):
            with self.assertRaises(ValueError, msg=str(args)):
                M.to_minor(*args)


class FormatTests(unittest.TestCase):
    def test_grouping_signs_and_explicit_rounding(self):
        self.assertEqual(M.fmt(P("1234567.891"), 2, "half_up", " ", ","), "1 234 567,89")
        self.assertEqual(M.fmt(P("1234567.895"), 2, "half_up", ",", "."), "1,234,567.90")
        self.assertEqual(M.fmt(P("1234567.895"), 2, "half_even", ",", "."), "1,234,567.90")
        self.assertEqual(M.fmt(P("1234567.885"), 2, "half_even"), "1234567.88")
        self.assertEqual(M.fmt(P("-1234.5"), 2, "half_up", ","), "-1,234.50")
        self.assertEqual(M.fmt(P("999"), 0, "half_up", ","), "999")
        self.assertEqual(M.fmt(P("1000"), 0, "half_up", ","), "1,000")
        self.assertEqual(M.fmt(P("0.5"), 0, "half_up"), "1")
        self.assertEqual(M.fmt(P("12"), 3), "12.000")
        self.assertEqual(M.fmt(P("-0.001"), 2), "0.00")  # rounds to zero: no "-0.00"
        self.assertEqual(M.fmt(P("-0.006"), 2, "half_up"), "-0.01")
        self.assertEqual(M.fmt(P("1234.5"), 2, "half_up", "'", ","), "1'234,50")

    def test_bad_separators_are_rejected(self):
        for kw in ({"thousands": "1"}, {"thousands": "-"}, {"point": ""}, {"point": "5"}, {"thousands": ".", "point": "."},
                   {"thousands": "abcd"}, {"thousands": 5}, {"point": None}):
            with self.assertRaises(ValueError, msg=str(kw)):
                M.fmt(P("1"), 2, "half_up", **kw)

    def test_formatting_never_changes_the_value_it_was_given(self):
        value = P("2.675")
        M.fmt(value, 2, "half_up")
        self.assertEqual(str(value), "2.675")


class SerializationTests(unittest.TestCase):
    def test_canonical_text_round_trips_exactly(self):
        for text in ("0", "0.00", "12.50", "-12.50", "123456789012345678901234567890.0000000001", "1000", "0.000000001"):
            self.assertEqual(str(P(str(P(text)))), text)

    def test_json_encodes_a_decimal_as_a_string_never_a_number(self):
        encoded = json_encode({"price": P("12.50"), "list": [P("0.1"), P("-3")], "n": 1})
        self.assertEqual(json.loads(encoded), {"price": "12.50", "list": ["0.1", "-3"], "n": 1})
        self.assertNotIn("12.5,", encoded)
        self.assertEqual(P(json.loads(encoded)["price"]), P("12.5"))

    def test_json_still_rejects_other_unsupported_values(self):
        with self.assertRaises(ValueError):
            json_encode({"x": object()})
        with self.assertRaises(ValueError):
            json_encode({"x": decimal.Decimal("1.5")})  # a raw Python Decimal never gets in by accident


class StorageCases:
    """Shared by SQLite and PostgreSQL. Subclasses provide open(), money_type and a SUM reader."""

    def test_decimal_parameters_round_trip_exactly_and_sum_without_error(self):
        db = self.open()
        D.execute(db, f"CREATE TABLE prices (id INTEGER PRIMARY KEY, label TEXT, price {self.money_type}, minor BIGINT)")
        values = ["0.10", "0.20", "19.99", "1234567890.12", "-5.50", "0.07"]
        for number, text in enumerate(values, 1):
            value = P(text)
            D.execute(db, "INSERT INTO prices (id, label, price, minor) VALUES (?, ?, ?, ?)", [number, "x", value, M.to_minor(value)])
        rows = D.query(db, "SELECT price, minor FROM prices ORDER BY id")
        self.assertEqual([P(r["price"]) for r in rows], [P(v) for v in values])
        self.assertEqual([r["minor"] for r in rows], [M.to_minor(P(v)) for v in values])
        total = M.total([P(r["price"]) for r in rows])
        self.assertEqual(str(total), "1234567904.98")
        self.assertEqual(M.from_minor(sum(r["minor"] for r in rows)), total)  # integer minor units agree
        self.assertEqual(P(D.query(db, "SELECT price FROM prices WHERE id = ?", [3])[0]["price"]), P("19.99"))
        found = D.query(db, "SELECT id FROM prices WHERE minor = ?", [M.to_minor(P("19.99"))])
        self.assertEqual([r["id"] for r in found], [3])

    def test_a_value_survives_the_whole_trip_through_json_and_the_database(self):
        db = self.open()
        D.execute(db, f"CREATE TABLE t (v {self.money_type})")
        sent = json.loads(json_encode({"v": P("33.30")}))["v"]
        D.execute(db, "INSERT INTO t VALUES (?)", [P(sent)])
        self.assertEqual(P(D.query(db, "SELECT v FROM t")[0]["v"]), P("33.30"))


class SqliteStorage(StorageCases, unittest.TestCase):
    money_type = "TEXT"

    def open(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = D.open_database(os.path.join(temp.name, "m.sqlite"))
        self.addCleanup(D.close, db)
        return db

    def test_a_numeric_column_turns_text_into_a_float_and_the_float_is_refused(self):
        """SQLite's NUMERIC/REAL affinity is the one place money can silently become a float: parse() will not take it."""
        db = self.open()
        D.execute(db, "CREATE TABLE bad (v NUMERIC)")
        D.execute(db, "INSERT INTO bad VALUES (?)", [P("0.1")])
        value = D.query(db, "SELECT v FROM bad")[0]["v"]
        self.assertIsInstance(value, float)
        with self.assertRaises(ValueError):
            P(value)

    def test_legacy_std_sqlite_accepts_decimals_too(self):
        from yumiscript_core import stdlib_io as host
        with tempfile.TemporaryDirectory() as temp:
            path = os.path.join(temp, "l.sqlite")
            host.execute_sql(path, "CREATE TABLE t (v TEXT, w TEXT)")
            host.execute_sql(path, "INSERT INTO t VALUES (?, ?)", [P("1.10"), P("2.20")])
            host.execute_sql(path, "INSERT INTO t VALUES (:a, :b)", {"a": P("3.30"), "b": "x"})
            self.assertEqual([r["v"] for r in host.query_sql(path, "SELECT v FROM t")], ["1.10", "3.30"])


@unittest.skipIf(PG_SKIP, PG_SKIP or "")
class PostgresStorage(StorageCases, unittest.TestCase):
    money_type = "NUMERIC(40,2)"

    @classmethod
    def setUpClass(cls):
        cls.server = TempPostgres().__enter__()
        cls.count = 0

    @classmethod
    def tearDownClass(cls):
        cls.server.__exit__(None, None, None)

    def open(self):
        type(self).count += 1
        db = D.open_database(self.server.create_database(f"d{type(self).count}"), pool=4)
        self.addCleanup(D.close, db)
        return db

    def test_numeric_sums_and_comparisons_run_in_the_database_exactly(self):
        db = self.open()
        D.execute(db, "CREATE TABLE n (amount NUMERIC(20,4))")
        for text in ("0.1000", "0.2000", "0.3000"):
            D.execute(db, "INSERT INTO n VALUES (?)", [P(text)])
        total = D.query(db, "SELECT SUM(amount) AS s FROM n")[0]["s"]
        self.assertEqual(P(total), P("0.6"))
        self.assertEqual(len(D.query(db, "SELECT 1 FROM n WHERE amount > ?", [P("0.15")])), 2)
        self.assertEqual(P(D.query(db, "SELECT amount * ? AS x FROM n WHERE amount = ?", [P("3"), P("0.3")])[0]["x"]), P("0.9"))

    def test_a_value_beyond_the_column_precision_is_an_error_not_a_silent_change(self):
        db = self.open()
        D.execute(db, "CREATE TABLE n (amount NUMERIC(6,2))")
        with self.assertRaises(Exception):
            D.execute(db, "INSERT INTO n VALUES (?)", [P("12345678.12")])
        D.execute(db, "INSERT INTO n VALUES (?)", [P("12.346")])  # PostgreSQL rounds to the column scale: documented, so round first
        self.assertEqual(D.query(db, "SELECT amount FROM n")[0]["amount"], "12.35")


class FromTheLanguage(unittest.TestCase):
    SCRIPT = '''import std.decimal as dec
import std.json as json
let a = dec.parse("12.50")
let b = dec.parse("0.075")
print(a + b, a - b, a * b, -a, abs(dec.parse("-3")))
print(a + 1, 2 * a, a > b, a == dec.parse("12.5"), a < 13)
print(dec.div(dec.parse("10"), dec.parse("3"), 4, "half_up"), dec.div(dec.parse("1"), dec.parse("8"), 2, "half_even"))
print(dec.round(dec.parse("2.675"), 2, "half_up"), dec.round(dec.parse("-2.5"), 0, "half_even"), dec.round(dec.parse("-2.5"), 0, "half_up"))
print(dec.format(dec.parse("1234567.891"), 2, "half_up", " ", ","), dec.to_minor(a), dec.from_minor(-5))
print(json.encode({"price": a}), str(a) + " RUB")
print(sum([a, b, dec.parse("1")]), max(a, b), min(a, b), dec.sum([a, b]))
let func_total = fn(items) => dec.sum(items)
print(func_total([dec.parse("0.1"), dec.parse("0.2")]))
var failures = []
try { let x = a / b } catch e { failures = append(failures, "slash") }
try { let x = a + 1.5 } catch e { failures = append(failures, "float") }
try { dec.parse(0.1) } catch e { failures = append(failures, "parse") }
try { dec.to_minor(dec.parse("12.505")) } catch e { failures = append(failures, "minor") }
try { dec.div(a, dec.parse("0"), 2) } catch e { failures = append(failures, "zero") }
try { let n = int(a) } catch e { failures = append(failures, "int") }
try { let n = float(a) } catch e { failures = append(failures, "tofloat") }
try { let n = round(a) } catch e { failures = append(failures, "round") }
print(failures)
'''
    EXPECTED = ["12.575 12.425 0.93750 -12.50 3", "13.50 25.00 true true true", "3.3333 0.12", "2.68 -2 -3",
                "1 234 567,89 1250 -0.05", '{"price":"12.50"} 12.50 RUB', "13.575 12.50 0.075 12.575", "0.3",
                "[slash, float, parse, minor, zero, int, tofloat, round]"]

    def test_ast_and_vm_print_the_same_exact_results_and_every_unsafe_use_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "t.yus"
            script.write_text(self.SCRIPT, encoding="utf-8")
            outputs = []
            for extra in ((), ("--vm",)):
                result = subprocess.run([*CLI, "run", *extra, "t.yus"], cwd=temp, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                outputs.append(result.stdout.splitlines())
            self.assertEqual(outputs[0], self.EXPECTED)
            self.assertEqual(outputs[0], outputs[1])

    def test_a_price_calculation_matches_the_floating_point_version_only_where_floats_are_exact(self):
        rows = [("19.99", 3), ("0.10", 3), ("4.35", 100)]
        exact_total = M.total([P(price) * qty for price, qty in rows])
        self.assertEqual(str(exact_total), "495.27")
        float_total = sum(float(price) * qty for price, qty in rows)
        self.assertNotEqual(repr(float_total), "495.27")  # why the float version is not used for money


if __name__ == "__main__":
    unittest.main()
