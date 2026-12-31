"""File ingestor: the front door for every data file.

What it does to each file dropped in data/inbox, in order:
1. Waits until the file has stopped changing (so half-copied files are never read).
2. Fingerprints it with SHA-256 (so a repeat or a renamed copy is skipped).
3. Rejects files that are too big or have an unknown extension.
4. Asks each format detector whether it recognises the file.
5. Lets the matching detector validate and load it into the warehouse,
   inside one database transaction (all of it lands, or none of it).
6. Moves the file to data/accepted/<sha>.<ext> (read-only) or to
   data/quarantine/ with a <name>.reason.txt that says why.
Every decision is written to the ops_file_ledger table.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb


class RejectFile(Exception):
    """Raised by a detector when a file breaks a rule. The message is the reason shown to people."""


@dataclass
class Detector:
    """A file format the ingestor knows. `matches` must be cheap (header only)."""

    name: str
    matches: Callable[[Path], bool]
    load: Callable[[Path, duckdb.DuckDBPyConnection, str], int]  # returns rows loaded


@dataclass
class Result:
    file: str
    sha256: str
    status: str  # accepted | duplicate | quarantined | waiting
    kind: str = ""
    rows: int = 0
    reason: str = ""


LEDGER_SQL = """
CREATE TABLE IF NOT EXISTS ops_file_ledger (
    sha256 VARCHAR PRIMARY KEY,
    file_name VARCHAR,
    size_bytes BIGINT,
    received_at TIMESTAMP,
    status VARCHAR,
    kind VARCHAR,
    rows_loaded BIGINT,
    reason VARCHAR
)
"""


def sha256_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def is_stable(path: Path, min_age_s: float) -> bool:
    """A file is stable when it was last modified at least min_age_s seconds ago."""
    return (time.time() - path.stat().st_mtime) >= min_age_s


class Ingestor:
    def __init__(
        self,
        root: Path,
        con: duckdb.DuckDBPyConnection,
        detectors: Iterable[Detector],
        allowed_ext: tuple[str, ...] = (".csv", ".tsv", ".txt", ".zip"),
        max_bytes: int = 400 * 1024 * 1024,
        min_age_s: float = 5.0,
    ) -> None:
        self.inbox = root / "data" / "inbox"
        self.accepted = root / "data" / "accepted"
        self.quarantine = root / "data" / "quarantine"
        for d in (self.inbox, self.accepted, self.quarantine):
            d.mkdir(parents=True, exist_ok=True)
        self.con = con
        self.detectors = list(detectors)
        self.allowed_ext = allowed_ext
        self.max_bytes = max_bytes
        self.min_age_s = min_age_s
        self.con.execute(LEDGER_SQL)

    # ---- one pass over the inbox -------------------------------------------------
    def run_once(self) -> list[Result]:
        results = []
        for path in sorted(p for p in self.inbox.iterdir() if p.is_file()):
            if path.name.startswith((".", "~$")):
                continue
            results.append(self._handle(path))
        return results

    def watch(self, every_s: float = 10.0, rounds: int | None = None) -> None:
        n = 0
        while rounds is None or n < rounds:
            for r in self.run_once():
                if r.status != "waiting":
                    print(f"{r.status:11s} {r.kind or '-':14s} rows={r.rows:<9d} {r.file}  {r.reason}")
            n += 1
            time.sleep(every_s)

    # ---- one file ------------------------------------------------------------------
    def _handle(self, path: Path) -> Result:
        if not is_stable(path, self.min_age_s):
            return Result(path.name, "", "waiting", reason="still being copied")
        sha = sha256_of(path)
        seen = self.con.execute("SELECT status FROM ops_file_ledger WHERE sha256 = ?", [sha]).fetchone()
        if seen and seen[0] == "accepted":
            dup_dir = self.accepted / "duplicates"
            dup_dir.mkdir(exist_ok=True)
            shutil.move(str(path), dup_dir / f"{int(time.time())}_{path.name}")  # kept, never deleted
            return Result(path.name, sha, "duplicate", reason="same content already loaded")
        size = path.stat().st_size
        try:
            if path.suffix.lower() not in self.allowed_ext:
                raise RejectFile(f"extension {path.suffix} not allowed; expected one of {self.allowed_ext}")
            if size > self.max_bytes:
                raise RejectFile(f"file is {size:,} bytes, over the {self.max_bytes:,} byte limit")
            if size == 0:
                raise RejectFile("file is empty")
            detector = next((d for d in self.detectors if d.matches(path)), None)
            if detector is None:
                raise RejectFile("format not recognised from its header; see README 'Accepted formats'")
            self.con.execute("BEGIN TRANSACTION")
            try:
                rows = detector.load(path, self.con, sha)
                self._ledger(sha, path.name, size, "accepted", detector.name, rows, "")
                self.con.execute("COMMIT")
            except Exception:
                self.con.execute("ROLLBACK")
                raise
        except RejectFile as e:
            return self._quarantine(path, sha, size, str(e))
        except Exception as e:  # unexpected parse errors are quarantined too, never half-loaded
            return self._quarantine(path, sha, size, f"could not read file: {type(e).__name__}: {e}")
        target = self.accepted / f"{sha[:16]}_{path.name}"
        shutil.move(str(path), target)
        os.chmod(target, stat.S_IREAD)
        return Result(path.name, sha, "accepted", detector.name, rows)

    def _quarantine(self, path: Path, sha: str, size: int, reason: str) -> Result:
        target = self.quarantine / path.name
        if target.exists():
            target = self.quarantine / f"{sha[:8]}_{path.name}"
        shutil.move(str(path), target)
        target.with_name(target.name + ".reason.txt").write_text(reason + "\n", encoding="utf-8")
        self._ledger(sha, path.name, size, "quarantined", "", 0, reason)
        return Result(path.name, sha, "quarantined", reason=reason)

    def _ledger(self, sha, name, size, status, kind, rows, reason) -> None:
        self.con.execute("DELETE FROM ops_file_ledger WHERE sha256 = ?", [sha])
        self.con.execute(
            "INSERT INTO ops_file_ledger VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [sha, name, size, datetime.now(UTC).replace(tzinfo=None), status, kind, rows, reason],
        )


def read_header(path: Path, n_bytes: int = 4096) -> str:
    """First line of a text file, lower-cased, BOM removed. Used by detectors."""
    with path.open("rb") as f:
        raw = f.read(n_bytes)
    text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    return text.splitlines()[0].strip().lower() if text else ""
