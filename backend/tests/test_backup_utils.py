from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backup_utils import (  # noqa: E402
    BACKUP_COLLECTIONS,
    BACKUP_TMP_DIRNAME,
    apply_backup_restore,
    build_backup_zip,
    build_courses_export_zip,
)


def _matches(doc: dict, query: dict) -> bool:
    for k, v in query.items():
        if isinstance(v, dict) and "$in" in v:
            if doc.get(k) not in v["$in"]:
                return False
        elif doc.get(k) != v:
            return False
    return True


class FakeCursor:
    def __init__(self, docs):
        self._docs = [dict(d) for d in docs]

    async def to_list(self, length=None):
        if length is None:
            return [dict(d) for d in self._docs]
        return [dict(d) for d in self._docs[:length]]


class FakeCollection:
    def __init__(self, initial=None):
        self.docs = [dict(d) for d in (initial or [])]

    def find(self, query=None):
        q = query or {}
        matched = [d for d in self.docs if _matches(d, q)]
        return FakeCursor(matched)

    async def count_documents(self, query=None):
        q = query or {}
        return sum(1 for d in self.docs if _matches(d, q))

    async def delete_many(self, query):
        if not query:
            self.docs.clear()
        else:
            self.docs = [d for d in self.docs if not _matches(d, query)]

    async def insert_many(self, docs):
        for d in docs:
            self.docs.append(dict(d))

    async def insert_one(self, doc):
        self.docs.append(dict(doc))

    async def update_one(self, filter_dict, update_dict, upsert=False):
        set_data = update_dict.get("$set", {})
        for idx, doc in enumerate(self.docs):
            if _matches(doc, filter_dict):
                updated = dict(doc)
                updated.update(set_data)
                self.docs[idx] = updated
                return
        if upsert:
            new_doc = dict(filter_dict)
            new_doc.update(set_data)
            self.docs.append(new_doc)


class FakeDB:
    def __init__(self, initial_data=None):
        data = initial_data or {}
        self._cols = {name: FakeCollection(data.get(name, [])) for name in BACKUP_COLLECTIONS}

    def __getitem__(self, name):
        return self._cols[name]

    def __getattr__(self, name):
        if name in self._cols:
            return self._cols[name]
        raise AttributeError(name)


class BackupUtilsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.upload_dir = self.root / "uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)

        # Create sample PDF, thumbnail, and temp dotfile that must be ignored
        (self.upload_dir / "modul1.pdf").write_bytes(b"%PDF-1.4\nSample PDF content\n%%EOF")
        (self.upload_dir / "cover.png").write_bytes(b"\x89PNG\r\n\x1a\nfake-png")
        tmp_dir = self.upload_dir / BACKUP_TMP_DIRNAME
        tmp_dir.mkdir(exist_ok=True)
        (tmp_dir / "ignored.pdf").write_bytes(b"%PDF-1.4\nShould not be exported")

        self.initial_data = {
            "users": [
                {"id": "u-admin", "email": "admin@lms.id", "name": "Admin", "role": "admin"},
                {"id": "u-student", "email": "s1@lms.id", "name": "Budi", "role": "student"},
            ],
            "programs": [{"id": "p-1", "title": "Program A"}],
            "courses": [{"id": "c-1", "program_id": "p-1", "title": "Kursus A"}],
            "modules": [
                {
                    "id": "m-1",
                    "course_id": "c-1",
                    "title": "Modul Satu",
                    "pdf_url": "/api/uploads/modul1.pdf",
                }
            ],
            "enrollments": [{"id": "e-1", "course_id": "c-1", "student_id": "u-student"}],
            "progress": [{"id": "pr-1", "enrollment_id": "e-1", "module_id": "m-1"}],
            "submissions": [],
        }
        self.db = FakeDB(self.initial_data)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, coro):
        return asyncio.run(coro)

    def test_build_backup_zip_full_database_and_pdfs(self):
        zip_full, manifest_full = self._run(
            build_backup_zip(self.db, self.upload_dir, "lms_test", scope="full")
        )
        try:
            with zipfile.ZipFile(zip_full, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("manifest.json", names)
                for col in BACKUP_COLLECTIONS:
                    self.assertIn(f"database/{col}.json", names)
                self.assertIn("pdfs/modul1.pdf", names)
                self.assertIn("thumbnails/cover.png", names)
                self.assertNotIn("pdfs/ignored.pdf", names)

                parsed_manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                self.assertEqual(parsed_manifest["scope"], "full")
                self.assertEqual(parsed_manifest["pdfs"][0]["module_title"], "Modul Satu")
                self.assertEqual(parsed_manifest["pdfs"][0]["course_title"], "Kursus A")
                self.assertEqual(manifest_full["collections"]["users"], 2)
        finally:
            if zip_full.exists():
                zip_full.unlink()

        zip_db, _ = self._run(
            build_backup_zip(self.db, self.upload_dir, "lms_test", scope="database")
        )
        try:
            with zipfile.ZipFile(zip_db, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("database/users.json", names)
                self.assertFalse(any(n.startswith("pdfs/") for n in names))
                self.assertFalse(any(n.startswith("thumbnails/") for n in names))
        finally:
            if zip_db.exists():
                zip_db.unlink()

        zip_pdfs, _ = self._run(
            build_backup_zip(self.db, self.upload_dir, "lms_test", scope="pdfs")
        )
        try:
            with zipfile.ZipFile(zip_pdfs, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("pdfs/modul1.pdf", names)
                self.assertFalse(any(n.startswith("database/") for n in names))
                self.assertFalse(any(n.startswith("thumbnails/") for n in names))
        finally:
            if zip_pdfs.exists():
                zip_pdfs.unlink()

    def test_restore_replace_mode_and_admin_lockout_protection(self):
        # Create backup whose users collection has NO admin
        backup_zip = self.root / "no-admin-backup.zip"
        with zipfile.ZipFile(backup_zip, "w") as zf:
            zf.writestr(
                "database/users.json",
                json.dumps([{"id": "u-student-2", "email": "s2@lms.id", "name": "Siti", "role": "student"}]),
            )
            zf.writestr("database/programs.json", json.dumps([{"id": "p-new", "title": "Program Baru"}]))
            zf.writestr("pdfs/restored.pdf", b"%PDF-1.5\nRestored PDF")
            zf.writestr("thumbnails/banner.jpg", b"\xff\xd8\xff\xe0fake-jpg")

        # Wipe current upload files to prove restore brings them back
        (self.upload_dir / "modul1.pdf").unlink()
        (self.upload_dir / "cover.png").unlink()

        current_admin = {"id": "u-admin", "email": "admin@lms.id", "name": "Admin", "role": "admin"}
        result = self._run(
            apply_backup_restore(
                db=self.db,
                upload_dir=self.upload_dir,
                zip_path=backup_zip,
                restore_database=True,
                restore_files=True,
                mode="replace",
                current_admin_doc=current_admin,
            )
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["restored_collections"]["programs"], 1)
        self.assertEqual(result["restored_pdfs"], ["restored.pdf"])
        self.assertEqual(result["restored_thumbnails"], ["banner.jpg"])
        self.assertTrue(len(result["warnings"]) == 1)

        # Verify old program replaced and admin preserved
        self.assertEqual(self.db.programs.docs, [{"id": "p-new", "title": "Program Baru"}])
        roles = [u["role"] for u in self.db.users.docs]
        self.assertIn("admin", roles)
        self.assertIn("student", roles)
        self.assertTrue((self.upload_dir / "restored.pdf").is_file())
        self.assertTrue((self.upload_dir / "banner.jpg").is_file())

    def test_restore_merge_mode_upserts_without_wiping_unrelated_docs(self):
        backup_zip = self.root / "merge-backup.zip"
        with zipfile.ZipFile(backup_zip, "w") as zf:
            zf.writestr(
                "database/programs.json",
                json.dumps([
                    {"id": "p-1", "title": "Program A Updated"},
                    {"id": "p-2", "title": "Program Dua"},
                ]),
            )

        result = self._run(
            apply_backup_restore(
                db=self.db,
                upload_dir=self.upload_dir,
                zip_path=backup_zip,
                restore_database=True,
                restore_files=False,
                mode="merge",
            )
        )
        self.assertEqual(result["restored_collections"]["programs"], 2)
        titles = {p["id"]: p["title"] for p in self.db.programs.docs}
        self.assertEqual(titles, {"p-1": "Program A Updated", "p-2": "Program Dua"})
        # Other collections untouched
        self.assertEqual(len(self.db.users.docs), 2)

    def test_restore_rejects_malicious_and_invalid_archives_atomically(self):
        # 1. Non-zip file
        not_zip = self.root / "not.zip"
        not_zip.write_text("plain text", encoding="utf-8")
        with self.assertRaises(ValueError):
            self._run(apply_backup_restore(self.db, self.upload_dir, not_zip))

        # 2. Zip Slip path traversal
        slip_zip = self.root / "slip.zip"
        with zipfile.ZipFile(slip_zip, "w") as zf:
            zf.writestr("../evil.pdf", b"%PDF-1.4\nevil")
        with self.assertRaises(ValueError):
            self._run(apply_backup_restore(self.db, self.upload_dir, slip_zip))

        # 3. Fake PDF without %PDF magic bytes (even alongside valid DB json -> must not mutate DB!)
        fake_pdf_zip = self.root / "fake-pdf.zip"
        with zipfile.ZipFile(fake_pdf_zip, "w") as zf:
            zf.writestr("database/programs.json", json.dumps([]))
            zf.writestr("pdfs/fake.pdf", b"NOT_A_PDF_HEADER")
        with self.assertRaises(ValueError):
            self._run(apply_backup_restore(self.db, self.upload_dir, fake_pdf_zip))
        # Verify DB remained untouched after rejection
        self.assertEqual(self.db.programs.docs, [{"id": "p-1", "title": "Program A"}])

        # 4. Disallowed collection name
        bad_col_zip = self.root / "bad-col.zip"
        with zipfile.ZipFile(bad_col_zip, "w") as zf:
            zf.writestr("database/system.users.json", json.dumps([{"id": "x"}]))
        with self.assertRaises(ValueError):
            self._run(apply_backup_restore(self.db, self.upload_dir, bad_col_zip))
        self.assertEqual(len(self.db.users.docs), 2)

    def test_build_courses_export_zip_all_and_missing_pdfs(self):
        # Add second course + missing PDF reference + local thumbnail on course c-1
        (self.upload_dir / "modul2.pdf").write_bytes(b"%PDF-1.4\nSecond PDF\n%%EOF")
        self.db.courses.docs[0]["thumbnail"] = "/api/uploads/cover.png"
        self.db.courses.docs.append({"id": "c-2", "program_id": "p-1", "title": "Kursus B"})
        self.db.modules.docs.append(
            {"id": "m-2", "course_id": "c-2", "title": "Modul Dua", "pdf_url": "/api/uploads/modul2.pdf"}
        )
        self.db.modules.docs.append(
            {"id": "m-3", "course_id": "c-2", "title": "Modul Hilang", "pdf_url": "/api/uploads/missing.pdf"}
        )

        zip_path, manifest = self._run(
            build_courses_export_zip(self.db, self.upload_dir, "lms_test")
        )
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("courses.csv", names)
                self.assertIn("modules.csv", names)
                self.assertIn("database/courses.json", names)
                self.assertIn("database/modules.json", names)
                self.assertIn("pdfs/modul1.pdf", names)
                self.assertIn("pdfs/modul2.pdf", names)
                self.assertIn("thumbnails/cover.png", names)
                self.assertIn("manifest.json", names)

                courses_csv = zf.read("courses.csv").decode("utf-8-sig")
                modules_csv = zf.read("modules.csv").decode("utf-8-sig")
                self.assertIn("Kursus A", courses_csv)
                self.assertIn("Kursus B", courses_csv)
                self.assertIn("modul1.pdf", courses_csv)
                self.assertIn("Modul Dua", modules_csv)

            self.assertEqual(manifest["collections"], {"courses": 2, "modules": 3})
            self.assertEqual(len(manifest["pdfs"]), 2)
            self.assertEqual(len(manifest["missing_pdfs"]), 1)
            self.assertEqual(manifest["missing_pdfs"][0]["filename"], "missing.pdf")
        finally:
            if zip_path.exists():
                zip_path.unlink()

    def test_build_courses_export_zip_single_course_and_roundtrip_restore(self):
        (self.upload_dir / "modul2.pdf").write_bytes(b"%PDF-1.4\nSecond PDF\n%%EOF")
        self.db.courses.docs.append({"id": "c-2", "program_id": "p-1", "title": "Kursus B"})
        self.db.modules.docs.append(
            {"id": "m-2", "course_id": "c-2", "title": "Modul Dua", "pdf_url": "/api/uploads/modul2.pdf"}
        )

        zip_path, manifest = self._run(
            build_courses_export_zip(
                self.db,
                self.upload_dir,
                "lms_test",
                course_filter={"id": "c-1"},
                single_course_id="c-1",
            )
        )
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("pdfs/modul1.pdf", names)
                self.assertNotIn("pdfs/modul2.pdf", names)
                self.assertEqual(manifest["course_id"], "c-1")
                self.assertEqual(manifest["collections"], {"courses": 1, "modules": 1})

            # Remove c-1 course, m-1 module, and modul1.pdf, then restore via merge
            self.db.courses.docs = [c for c in self.db.courses.docs if c["id"] != "c-1"]
            self.db.modules.docs = [m for m in self.db.modules.docs if m["id"] != "m-1"]
            (self.upload_dir / "modul1.pdf").unlink()

            result = self._run(
                apply_backup_restore(
                    db=self.db,
                    upload_dir=self.upload_dir,
                    zip_path=zip_path,
                    restore_database=True,
                    restore_files=True,
                    mode="merge",
                )
            )
            self.assertEqual(result["restored_collections"], {"courses": 1, "modules": 1})
            self.assertEqual(result["restored_pdfs"], ["modul1.pdf"])
            self.assertTrue((self.upload_dir / "modul1.pdf").is_file())
            self.assertEqual(len(self.db.courses.docs), 2)
            self.assertEqual(len(self.db.modules.docs), 2)
            # Unrelated collections untouched
            self.assertEqual(len(self.db.users.docs), 2)
            self.assertEqual(len(self.db.programs.docs), 1)
        finally:
            if zip_path.exists():
                zip_path.unlink()


if __name__ == "__main__":
    unittest.main()
