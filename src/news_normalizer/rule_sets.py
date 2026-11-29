import json
import uuid

from .storage import utc_now


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def decode(value, default):
    try:
        return json.loads(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def initial_rule_sets():
    from .catalog import built_in_catalog
    return built_in_catalog()


def initialize_rule_sets(store):
    with store.connection() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS graph_rule_sets (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
                rules_json TEXT NOT NULL, pass_threshold REAL NOT NULL,
                weight REAL NOT NULL, combine_mode TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS graph_bank_preferences (
                bank_id TEXT PRIMARY KEY, changed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS graph_node_rule_sets (
                node_id TEXT NOT NULL, rule_set_id TEXT NOT NULL,
                rules_json TEXT NOT NULL, pass_threshold REAL NOT NULL,
                weight REAL NOT NULL, combine_mode TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(node_id, rule_set_id)
            );
        """)
        bank_columns = {row[1] for row in connection.execute("PRAGMA table_info(graph_rule_sets)")}
        for name, definition in {
            "category": "TEXT NOT NULL DEFAULT 'Personalizadas'",
            "tags_json": "TEXT NOT NULL DEFAULT '[]'",
            "auto_articles": "INTEGER NOT NULL DEFAULT 0",
        }.items():
            if name not in bank_columns:
                connection.execute(f"ALTER TABLE graph_rule_sets ADD COLUMN {name} {definition}")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(graph_links)")}
        for name, definition in {
            "rules_json": "TEXT NOT NULL DEFAULT '[]'",
            "rule_results_json": "TEXT NOT NULL DEFAULT '[]'",
            "rule_set_id": "TEXT",
            "combine_mode": "TEXT NOT NULL DEFAULT 'weighted'",
        }.items():
            if name not in columns:
                connection.execute(f"ALTER TABLE graph_links ADD COLUMN {name} {definition}")
        now = utc_now()
        for item in initial_rule_sets():
            connection.execute("""
                INSERT OR IGNORE INTO graph_rule_sets
                (id,name,description,rules_json,pass_threshold,weight,combine_mode,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (item["id"], item["name"], item["description"], encode(item["rules"]),
                  item["passThreshold"], item["weight"], item["mode"], now, now))
            connection.execute("""
                UPDATE graph_rule_sets SET category=?, tags_json=?
                WHERE id=? AND category='Personalizadas' AND tags_json='[]'
            """, (item["category"], encode(item["tags"]), item["id"]))
            connection.execute("""
                UPDATE graph_rule_sets SET auto_articles=? WHERE id=? AND auto_articles=0
                AND NOT EXISTS(SELECT 1 FROM graph_bank_preferences WHERE bank_id=?)
            """, (int(item["autoAssignArticles"]), item["id"], item["id"]))


def public_rule_set(row):
    return {
        "id": row["id"], "name": row["name"], "description": row["description"],
        "rules": decode(row["rules_json"], []), "passThreshold": row["pass_threshold"],
        "weight": row["weight"], "mode": row["combine_mode"],
        "category": row["category"], "tags": decode(row["tags_json"], []),
        "autoAssignArticles": bool(row["auto_articles"]),
    }


def list_rule_sets(store):
    with store.connection() as connection:
        rows = connection.execute("SELECT * FROM graph_rule_sets ORDER BY created_at, name").fetchall()
    return [public_rule_set(row) for row in rows]


def put_rule_set(store, payload, identifier=None):
    identifier = identifier or f"bank:{uuid.uuid4().hex}"
    now = utc_now()
    with store.connection() as connection:
        connection.execute("""
            INSERT INTO graph_rule_sets(id,name,description,rules_json,pass_threshold,weight,combine_mode,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,description=excluded.description,
                rules_json=excluded.rules_json,pass_threshold=excluded.pass_threshold,
                weight=excluded.weight,combine_mode=excluded.combine_mode,updated_at=excluded.updated_at
        """, (identifier, payload.name, payload.description, encode([r.model_dump() for r in payload.rules]),
              payload.passThreshold, payload.weight, payload.mode, now, now))
        connection.execute("""
            UPDATE graph_rule_sets SET category=?, tags_json=?, auto_articles=? WHERE id=?
        """, (payload.category, encode(payload.tags), int(payload.autoAssignArticles), identifier))
        connection.execute("INSERT OR REPLACE INTO graph_bank_preferences(bank_id,changed_at) VALUES(?,?)", (identifier, now))
    store._changed()
    return {"id": identifier}


def delete_rule_set(store, identifier):
    if identifier in {item["id"] for item in initial_rule_sets()}:
        return False
    with store.connection() as connection:
        deleted = connection.execute("DELETE FROM graph_rule_sets WHERE id=?", (identifier,)).rowcount
    if deleted:
        store._changed()
    return bool(deleted)


def list_node_rule_sets(store):
    with store.connection() as connection:
        rows = connection.execute("""
            SELECT n.*, b.name, b.description FROM graph_node_rule_sets n
            LEFT JOIN graph_rule_sets b ON b.id=n.rule_set_id ORDER BY n.updated_at
        """).fetchall()
    grouped = {}
    for row in rows:
        grouped.setdefault(row["node_id"], []).append({
            "id": row["rule_set_id"], "name": row["name"] or "Plantilla personalizada",
            "description": row["description"] or "", "rules": decode(row["rules_json"], []),
            "passThreshold": row["pass_threshold"], "weight": row["weight"], "mode": row["combine_mode"],
        })
    return grouped


def attach_rule_set(store, node_id, payload, identifier):
    with store.connection() as connection:
        connection.execute("""
            INSERT INTO graph_node_rule_sets
                (node_id,rule_set_id,rules_json,pass_threshold,weight,combine_mode,updated_at)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(node_id,rule_set_id) DO UPDATE SET rules_json=excluded.rules_json,
                pass_threshold=excluded.pass_threshold,weight=excluded.weight,
                combine_mode=excluded.combine_mode,updated_at=excluded.updated_at
        """, (node_id, identifier, encode([rule.model_dump() for rule in payload.rules]),
              payload.passThreshold, payload.weight, payload.mode, utc_now()))
    store._changed()
    return {"ok": True}


def detach_rule_set(store, node_id, identifier):
    with store.connection() as connection:
        count = connection.execute("DELETE FROM graph_node_rule_sets WHERE node_id=? AND rule_set_id=?",
                                   (node_id, identifier)).rowcount
    if count:
        store._changed()
    return bool(count)


def create_rule_relation(store, source, target, payload):
    from .graph_storage import create_question
    relation = create_question(store, source, target, "rule_set", payload.name, payload.passThreshold,
                               answer_type="bundle", influence=payload.weight)
    with store.connection() as connection:
        connection.execute("""
            UPDATE graph_links SET rules_json=?, rule_set_id=?, combine_mode=? WHERE id=?
        """, (encode([rule.model_dump() for rule in payload.rules]), payload.ruleSetId,
              payload.mode, relation["id"]))
    store._changed()
    return relation


def update_rule_relation(store, identifier, payload):
    with store.connection() as connection:
        count = connection.execute("""
            UPDATE graph_links SET question=?, threshold=?, influence=?, rules_json=?,
                rule_results_json='[]', rule_set_id=?, combine_mode=?,
                score=NULL, decision=NULL, status='unreviewed', reviewed=0,
                evidence='', chosen_label=NULL, probabilities_json='{}',
                model_answer_json='{}', evaluated_at=NULL, updated_at=?
            WHERE id=? AND answer_type='bundle'
        """, (payload.name, payload.passThreshold, payload.weight,
              encode([rule.model_dump() for rule in payload.rules]), payload.ruleSetId,
              payload.mode, utc_now(), identifier)).rowcount
    if count:
        store._changed()
    return bool(count)


def save_rule_results(store, identifier, results):
    with store.connection() as connection:
        count = connection.execute("UPDATE graph_links SET rule_results_json=? WHERE id=? AND answer_type='bundle'",
                                   (encode(results), identifier)).rowcount
    if count:
        store._changed()
    return bool(count)


def rebind_rule_relation(store, identifier, source, target):
    with store.connection() as connection:
        count = connection.execute("""
            UPDATE graph_links SET source_id=?, target_id=?, rule_results_json='[]',
                score=NULL, decision=NULL, status='unreviewed', reviewed=0,
                evidence='', chosen_label=NULL, probabilities_json='{}',
                model_answer_json='{}', evaluated_at=NULL, updated_at=?
            WHERE id=? AND answer_type='bundle'
        """, (source, target, utc_now(), identifier)).rowcount
    if count:
        store._changed()
    return bool(count)


def default_article_banks(store):
    return [bank for bank in list_rule_sets(store) if bank["autoAssignArticles"]]


def update_bank_automatic(store, identifier, enabled):
    with store.connection() as connection:
        changed = connection.execute("UPDATE graph_rule_sets SET auto_articles=?,updated_at=? WHERE id=?",
                                     (int(enabled), utc_now(), identifier)).rowcount
        if changed:
            connection.execute("INSERT OR REPLACE INTO graph_bank_preferences(bank_id,changed_at) VALUES(?,?)",
                               (identifier, utc_now()))
    if changed:
        store._changed()
    return bool(changed)
