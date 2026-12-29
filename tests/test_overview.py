import tempfile
import unittest

from portion.db import Store, add_entry, day, edit_entry, export_pack, import_pack, remove_entry
from portion.models import Entry, EntryEdit, Transfer
from tests.test_diary import DT, FOOD, PAY


class OverviewTotalsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Store(self.tmp.name)
        self.s.init()

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, entry=None, kcal=1875, **kwargs):
        self.p = Transfer.model_validate(
            {
                "version": 1,
                "foods": [FOOD],
                "entries": [entry or PAY],
                "summaries": [
                    {
                        "day": DT,
                        "nutrients": {"kcal": kcal, "salt": 3},
                        "estimated": ["kcal"],
                        "completeness": "final",
                        **kwargs,
                    }
                ],
            }
        )
        import_pack(self.s, self.p, True)

    def test_archive_total_not_added_to_details(self):
        self.load()
        with self.s.open() as c:
            d = day(c, DT)
            self.assertEqual(d["confirmed"]["kcal"]["value"], 150)
            self.assertEqual(d["totals"]["kcal"]["value"], 1875)
            self.assertTrue(d["totals"]["kcal"]["estimated"])
            self.assertEqual(d["totals"]["fiber"]["value"], 2)
            self.assertTrue(d["totals"]["fiber"]["uncertain"])
            self.assertEqual(d["totals"]["salt"]["value"], 3)
            self.assertFalse(d["totals"]["salt"]["uncertain"])
            self.assertIsNone(day(c, "2030-01-05")["totals"]["kcal"]["value"])

    def test_live_changes_moves_tombstones_and_assumptions(self):
        self.load()
        with self.s.open(write=True) as c:
            add_entry(c, Entry.model_validate({**PAY, "external_id": "later"}))
            add_entry(c, Entry.model_validate({**PAY, "external_id": "estimate", "status": "assumed"}))
            self.assertEqual(day(c, DT)["totals"]["kcal"]["value"], 2025)
            edit_entry(c, "demo-one", EntryEdit(revision=1, quantity=100, day=DT))
            self.assertEqual(day(c, DT)["totals"]["kcal"]["value"], 2175)
            edit_entry(c, "demo-one", EntryEdit(revision=2, quantity=100, day="2030-01-03"))
            self.assertEqual(day(c, DT)["totals"]["kcal"]["value"], 1875)
            self.assertEqual(day(c, "2030-01-03")["totals"]["kcal"]["value"], 300)
            remove_entry(c, "later", 1)
            self.assertEqual(day(c, DT)["totals"]["kcal"]["value"], 1725)
            self.assertTrue(day(c, DT)["totals"]["salt"]["uncertain"])
        with self.s.open() as c:
            packet = Transfer.model_validate(export_pack(c))
        with tempfile.TemporaryDirectory() as dest:
            clone = Store(dest)
            clone.init()
            import_pack(clone, packet, True)
            import_pack(clone, packet, True)
            with clone.open() as c:
                self.assertEqual(day(c, DT)["totals"]["kcal"]["value"], 1725)

    def test_legacy_backfill_uses_initial_archived_not_edited_rows(self):
        self.load({**PAY, "external_id": "chat:synthetic"})
        with self.s.open(write=True) as c:
            edit_entry(c, "chat:synthetic", EntryEdit(revision=1, quantity=100, day=DT))
            add_entry(c, Entry.model_validate({**PAY, "external_id": "extra", "source": "Ручной ввод"}))
            c.execute("DELETE FROM summary_bases")
        self.s.init()
        with self.s.open() as c:
            self.assertEqual(day(c, DT)["totals"]["kcal"]["value"], 2175)

    def test_unknown_legacy_origins_are_not_silently_counted_twice(self):
        self.load()
        with self.s.open(write=True) as c:
            c.execute("DELETE FROM summary_bases")
        self.s.init()
        with self.s.open() as c:
            t = day(c, DT)["totals"]["kcal"]
            self.assertTrue(t["uncertain"])
            self.assertIsNone(t["adjustment"])

    def test_partial_source_doesnt_reduce_a_fuller_itemisation(self):
        self.load(kcal=75, completeness="partial")
        with self.s.open() as c:
            t = day(c, DT)["totals"]["kcal"]
            self.assertEqual(t["value"], 150)
            self.assertTrue(t["uncertain"])
