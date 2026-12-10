"""Set TEST_DATABASE_URI to a dedicated test database (postgresql+psycopg://...).
From Backend run:
    DATABASE_URI="$TEST_DATABASE_URI" uv run alembic upgrade head
    uv run python -m unittest discover -s tests
"""

import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg

INSERT_RULE = """
    INSERT INTO court_price_rules (court_id, weekday, start_minute, end_minute, price_paise)
    VALUES (%s, 0, %s, %s, %s)
"""


class CourtDatabaseCase(unittest.TestCase):
    def setUp(self):
        uri = os.environ.get("TEST_DATABASE_URI")
        if not uri:
            self.skipTest(
                "Set TEST_DATABASE_URI to a migrated PostgreSQL test database"
            )
        self.dsn = uri.replace("postgresql+psycopg://", "postgresql://", 1)
        self.db = self.enterContext(psycopg.connect(self.dsn, autocommit=True))
        token = uuid4()
        phone = f"+1{token.int % 10**14:014d}"
        with self.db.transaction():
            (owner_id,) = self.db.execute(
                """INSERT INTO users (name, age, email, phone_number, password_hash)
                   VALUES ('Test owner', 25, %s, %s, 'test') RETURNING id""",
                (f"{token.hex}@example.invalid", phone),
            ).fetchone()
            (venue_id,) = self.db.execute(
                """INSERT INTO venues (owner_id, name, address_line, city, phone_number,
                          opens_at, closes_at, default_slot_duration_minutes, base_price_paise)
                   VALUES (%s, 'Test venue', '1 Road', 'Pune', %s, '08:00', '20:00', 60, 500)
                   RETURNING id""",
                (owner_id, phone),
            ).fetchone()
            self.venue_id = venue_id
            (self.court_id,) = self.db.execute(
                """INSERT INTO courts (venue_id, name, max_players)
                   VALUES (%s, 'Test court', 4) RETURNING id""",
                (venue_id,),
            ).fetchone()
        # Cleanups run in reverse order. Deleting the court also removes its prices.
        self.addCleanup(self.db.execute, "DELETE FROM users WHERE id = %s", (owner_id,))
        self.addCleanup(
            self.db.execute, "DELETE FROM venues WHERE id = %s", (venue_id,)
        )
        self.addCleanup(
            self.db.execute, "DELETE FROM courts WHERE id = %s", (self.court_id,)
        )


class VenueStorageTests(CourtDatabaseCase):
    def test_blank_names_rejected(self):
        for table, row_id in (("venues", self.venue_id), ("courts", self.court_id)):
            with self.subTest(table=table), self.assertRaises(psycopg.errors.CheckViolation) as error:
                self.db.execute(f"UPDATE {table} SET name = %s WHERE id = %s", ("\t", row_id))
            self.assertEqual(error.exception.diag.constraint_name, f"ck_{table}_name")

    def test_map_url_survives_create_and_edit(self):
        from app.schemas.venue import VenueUpdateRequest

        first = "https://maps.app.goo.gl/first"
        second = str(VenueUpdateRequest(maps_url="https://maps.app.goo.gl/second").maps_url)
        with self.db.transaction():
            (copy_id,) = self.db.execute(
                """INSERT INTO venues (owner_id, name, address_line, city, phone_number,
                          opens_at, closes_at, default_slot_duration_minutes, base_price_paise, maps_url)
                   SELECT owner_id, name, address_line, city, phone_number, opens_at, closes_at,
                          default_slot_duration_minutes, base_price_paise, %s FROM venues WHERE id = %s
                   RETURNING id""", (first, self.venue_id)
            ).fetchone()
        self.addCleanup(self.db.execute, "DELETE FROM venues WHERE id = %s", (copy_id,))
        with psycopg.connect(self.dsn) as editor:
            self.assertEqual(editor.execute("SELECT maps_url FROM venues WHERE id = %s", (copy_id,)).fetchone(), (first,))
            editor.execute("UPDATE venues SET maps_url = %s WHERE id = %s", (second, copy_id))
        with psycopg.connect(self.dsn) as reader:
            self.assertEqual(reader.execute("SELECT maps_url FROM venues WHERE id = %s", (copy_id,)).fetchone(), (second,))


class CourtPriceRuleTests(CourtDatabaseCase):
    def test_overlapping_writes_allow_one_commit(self):
        with (
            psycopg.connect(self.dsn, autocommit=True) as rival,
            ThreadPoolExecutor(1) as pool,
        ):
            rival.execute("SET statement_timeout = '15s'")
            rival_pid = rival.info.backend_pid
            with self.db.transaction():
                self.db.execute(INSERT_RULE, (self.court_id, 600, 660, 500))
                attempt = pool.submit(
                    rival.execute, INSERT_RULE, (self.court_id, 630, 690, 700)
                )
                # Hold the first write open until PostgreSQL sees the second writer waiting.
                deadline = time.monotonic() + 10
                while not self.db.execute(
                    "SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))",
                    (rival_pid,),
                ).fetchone()[0]:
                    if attempt.done():
                        attempt.result()
                        self.fail(
                            "Both overlapping writes proceeded before the first commit"
                        )
                    if time.monotonic() >= deadline:
                        self.fail("The second writer never waited for the first")
                    time.sleep(0.01)

            with self.assertRaises(psycopg.errors.ExclusionViolation) as error:
                attempt.result()
            self.assertEqual(
                error.exception.diag.constraint_name, "ex_court_price_rules_no_overlap"
            )
        self.assertEqual(
            self.db.execute(
                "SELECT start_minute, end_minute, price_paise FROM court_price_rules WHERE court_id = %s",
                (self.court_id,),
            ).fetchall(),
            [(600, 660, 500)],
        )

    def test_adjacent_windows_switch_to_zero_at_boundary(self):
        self.db.execute(INSERT_RULE, (self.court_id, 600, 660, 500))
        self.db.execute(INSERT_RULE, (self.court_id, 660, 720, 0))
        for minute, expected in ((659, [(500,)]), (660, [(0,)]), (720, [])):
            with self.subTest(minute=minute):
                prices = self.db.execute(
                    """SELECT price_paise FROM court_price_rules
                       WHERE court_id = %s AND weekday = 0
                         AND int4range(start_minute, end_minute) @> %s::integer""",
                    (self.court_id, minute),
                ).fetchall()
                self.assertEqual(prices, expected)
