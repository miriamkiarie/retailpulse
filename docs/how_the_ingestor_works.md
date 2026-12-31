# How the ingestor works (the same in all three projects)

Think of a hospital reception desk. Every visitor is checked in, written in the register, sent to
the right ward, or turned away with a note saying why. Nobody is lost and nobody is let in twice.

Each file dropped into `data/inbox/` goes through these steps, in `ingest_core.py`:

1. **Is it finished?** A file still being copied keeps changing. The ingestor waits until it has not changed for a few seconds (`is_stable`).
2. **Fingerprint.** It computes a SHA-256 hash: a short code that changes if even one byte changes. Two identical files have the same fingerprint.
3. **Seen before?** If the fingerprint is already in the ledger, the file is a duplicate and goes to `accepted/duplicates/`. It is never loaded twice.
4. **Basic checks.** Allowed extension, not empty, not too big.
5. **What kind of file is it?** Each detector reads only the first line (the header) and says yes or no. No detector says yes: quarantined.
6. **Load all or nothing.** The load runs inside one database transaction. If any check fails halfway, everything is undone (rollback), so the warehouse never holds half a file.
7. **File it away.** Accepted files move to `accepted/` with the fingerprint in the name and are made read-only. Refused files move to `quarantine/` with a `.reason.txt` written in plain words.
8. **Write it down.** Every decision is a row in the `ops_file_ledger` table. The Data health tab shows it.

Words: *idempotent* means running it twice gives the same result as once. *Quarantine* means set aside, not deleted. *Transaction* means a group of changes that all happen or none do.
