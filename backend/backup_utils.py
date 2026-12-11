from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

try:
    from bson.json_util import dumps as bson_dumps
    from bson.json_util import loads as bson_loads
except ImportError:  # pragma: no cover - fallback for local unit tests without pymongo
    def bson_dumps(obj: Any, **kwargs: Any) -> str:
        return json.dumps(obj, default=str, **kwargs)

    def bson_loads(data: str) -> Any:
        return json.loads(data)


BACKUP_FORMAT_VERSION = 1
BACKUP_COLLECTIONS: Tuple[str, ...] = (
    "users",
    "programs",
    "courses",
    "modules",
    "enrollments",
    "progress",
    "submissions",
)
ALLOWED_THUMBNAIL_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
MAX_BACKUP_UPLOAD_BYTES = 200 * 1024 * 1024  # 200 MB
MAX_UNCOMPRESSED_TOTAL_BYTES = 500 * 1024 * 1024  # 500 MB
MAX_SINGLE_FILE_BYTES = 100 * 1024 * 1024  # 100 MB
BACKUP_TMP_DIRNAME = ".backup_tmp"
STREAM_CHUNK_SIZE = 1024 * 1024  # 1 MB


def ensure_tmp_dir(upload_dir: Path) -> Path:
    """Ensure writable temp directory inside upload_dir (safe under read_only rootfs)."""
    upload_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = upload_dir / BACKUP_TMP_DIRNAME
    tmp_dir.mkdir(parents=True, exist_ok=True)
    return tmp_dir


def is_safe_flat_filename(name: str) -> bool:
    """Return True only for flat, non-hidden, non-traversal filenames."""
    if not name or name.startswith("."):
        return False
    if "/" in name or "\\" in name or ".." in name:
        return False
    if name in (".", ".."):
        return False
    return True


