import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

MODES = {"fallback", "both", "brave", "lightpanda"}
SOURCES = {"lightpanda", "brave"}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def lease_expiration(seconds=1800):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


class SQLiteStore:
    def __init__(self, path):
        self.path = Path(path)
        self.on_change = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _changed(self):
        if self.on_change is not None:
            self.on_change()

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self):
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS articles (
                    url TEXT PRIMARY KEY,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    last_error TEXT,
                    lease_token TEXT,
                    lease_expires_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS extractions (
                    url TEXT NOT NULL REFERENCES articles(url) ON DELETE CASCADE,
                    source TEXT NOT NULL CHECK(source IN ('lightpanda','brave')),
                    news_article_json TEXT NOT NULL,
                    trafilatura_json TEXT NOT NULL,
                    newspaper_json TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (url, source)
                );
                CREATE INDEX IF NOT EXISTS idx_articles_status ON articles(status, created_at);
            """)
            fields = {row[1] for row in connection.execute("PRAGMA table_info(extractions)")}
            if "nlp_json" not in fields:
                connection.execute("ALTER TABLE extractions ADD COLUMN nlp_json TEXT NOT NULL DEFAULT '{}'")

    def upsert_urls(self, urls, mode="fallback", retry=False):
        if mode not in MODES:
            raise ValueError("Modo no válido.")
        accepted = 0
        existing = 0
        now = utc_now()
        initial_status = "waiting_brave" if mode == "brave" else "pending_lightpanda"
        with self.connection() as connection:
            for url in dict.fromkeys(urls):
                record = connection.execute(
                    "SELECT status FROM articles WHERE url=?", (url,)
                ).fetchone()
                if record and not retry:
                    existing += 1
                    continue
                if record and retry:
                    connection.execute("DELETE FROM extractions WHERE url=?", (url,))
                    connection.execute("""
                        UPDATE articles SET status=?, mode=?, updated_at=?,
                            last_error=NULL, lease_token=NULL, lease_expires_at=NULL
                        WHERE url=?
                    """, (initial_status, mode, now, url))
                else:
                    connection.execute("""
                        INSERT INTO articles(url, mode, status, created_at, updated_at)
                        VALUES(?, ?, ?, ?, ?)
                    """, (url, mode, initial_status, now, now))
                accepted += 1
        if accepted:
            self._changed()
        return {"accepted": accepted, "existing": existing}

    def ensure_article(self, url, mode="fallback"):
        now = utc_now()
        with self.connection() as connection:
            connection.execute("""
                INSERT OR IGNORE INTO articles(url, mode, status, created_at, updated_at)
                VALUES (?, ?, 'completed', ?, ?)
            """, (url, mode, now, now))

    def claim_lightpanda(self):
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("""
                SELECT url, mode FROM articles
                WHERE status='pending_lightpanda'
                ORDER BY created_at, rowid LIMIT 1
            """).fetchone()
            if row:
                connection.execute("""
                    UPDATE articles SET status='running_lightpanda', updated_at=? WHERE url=?
                """, (utc_now(), row["url"]))
            job = dict(row) if row else None
        if job:
            self._changed()
        return job

    def claim_brave(self):
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("""
                SELECT url, mode FROM articles
                WHERE status='waiting_brave'
                   OR (status='running_brave' AND lease_expires_at < ?)
                ORDER BY created_at, rowid LIMIT 1
            """, (utc_now(),)).fetchone()
            if row is None:
                return None
            token = uuid.uuid4().hex
            connection.execute("""
                UPDATE articles SET status='running_brave', lease_token=?,
                    lease_expires_at=?, updated_at=? WHERE url=?
            """, (token, lease_expiration(), utc_now(), row["url"]))
            job = {"url": row["url"], "leaseToken": token}
        self._changed()
        return job

    def validate_brave_claim(self, url, token):
        with self.connection() as connection:
            record = connection.execute("""
                SELECT 1 FROM articles WHERE url=? AND status='running_brave'
                    AND lease_token=? AND lease_expires_at>=?
            """, (url, token, utc_now())).fetchone()
            return record is not None

    def release_brave(self, url, token):
        with self.connection() as connection:
            cursor = connection.execute("""
                UPDATE articles SET status='waiting_brave', lease_token=NULL,
                    lease_expires_at=NULL, updated_at=?
                WHERE url=? AND lease_token=? AND status='running_brave'
            """, (utc_now(), url, token))
        if cursor.rowcount:
            self._changed()

    def save_extraction(self, url, source, data, claimed_token=None):
        if source not in SOURCES:
            raise ValueError("Fuente desconocida.")
        self.ensure_article(url, "brave" if source == "brave" else "lightpanda")
        now = utc_now()
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT status, mode, lease_token FROM articles WHERE url=?", (url,)).fetchone()
            if claimed_token and (row["status"] != "running_brave" or row["lease_token"] != claimed_token):
                raise ValueError("El trabajo de Brave ya no está asignado a esta extensión.")
            connection.execute("""
                INSERT INTO extractions(
                    url, source, news_article_json, trafilatura_json,
                    newspaper_json, metadata_json, nlp_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url, source) DO UPDATE SET
                    news_article_json=excluded.news_article_json,
                    trafilatura_json=excluded.trafilatura_json,
                    newspaper_json=excluded.newspaper_json,
                    metadata_json=excluded.metadata_json,
                    nlp_json=excluded.nlp_json,
                    created_at=excluded.created_at
            """, (
                url, source,
                json.dumps(data.get("newsArticle", {}), ensure_ascii=False),
                json.dumps(data.get("trafilatura", {}), ensure_ascii=False),
                json.dumps(data.get("newspaper", {}), ensure_ascii=False),
                json.dumps(data.get("pageMetadata", {}), ensure_ascii=False),
                json.dumps(data.get("nlp", {}), ensure_ascii=False),
                now,
            ))
            next_status = "waiting_brave" if source == "lightpanda" and row["mode"] == "both" else "completed"
            connection.execute("""
                UPDATE articles SET status=?, updated_at=?, last_error=NULL,
                    lease_token=NULL, lease_expires_at=NULL WHERE url=?
            """, (next_status, now, url))
        self._changed()

    def update_nlp(self, url, source, enrichment):
        if source not in SOURCES:
            raise ValueError("Fuente desconocida.")
        with self.connection() as connection:
            cursor = connection.execute("""
                UPDATE extractions SET nlp_json=? WHERE url=? AND source=?
            """, (json.dumps(enrichment, ensure_ascii=False), url, source))
        if cursor.rowcount:
            self._changed()
        return bool(cursor.rowcount)

    def record_failure(self, url, source, error, claimed_token=None):
        if source not in SOURCES:
            raise ValueError("Fuente desconocida.")
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT mode, status, lease_token FROM articles WHERE url=?", (url,)).fetchone()
            if row is None:
                raise ValueError("La URL no existe en la cola.")
            if claimed_token and (row["status"] != "running_brave" or row["lease_token"] != claimed_token):
                raise ValueError("El trabajo de Brave ya no está asignado a esta extensión.")
            if source == "lightpanda":
                status = "failed" if row["mode"] == "lightpanda" else "waiting_brave"
            else:
                stored = connection.execute("""
                    SELECT 1 FROM extractions WHERE url=? AND source='lightpanda'
                """, (url,)).fetchone()
                status = "partial" if stored else "failed"
            connection.execute("""
                UPDATE articles SET status=?, last_error=?, updated_at=?,
                    lease_token=NULL, lease_expires_at=NULL WHERE url=?
            """, (status, f"{source}: {str(error)[:1000]}", utc_now(), url))
        self._changed()

    def recover_interrupted(self):
        with self.connection() as connection:
            connection.execute("""
                UPDATE articles SET status='pending_lightpanda', lease_token=NULL,
                    lease_expires_at=NULL WHERE status='running_lightpanda'
            """)
            connection.execute("""
                UPDATE articles SET status='waiting_brave', lease_token=NULL,
                    lease_expires_at=NULL WHERE status='running_brave'
            """)

    def list_articles(self, limit=50, offset=0, status=None):
        with self.connection() as connection:
            where = "WHERE a.status=?" if status else ""
            params = (status,) if status else ()
            rows = connection.execute(f"""
                SELECT a.url, a.mode, a.status, a.last_error, a.created_at, a.updated_at,
                    MAX(CASE WHEN e.source='lightpanda' THEN 1 ELSE 0 END) as has_lightpanda,
                    MAX(CASE WHEN e.source='brave' THEN 1 ELSE 0 END) as has_brave
                FROM articles a LEFT JOIN extractions e ON e.url=a.url
                {where} GROUP BY a.url
                ORDER BY a.created_at DESC, a.rowid DESC LIMIT ? OFFSET ?
            """, (*params, limit, offset)).fetchall()
            count = connection.execute(f"SELECT COUNT(*) FROM articles a {where}", params).fetchone()[0]
        return {"total": count, "items": [dict(row) for row in rows]}

    def queue_snapshot(self, limit=100):
        statuses = (
            "pending_lightpanda", "running_lightpanda", "waiting_brave",
            "running_brave", "completed", "partial", "failed",
        )
        with self.connection() as connection:
            counts = {status: 0 for status in statuses}
            for row in connection.execute("SELECT status, COUNT(*) AS quantity FROM articles GROUP BY status"):
                counts[row["status"]] = row["quantity"]
            rows = connection.execute("""
                SELECT a.url, a.mode, a.status, a.last_error, a.updated_at,
                    MAX(CASE WHEN e.source='lightpanda' THEN 1 ELSE 0 END) AS has_lightpanda,
                    MAX(CASE WHEN e.source='brave' THEN 1 ELSE 0 END) AS has_brave
                FROM articles a LEFT JOIN extractions e ON e.url=a.url
                GROUP BY a.url
                ORDER BY CASE a.status
                    WHEN 'running_lightpanda' THEN 0
                    WHEN 'running_brave' THEN 1
                    WHEN 'waiting_brave' THEN 2
                    WHEN 'pending_lightpanda' THEN 3
                    ELSE 4 END,
                    CASE WHEN a.status IN ('pending_lightpanda', 'waiting_brave') THEN a.created_at END ASC,
                    a.updated_at DESC, a.rowid DESC
                LIMIT ?
            """, (limit,)).fetchall()
        total = sum(counts.values())
        completed = sum(counts[status] for status in ("completed", "partial", "failed"))
        active = counts["running_lightpanda"] + counts["running_brave"]
        waiting = counts["pending_lightpanda"] + counts["waiting_brave"]
        return {
            "total": total,
            "completed": completed,
            "active": active,
            "waiting": waiting,
            "progress": round(completed / total * 100) if total else 0,
            "counts": counts,
            "items": [dict(row) for row in rows],
        }

    def get_article(self, url):
        with self.connection() as connection:
            article = connection.execute("SELECT * FROM articles WHERE url=?", (url,)).fetchone()
            if article is None:
                return None
            rows = connection.execute("SELECT * FROM extractions WHERE url=?", (url,)).fetchall()
        sources = {
            row["source"]: {
                "newsArticle": json.loads(row["news_article_json"]),
                "trafilatura": json.loads(row["trafilatura_json"]),
                "newspaper": json.loads(row["newspaper_json"]),
                "pageMetadata": json.loads(row["metadata_json"]),
                "nlp": json.loads(row["nlp_json"]),
                "extractedAt": row["created_at"],
            }
            for row in rows
        }
        visible_article = {key: value for key, value in dict(article).items() if key not in {"lease_token", "lease_expires_at"}}
        from .enrichment import merge_enrichment
        return {**visible_article, "sources": sources, "mergedNlp": merge_enrichment(sources)}
