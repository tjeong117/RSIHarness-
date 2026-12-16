"""BIRD Mini-Dev SQLite with the published execution comparison."""

import json
import shutil
import sqlite3
import time
from contextlib import closing
from functools import cache
from zipfile import ZipFile
from pydantic import BaseModel, Field
from . import ROOT, asset, functions

DATA = ROOT / ".bird"


@cache
def dataset():
    questions = asset(
        DATA / "mini_dev_sqlite.jsonl",
        "https://huggingface.co/datasets/birdsql/bird_mini_dev/resolve/5b256b5a9c17478f06ed6912612e9a14d17065c8/data/mini_dev_sqlite.jsonl",
        "926af2a0d1b47e5d0d15a7aa8a34d4721007f4550a881555b6a89496b54a2606",
    )
    judge = asset(
        DATA / "evaluation_ex.py",
        "https://api.github.com/repos/bird-bench/mini_dev/git/blobs/45cc3bb8cb6edf039e6a8a2897b7b5f06aa23970",
        "da1bbcd4530be83692d7c650c814ea9704bb710d0c953eb75d02ccb38233cf89",
    )
    archive = asset(
        DATA / "minidev.zip",
        "https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip",
        "cc48ba16838204e4e214512030cb572eeb5f7bcdd999bae4b9b6ff12ec13b92f",
    )
    return (
        {
            str(r["question_id"]): r
            for r in map(json.loads, questions.read_bytes().splitlines())
        },
        functions(judge, "calculate_ex")["calculate_ex"],
        archive,
    )


@cache
def database(name):
    rel = f"dev_databases/{name}/{name}.sqlite"
    path = DATA / rel
    with ZipFile(dataset()[2]) as z:
        member = z.getinfo(f"minidev/MINIDEV/{rel}")
        if not path.exists() or path.stat().st_size != member.file_size:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".partial")
            with z.open(member) as src, temp.open("wb") as dest:
                shutil.copyfileobj(src, dest)
            temp.replace(path)
    return path


def query(path, sql, limit, timeout):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8_000_000)
        allowed = {
            sqlite3.SQLITE_SELECT,
            sqlite3.SQLITE_READ,
            sqlite3.SQLITE_FUNCTION,
            sqlite3.SQLITE_RECURSIVE,
        }
        db.set_authorizer(
            lambda op, _, func, *rest: (
                sqlite3.SQLITE_OK
                if op in allowed and func != "load_extension"
                else sqlite3.SQLITE_DENY
            )
        )
        deadline = time.monotonic() + timeout
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
        cur = db.execute(sql)
        return [c[0] for c in cur.description], cur.fetchmany(limit + 1)


@cache
def reference(key):
    row = dataset()[0][key]
    cols, rows = query(database(row["db_id"]), row["SQL"], 100000, 30)
    if len(rows) > 100000:
        raise ValueError("Reference too large")
    return len(cols), rows


class SQL(BaseModel):
    sql: str = Field(min_length=1, max_length=12000)


class Bird:
    prompt = "Translate the question and evidence into one SQLite query. Inspect the schema with describe_schema and use run_sql as needed. Submit the final SQL."
    output = SQL

    def __init__(self, case):
        self.key = str(case)
        records, self.compare, _ = dataset()
        row = records[self.key]
        self.path = database(row["db_id"])
        self.turns = [
            f"Question: {row['question']}\nEvidence: {row['evidence'] or '(none)'}"
        ]

    def public(self, n):
        return {"question": self.turns[n]}

    def tools(self):
        def run_sql(sql: str) -> str:
            """Run a read-only SQLite query, returning at most 30 rows."""
            try:
                cols, rows = query(self.path, sql, 30, 6)
                data = json.dumps(
                    dict(columns=cols, rows=rows[:30], more=len(rows) > 30), default=str
                )
                return data if len(data) <= 6000 else data[:6000] + " [truncated]"
            except (sqlite3.Error, ValueError, OverflowError) as exc:
                return f"SQL error: {exc}"[:350]

        def describe_schema() -> str:
            """List the SQL definitions of tables and views."""
            return run_sql(
                "SELECT name,sql FROM sqlite_schema WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )

        return [describe_schema, run_sql]

    def grade(self, n, answer):
        width, expected = reference(self.key)
        try:
            cols, rows = query(self.path, answer.sql, 100000, 30)
        except (sqlite3.Error, ValueError, OverflowError):
            return "invalid or timed out SQL"
        if len(rows) > 100000:
            return "too many rows"
        if self.compare(rows, expected):
            return ""
        if width != len(cols):
            return "column count"
        return (
            "distinct row count"
            if len(set(rows)) != len(set(expected))
            else "different values"
        )