def _format_mtime(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(STREAM_CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def scan_upload_files(upload_dir: Path) -> Dict[str, Any]:
    """Scan upload_dir for PDFs and thumbnails, ignoring directories and dotfiles."""
    pdfs: List[Dict[str, Any]] = []
    thumbnails: List[Dict[str, Any]] = []

    if upload_dir.exists():
        for entry in upload_dir.iterdir():
            if entry.name.startswith(".") or not entry.is_file():
                continue
            ext = entry.suffix.lower()
            st = entry.stat()
            item = {
                "filename": entry.name,
                "size_bytes": st.st_size,
                "modified_at": _format_mtime(st.st_mtime),
                "_mtime": st.st_mtime,
            }
            if ext == ".pdf":
                pdfs.append(item)
            elif ext in ALLOWED_THUMBNAIL_EXTENSIONS:
                thumbnails.append(item)

    pdfs.sort(key=lambda x: x["_mtime"], reverse=True)
    thumbnails.sort(key=lambda x: x["_mtime"], reverse=True)
    for item in pdfs:
        item.pop("_mtime", None)
    for item in thumbnails:
        item.pop("_mtime", None)

    pdf_total_bytes = sum(p["size_bytes"] for p in pdfs)
    thumbnails_total_bytes = sum(t["size_bytes"] for t in thumbnails)
    return {
        "pdfs": pdfs,
        "thumbnails": thumbnails,
        "pdf_total_bytes": pdf_total_bytes,
        "thumbnails_total_bytes": thumbnails_total_bytes,
        "total_bytes": pdf_total_bytes + thumbnails_total_bytes,
    }


async def _fetch_all_docs(collection: Any) -> List[Dict[str, Any]]:
    cursor = collection.find({})
    return await cursor.to_list(length=None)


async def build_backup_zip(
    db: Any,
    upload_dir: Path,
    db_name: str,
    scope: str = "full",
) -> Tuple[Path, Dict[str, Any]]:
    """Build a backup ZIP archive in upload_dir/.backup_tmp and return (zip_path, manifest)."""
    if scope not in ("full", "database", "pdfs"):
        raise ValueError(f"Scope backup tidak valid: {scope}")

    tmp_dir = ensure_tmp_dir(upload_dir)
    fd, raw_path = tempfile.mkstemp(dir=str(tmp_dir), prefix=f"backup-{scope}-", suffix=".zip")
    os.close(fd)
    zip_path = Path(raw_path)

    manifest: Dict[str, Any] = {
        "version": BACKUP_FORMAT_VERSION,
        "app": "lms-nala",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "db_name": db_name,
        "scope": scope,
        "collections": {},
        "pdfs": [],
        "thumbnails": [],
    }

    try:
        with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            if scope in ("full", "database"):
                for col in BACKUP_COLLECTIONS:
                    docs = await _fetch_all_docs(db[col])
                    manifest["collections"][col] = len(docs)
                    payload = bson_dumps(docs, indent=2)
                    zf.writestr(f"database/{col}.json", payload.encode("utf-8"))

            if scope in ("full", "pdfs"):
                scanned = scan_upload_files(upload_dir)
                # Map PDF URL -> module/course metadata for readable manifest
                pdf_meta: Dict[str, Dict[str, str]] = {}
                try:
                    modules = await _fetch_all_docs(db["modules"])
                    courses = await _fetch_all_docs(db["courses"])
                    course_titles = {c.get("id"): c.get("title", "") for c in courses if isinstance(c, dict)}
                    for m in modules:
                        if not isinstance(m, dict):
                            continue
                        pdf_url = m.get("pdf_url") or ""
                        if pdf_url.startswith("/api/uploads/"):
                            fname = pdf_url.split("/api/uploads/", 1)[1]
                            pdf_meta[fname] = {
                                "module_title": m.get("title") or "",
                                "course_title": course_titles.get(m.get("course_id"), ""),
                            }
                except Exception:
                    pdf_meta = {}

                for item in scanned["pdfs"]:
                    fname = item["filename"]
                    fpath = upload_dir / fname
                    if not fpath.is_file():
                        continue
                    zf.write(fpath, arcname=f"pdfs/{fname}")
                    meta = pdf_meta.get(fname, {})
                    manifest["pdfs"].append(
                        {
                            "filename": fname,
                            "size_bytes": item["size_bytes"],
                            "sha256": _sha256_file(fpath),
                            "module_title": meta.get("module_title", ""),
                            "course_title": meta.get("course_title", ""),
                        }
                    )

                if scope == "full":
                    for item in scanned["thumbnails"]:
                        fname = item["filename"]
                        fpath = upload_dir / fname
                        if not fpath.is_file():
                            continue
                        zf.write(fpath, arcname=f"thumbnails/{fname}")
                        manifest["thumbnails"].append(
                            {
                                "filename": fname,
                                "size_bytes": item["size_bytes"],
                                "sha256": _sha256_file(fpath),
                            }
                        )

            zf.writestr("manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))

        return zip_path, manifest
    except Exception:
        if zip_path.exists():
            try:
                zip_path.unlink()
            except OSError:
                pass
        raise


def _validate_archive_member_path(raw_name: str) -> Tuple[str, ...]:
    if not raw_name or raw_name.startswith("/") or "\\" in raw_name:
        raise ValueError(f"Path arsip tidak aman: {raw_name}")
    posix = PurePosixPath(raw_name)
    parts = posix.parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Path traversal terdeteksi di arsip: {raw_name}")
    return parts


def validate_and_inspect_backup_zip(zip_path: Path) -> Dict[str, Any]:
    """Validate zip integrity, sizes, paths, magic bytes, and parse DB JSON collections."""
    if not zip_path.is_file() or not zipfile.is_zipfile(zip_path):
        raise ValueError("File backup bukan arsip ZIP yang valid.")

    manifest: Optional[Dict[str, Any]] = None
    collections_data: Dict[str, List[Dict[str, Any]]] = {}
    pdf_entries: List[Tuple[str, str]] = []
    thumbnail_entries: List[Tuple[str, str]] = []
    total_uncompressed = 0

    try:
        with zipfile.ZipFile(zip_path, mode="r") as zf:
            for info in zf.infolist():
                # Reject symlinks inside ZIP
                mode_bits = (info.external_attr >> 16) & 0o170000
                if mode_bits == stat.S_IFLNK:
                    raise ValueError(f"Symlink tidak diizinkan di arsip: {info.filename}")

                if info.is_dir():
                    # Still validate directory path safety
                    _validate_archive_member_path(info.filename.rstrip("/"))
                    continue

                if info.file_size < 0 or info.file_size > MAX_SINGLE_FILE_BYTES:
                    raise ValueError(
                        f"Ukuran file '{info.filename}' melebihi batas {MAX_SINGLE_FILE_BYTES // (1024 * 1024)} MB."
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_UNCOMPRESSED_TOTAL_BYTES:
                    raise ValueError(
                        f"Total ukuran hasil ekstrak melebihi batas {MAX_UNCOMPRESSED_TOTAL_BYTES // (1024 * 1024)} MB."
                    )

                parts = _validate_archive_member_path(info.filename)

                if parts == ("manifest.json",):
                    raw_manifest = zf.read(info).decode("utf-8")
                    parsed_manifest = json.loads(raw_manifest)
                    if not isinstance(parsed_manifest, dict):
                        raise ValueError("manifest.json tidak valid.")
                    manifest = parsed_manifest
                elif len(parts) == 2 and parts[0] == "database" and parts[1].endswith(".json"):
                    col_name = parts[1][:-5]
                    if col_name not in BACKUP_COLLECTIONS:
                        raise ValueError(f"Koleksi database tidak dikenali: {col_name}")
                    raw_col = zf.read(info).decode("utf-8")
                    docs = bson_loads(raw_col)
                    if not isinstance(docs, list) or not all(isinstance(d, dict) for d in docs):
                        raise ValueError(f"Format data koleksi '{col_name}' harus berupa array objek JSON.")
                    collections_data[col_name] = docs
                elif len(parts) == 2 and parts[0] == "pdfs":
                    target_name = parts[1]
                    if not is_safe_flat_filename(target_name) or Path(target_name).suffix.lower() != ".pdf":
                        raise ValueError(f"Nama file PDF tidak valid: {target_name}")
                    with zf.open(info, "r") as member_f:
                        magic = member_f.read(4)
                    if magic != b"%PDF":
                        raise ValueError(f"File '{target_name}' bukan dokumen PDF yang valid.")
                    pdf_entries.append((info.filename, target_name))
                elif len(parts) == 2 and parts[0] == "thumbnails":
                    target_name = parts[1]
                    if (
                        not is_safe_flat_filename(target_name)
                        or Path(target_name).suffix.lower() not in ALLOWED_THUMBNAIL_EXTENSIONS
                    ):
                        raise ValueError(f"Nama/ekstensi thumbnail tidak valid: {target_name}")
                    thumbnail_entries.append((info.filename, target_name))
                elif len(parts) == 2 and parts[0] == "uploads":
                    target_name = parts[1]
                    if not is_safe_flat_filename(target_name):
                        raise ValueError(f"Nama file upload tidak valid: {target_name}")
                    ext = Path(target_name).suffix.lower()
                    if ext == ".pdf":
                        with zf.open(info, "r") as member_f:
                            magic = member_f.read(4)
                        if magic != b"%PDF":
                            raise ValueError(f"File '{target_name}' bukan dokumen PDF yang valid.")
                        pdf_entries.append((info.filename, target_name))
                    elif ext in ALLOWED_THUMBNAIL_EXTENSIONS:
                        thumbnail_entries.append((info.filename, target_name))
                    else:
                        raise ValueError(f"Ekstensi file tidak didukung di uploads/: {target_name}")
                else:
                    raise ValueError(f"Struktur arsip tidak dikenal: {info.filename}")
    except zipfile.BadZipFile as exc:
        raise ValueError("File ZIP rusak atau tidak dapat dibaca.") from exc
    except UnicodeDecodeError as exc:
        raise ValueError("File JSON di dalam arsip tidak berformat UTF-8 yang valid.") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON di dalam arsip tidak valid: {exc}") from exc

    if not collections_data and not pdf_entries and not thumbnail_entries:
        raise ValueError("Arsip backup kosong: tidak berisi data database maupun file PDF/uploads.")

    return {
        "manifest": manifest or {},
        "collections_data": collections_data,
        "pdf_entries": pdf_entries,
        "thumbnail_entries": thumbnail_entries,
    }


def _extract_member_atomic(zf: zipfile.ZipFile, arcname: str, dest_dir: Path, target_name: str) -> None:
    tmp_dir = ensure_tmp_dir(dest_dir)
    fd, tmp_raw = tempfile.mkstemp(dir=str(tmp_dir), prefix="restore-", suffix=".part")
    tmp_path = Path(tmp_raw)
    try:
        with os.fdopen(fd, "wb") as out_f, zf.open(arcname, "r") as in_f:
            while True:
                chunk = in_f.read(STREAM_CHUNK_SIZE)
                if not chunk:
                    break
                out_f.write(chunk)
        os.replace(tmp_path, dest_dir / target_name)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


async def apply_backup_restore(
    db: Any,
    upload_dir: Path,
    zip_path: Path,
    restore_database: bool = True,
    restore_files: bool = True,
    mode: str = "replace",
    current_admin_doc: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Validate backup archive first, then restore selected database collections and upload files."""
    if mode not in ("replace", "merge"):
        raise ValueError(f"Mode restore tidak valid: {mode}")
    if not restore_database and not restore_files:
        raise ValueError("Pilih minimal satu target restore (Database atau File PDF/Uploads).")

    inspected = validate_and_inspect_backup_zip(zip_path)
    collections_data: Dict[str, List[Dict[str, Any]]] = inspected["collections_data"]
    pdf_entries: List[Tuple[str, str]] = inspected["pdf_entries"]
    thumbnail_entries: List[Tuple[str, str]] = inspected["thumbnail_entries"]

    if restore_database and not restore_files and not collections_data:
        raise ValueError("Arsip backup ini tidak memiliki data database untuk direstore.")
    if restore_files and not restore_database and not pdf_entries and not thumbnail_entries:
        raise ValueError("Arsip backup ini tidak memiliki file PDF atau thumbnail untuk direstore.")

    restored_collections: Dict[str, int] = {}
    restored_pdfs: List[str] = []
    restored_thumbnails: List[str] = []
    warnings: List[str] = []

    if restore_database and collections_data:
        for col in BACKUP_COLLECTIONS:
            if col not in collections_data:
                continue
            docs = collections_data[col]
            if mode == "replace":
                await db[col].delete_many({})
                if docs:
                    await db[col].insert_many([dict(d) for d in docs])
                restored_collections[col] = len(docs)
            else:
                count = 0
                for raw_doc in docs:
                    doc = dict(raw_doc)
                    doc_no_id = {k: v for k, v in doc.items() if k != "_id"}
                    if "id" in doc and doc["id"] is not None:
                        await db[col].update_one(
                            {"id": doc["id"]},
                            {"$set": doc_no_id},
                            upsert=True,
                        )
                    elif "_id" in doc and doc["_id"] is not None:
                        await db[col].update_one(
                            {"_id": doc["_id"]},
                            {"$set": doc_no_id},
                            upsert=True,
                        )
                    else:
                        await db[col].insert_one(doc)
                    count += 1
                restored_collections[col] = count

        # Protect against accidental admin lockout when replacing users collection
        if mode == "replace" and "users" in collections_data and current_admin_doc is not None:
            admin_count = await db.users.count_documents({"role": "admin"})
            if admin_count == 0:
                admin_copy = dict(current_admin_doc)
                await db.users.insert_one(admin_copy)
                warnings.append(
                    "Backup users tidak memiliki akun admin; akun admin saat ini dipertahankan agar tidak terkunci."
                )

    if restore_files and (pdf_entries or thumbnail_entries):
        upload_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, mode="r") as zf:
            for arcname, target_name in pdf_entries:
                _extract_member_atomic(zf, arcname, upload_dir, target_name)
                restored_pdfs.append(target_name)
            for arcname, target_name in thumbnail_entries:
                _extract_member_atomic(zf, arcname, upload_dir, target_name)
                restored_thumbnails.append(target_name)

    return {
        "status": "ok",
        "mode": mode,
        "restored_collections": restored_collections,
        "total_documents_restored": sum(restored_collections.values()),
        "restored_pdfs": restored_pdfs,
        "restored_thumbnails": restored_thumbnails,
        "warnings": warnings,
    }
