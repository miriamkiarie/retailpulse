from conftest import write_long, write_m5_zip


def ledger(con):
    return con.execute("SELECT status, kind, reason FROM ops_file_ledger").fetchall()


def test_long_csv_accepted_and_file_kept_read_only(env):
    root, con, ing = env
    write_long(root / "data/inbox/a.csv", [("2024-01-01", "S1", "I1", 3), ("2024-01-02", "S1", "I1", 4)])
    [r] = ing.run_once()
    assert (r.status, r.kind, r.rows) == ("accepted", "long_csv", 2)
    assert con.execute("SELECT sum(units) FROM fact_sales").fetchone()[0] == 7
    assert len(list((root / "data/accepted").glob("*_a.csv"))) == 1


def test_same_content_renamed_is_skipped_not_reloaded(env):
    root, con, ing = env
    rows = [("2024-01-01", "S1", "I1", 3)]
    write_long(root / "data/inbox/a.csv", rows)
    ing.run_once()
    write_long(root / "data/inbox/a_copy.csv", rows)
    [r] = ing.run_once()
    assert r.status == "duplicate"
    assert con.execute("SELECT count(*) FROM fact_sales").fetchone()[0] == 1
    assert list((root / "data/accepted/duplicates").iterdir())  # kept, not deleted


def test_overlap_with_same_values_is_fine_but_changed_values_are_quarantined(env):
    root, con, ing = env
    write_long(root / "data/inbox/a.csv", [("2024-01-01", "S1", "I1", 3)])
    ing.run_once()
    write_long(root / "data/inbox/b.csv", [("2024-01-01", "S1", "I1", 3), ("2024-01-02", "S1", "I1", 1)])
    assert ing.run_once()[0].status == "accepted"
    write_long(root / "data/inbox/c.csv", [("2024-01-02", "S1", "I1", 99)])
    [r] = ing.run_once()
    assert r.status == "quarantined" and "different units" in r.reason
    assert con.execute("SELECT units FROM fact_sales WHERE date = '2024-01-02'").fetchone()[0] == 1
    assert (root / "data/quarantine/c.csv.reason.txt").exists()


def test_gap_after_stored_history_is_quarantined(env):
    root, con, ing = env
    write_long(root / "data/inbox/a.csv", [("2024-01-01", "S1", "I1", 3)])
    ing.run_once()
    write_long(root / "data/inbox/b.csv", [("2024-01-05", "S1", "I1", 3)])
    [r] = ing.run_once()
    assert r.status == "quarantined" and "gap" in r.reason


def test_negative_units_and_duplicates_inside_file_are_rejected_whole(env):
    root, con, ing = env
    write_long(root / "data/inbox/neg.csv", [("2024-01-01", "S1", "I1", -1), ("2024-01-02", "S1", "I1", 2)])
    write_long(root / "data/inbox/dup.csv", [("2024-01-01", "S1", "I2", 1), ("2024-01-01", "S1", "I2", 1)])
    res = {r.file: r for r in ing.run_once()}
    assert res["neg.csv"].status == "quarantined" and "negative" in res["neg.csv"].reason
    assert res["dup.csv"].status == "quarantined" and "more than once" in res["dup.csv"].reason
    assert con.execute("SELECT count(*) FROM fact_sales").fetchone()[0] == 0  # nothing half-loaded


def test_unknown_format_and_bad_extension_are_quarantined(env):
    root, con, ing = env
    from conftest import age

    p = root / "data/inbox/x.csv"
    p.write_text("a,b\n1,2\n", encoding="utf-8")
    age(p)
    q = root / "data/inbox/x.xlsx"
    q.write_bytes(b"PK")
    age(q)
    res = {r.file: r for r in ing.run_once()}
    assert "not recognised" in res["x.csv"].reason
    assert "not allowed" in res["x.xlsx"].reason


def test_file_still_being_copied_waits(env):
    root, con, ing = env
    p = root / "data/inbox/new.csv"
    p.write_text("date,store_id,item_id,units\n2024-01-01,S1,I1,1\n", encoding="utf-8")  # mtime = now
    [r] = ing.run_once()
    assert r.status == "waiting" and p.exists()


def test_m5_zip_loads_only_configured_store_and_department_subset(env):
    root, con, ing = env
    write_m5_zip(root / "data/inbox/m5.zip")
    [r] = ing.run_once()
    assert r.status == "accepted" and r.kind == "m5_zip"
    got = con.execute("SELECT item_id, sum(units) FROM fact_sales GROUP BY 1 ORDER BY 1").fetchall()
    assert got == [("A", 6), ("B", 5)]  # max_items=2 keeps A and B; C cut; TX_1 excluded
    assert con.execute("SELECT min(date), max(date) FROM fact_sales").fetchone()[0].isoformat() == "2011-01-29"
    assert con.execute("SELECT price FROM fact_sales WHERE item_id='A' LIMIT 1").fetchone()[0] == 1.5
