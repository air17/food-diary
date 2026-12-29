"""Private archive repair. All inputs below are fictional."""

import copy
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from portion import admin
from portion.db import (
    Conflict,
    Store,
    add_entry,
    day,
    dec,
    edit_entry,
    enc,
    getentry,
    import_pack,
    remove_entry,
)
from portion.models import Entry, EntryEdit, Transfer
from portion.reconcile import reconcile_pack

DATE = "2030-05-04"
FOOD = {"id": "test-item", "name": "Fixture", "base_qty": 100, "unit": "g", "nutrients": {"kcal": 300}}
ITEM = {"external_id": "chat:test-one", "food_id": "test-item", "day": DATE, "quantity": 100}


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        self.store.init()
        self.original = {
            "version": 1,
            "foods": [FOOD],
            "entries": [ITEM],
            "summaries": [{"day": DATE, "nutrients": {"kcal": 700}}],
            "review": [{"source": "fixture", "text": "Question A"}],
        }
        self.old = Transfer.model_validate(self.original)
        import_pack(self.store, self.old, True)
        self.new = copy.deepcopy(self.original)
        self.new["foods"][0]["nutrients"]["kcal"] = 310
        self.new["entries"][0]["nutrients"] = {"kcal": 305}
        self.new["summaries"][0].update(completeness="final", nutrients={"kcal": 745})
        self.new["review"].append({"source": "fixture", "text": "Question B"})

    def run_repair(self, apply=True):
        return reconcile_pack(self.store, self.old, Transfer.model_validate(self.new), apply)

    def test_dry_apply_repeat_and_live_delta(self):
        with self.store.open(write=True) as c:
            c.execute("INSERT INTO review_flags SELECT id,1 FROM review")
            c.execute("INSERT INTO meta VALUES('marker','unchanged')")
            c.execute("INSERT INTO sessions VALUES('fixture','csrf',999999)")
            add_entry(c, Entry.model_validate({**ITEM, "external_id": "live", "quantity": 20}))
        with self.store.open() as c:
            old_audit = c.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
            before = list(c.iterdump())
        dry = self.run_repair(False)
        with self.store.open() as c:
            self.assertEqual(list(c.iterdump()), before)
        self.assertEqual(self.run_repair(), dry)
        self.assertEqual(dry["entries"]["updated"], 1)
        with self.store.open() as c:
            entry = getentry(c, ITEM["external_id"])
            self.assertEqual((entry["revision"], entry["nutrients"]["kcal"]), (2, 305))
            self.assertEqual(day(c, DATE)["totals"]["kcal"]["value"], 805)  # 745 source + live 60.
            self.assertEqual(c.execute("SELECT COUNT(*) FROM audit").fetchone()[0], old_audit + 1)
            self.assertEqual(c.execute("SELECT v FROM meta WHERE k='marker'").fetchone()[0], "unchanged")
            self.assertEqual(c.execute("SELECT checked FROM review_flags").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 1)
            snapshot = list(c.iterdump())
        again = self.run_repair()
        self.assertEqual(again["summary_bases"]["written"], 0)
        self.assertEqual(again["entries"]["updated"], 0)
        with self.store.open() as c:
            self.assertEqual(snapshot, list(c.iterdump()))

    def test_legacy_profile_and_catalog_archive_replay_together(self):
        # Old on-disk profiles and source packets have no nullable goal fields.
        profile = {
            "timezone": "UTC",
            "rules": ["Test rule"],
            "protein_min": 0,
            "protein_max": 0,
            "kcal_goal": 1725,
        }
        with self.store.open(write=True) as db:
            db.execute("UPDATE meta SET v=? WHERE k='profile'", (enc(profile),))
        old = Transfer.model_validate({**self.original, "profile": profile})
        # Same old pack still matches before a correction, even with no archive flag.
        replay = import_pack(self.store, old, False)
        self.assertEqual(replay["foods"], {"new": 0, "same": 1})
        self.new["foods"][0]["archived"] = True
        new = Transfer.model_validate({**self.new, "profile": profile})
        repaired = reconcile_pack(self.store, old, new, True)
        self.assertEqual(repaired["foods"]["updated"], 1)
        again = reconcile_pack(self.store, old, new, True)
        self.assertTrue(
            all(again[table]["conflicts"] == 0 for table in ("foods", "entries", "summaries", "review"))
        )
        self.assertEqual(again["foods"]["updated"], 0)
        with self.store.open() as db:
            self.assertEqual(dec(db.execute("SELECT v FROM meta WHERE k='profile'").fetchone()[0]), profile)
            self.assertEqual(getentry(db, ITEM["external_id"])["nutrients"]["kcal"], 305)

    def test_review_time_unchanged_by_legacy_or_new_reconcile(self):
        with self.store.open(write=True) as db:
            db.execute("UPDATE meta SET v=? WHERE k='profile'", (enc({"goal_review_time": "19:30"}),))
        old = Transfer.model_validate({**self.original, "profile": {"timezone": "UTC"}})
        for profile in ({"timezone": "UTC"}, {"goal_review_time": "22:15"}):
            new = Transfer.model_validate({**self.new, "profile": profile})
            reconcile_pack(self.store, old, new, True)
            with self.store.open() as db:
                saved = dec(db.execute("SELECT v FROM meta WHERE k='profile'").fetchone()[0])
            self.assertEqual(saved, {"goal_review_time": "19:30"})

    def test_tombstones_and_omissions(self):
        with self.store.open(write=True) as c:
            remove_entry(c, ITEM["external_id"], 1)
        self.assertEqual(self.run_repair()["entries"]["preserved"], 1)
        with self.store.open() as c:
            self.assertTrue(getentry(c, ITEM["external_id"], True)["removed"])
        del self.new["entries"][:]
        result = self.run_repair()
        self.assertEqual(result["entries"]["omitted"], 1)
        with self.store.open() as c:
            self.assertTrue(getentry(c, ITEM["external_id"], True)["removed"])

    def test_conflicts_protect_edits_and_readd(self):
        with self.store.open(write=True) as c:
            edit_entry(c, ITEM["external_id"], EntryEdit(day=DATE, quantity=30, revision=1))
            food = dec(c.execute("SELECT doc FROM foods").fetchone()[0])
            food["name"] = "Owner's edit"
            c.execute("UPDATE foods SET doc=?", (enc(food),))
        self.new["entries"].append({**ITEM, "external_id": "new-note"})
        out = self.run_repair()
        self.assertEqual(out["entries"]["conflicts"], 2)
        self.assertEqual(out["foods"]["conflicts"], 1)
        with self.store.open() as c:
            self.assertEqual(getentry(c, ITEM["external_id"])["nutrients"]["kcal"], 90)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 1)
            self.assertEqual(dec(c.execute("SELECT doc FROM foods").fetchone()[0])["name"], "Owner's edit")

    def test_alignment_and_immutable_source(self):
        # If both transfer entries are unchanged and derive from the catalog,
        # later catalog maintenance must not revise the past item's calories.
        self.new["entries"] = self.original["entries"]
        self.assertEqual(self.run_repair()["entries"]["updated"], 0)
        with self.store.open() as c:
            self.assertEqual(getentry(c, ITEM["external_id"])["nutrients"]["kcal"], 300)
        another = Store(Path(self.temp.name) / "empty")
        another.init()
        with self.assertRaises(Conflict):
            reconcile_pack(another, self.old, Transfer.model_validate(self.new), True)

    def test_archived_conflicts_ignore_transfers_omitted_rows(self):
        # Omitting an otherwise intact source entry is not a removal.
        self.new["entries"] = []
        self.new["summaries"] = []
        out = self.run_repair()
        self.assertEqual(out["entries"]["omitted"], 1)
        with self.store.open() as c:
            self.assertFalse(getentry(c, ITEM["external_id"])["removed"])
            self.assertEqual(c.execute("SELECT COUNT(*) FROM summaries").fetchone()[0], 1)

    def test_bad_source_rolls_back(self):
        self.new["entries"].append({**ITEM, "external_id": "new", "food_id": "unavailable"})
        with self.store.open() as c:
            before = list(c.iterdump())
        with self.assertRaises(ValueError):
            self.run_repair()
        with self.store.open() as c:
            self.assertEqual(before, list(c.iterdump()))

    def test_private_cli_backup_and_redacted_output(self):
        with patch.dict(os.environ, {"PORTION_DATA": self.temp.name}):
            src = Path(self.temp.name) / "old.json"
            dest = Path(self.temp.name) / "revised.json"
            src.write_text(json.dumps(self.original))
            dest.write_text(json.dumps(self.new))
            with redirect_stdout(io.StringIO()) as output:
                admin.main(["reconcile", str(src), str(dest), "--apply"])
            self.assertNotIn("Fixture", output.getvalue())
            self.assertTrue(json.loads(output.getvalue())["applied"])
            copies = list((Path(self.temp.name) / "backups").glob("pre-reconcile-*.sqlite3"))
            self.assertEqual(len(copies), 1)
            self.assertEqual(copies[0].stat().st_mode & 0o777, 0o600)
            with sqlite3.connect(copies[0]) as backup:
                row = dec(backup.execute("SELECT doc FROM summaries WHERE day=?", (DATE,)).fetchone()[0])
            self.assertEqual(row["nutrients"]["kcal"], 700)
