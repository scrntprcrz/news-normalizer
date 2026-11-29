import json
import uuid

from .storage import utc_now


DEFAULT_PROJECTIONS = {
    "article": [
        "brave.newsArticle.headline",
        "lightpanda.newsArticle.headline",
        "brave.newsArticle.description",
        "lightpanda.newsArticle.description",
        "mergedNlp.topics",
        "mergedNlp.entities",
    ],
    "topic": ["node.label", "node.context", "node.articleRefs"],
    "entity": ["node.label", "node.context", "node.articleRefs"],
    "custom": ["profile.role", "profile.sector", "profile.interests", "profile.location", "profile.description"],
}

DEFAULT_TEMPLATES = [
    ("related", "Relación temática", "related_to", "noul", "¿Existe una relación explícita o temática entre A y B en la evidencia presentada?", {}, [], [], 0.70, 1.0),
    ("affects", "¿Afecta a?", "affects", "noul", "¿Los hechos de B pueden afectar directa o indirectamente a A según la evidencia disponible?", {}, [], [], 0.65, 1.0),
    ("belongs", "¿Pertenece a?", "belongs_to", "noul", "¿A pertenece a la categoría, institución o contexto representado por B?", {}, [], [], 0.70, 1.0),
    ("shared", "¿Comparten un asunto?", "shared_issue", "noul", "¿A y B tratan del mismo acontecimiento, problema o asunto concreto?", {}, [], [], 0.70, 1.0),
    ("impact", "Impacto para mi actividad", "affects", "choice", "¿Cómo podría impactar B a la actividad económica descrita en A? Elige según la evidencia.", {"favorable": "beneficio o mejora demostrable para la actividad", "desfavorable": "perjuicio, coste o riesgo para la actividad", "sin_impacto": "no existe afectación relevante en el contenido", "incierto": "evidencia insuficiente o ambigua"}, [], [], 0.60, 1.5),
    ("framing", "Encuadre de la noticia", "framing", "choice", "¿Qué encuadre es más compatible con el texto B respecto de A? No infieras ideologías sin evidencias.", {"favorable": "el texto es favorable al tema o actor de A", "critico": "el texto cuestiona al actor o tema de A", "neutro": "el texto describe principalmente hechos sin valoración", "insuficiente": "no hay evidencia suficiente"}, [], [], 0.65, 1.0),
]


def serialize(value):
    return json.dumps(value, ensure_ascii=False)


def deserialize(value, default=None):
    try:
        return json.loads(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def ensure_column(connection, table, name, definition):
    columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
    if name not in columns:
        connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def initialize_graph(store):
    with store.connection() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS graph_positions (
                node_id TEXT PRIMARY KEY, x REAL NOT NULL, y REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS graph_links (
                id TEXT PRIMARY KEY,
                source_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                relation_type TEXT NOT NULL,
                question TEXT NOT NULL,
                threshold REAL NOT NULL DEFAULT 0.7,
                score REAL,
                decision TEXT,
                status TEXT NOT NULL DEFAULT 'unreviewed',
                evidence TEXT NOT NULL DEFAULT '',
                reviewed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS graph_custom_nodes (
                id TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                document_json TEXT NOT NULL DEFAULT '{}',
                projection_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS graph_node_projections (
                node_id TEXT PRIMARY KEY,
                paths_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS graph_question_templates (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                relation_type TEXT NOT NULL,
                answer_type TEXT NOT NULL DEFAULT 'noul',
                question TEXT NOT NULL,
                criteria_json TEXT NOT NULL DEFAULT '{}',
                source_paths_json TEXT NOT NULL DEFAULT '[]',
                target_paths_json TEXT NOT NULL DEFAULT '[]',
                threshold REAL NOT NULL DEFAULT 0.7,
                influence REAL NOT NULL DEFAULT 1.0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_graph_links_source ON graph_links(source_id);
            CREATE INDEX IF NOT EXISTS idx_graph_links_target ON graph_links(target_id);
        """)
        for name, definition in {
            "template_id": "TEXT",
            "source_paths_json": "TEXT NOT NULL DEFAULT '[]'",
            "target_paths_json": "TEXT NOT NULL DEFAULT '[]'",
            "answer_type": "TEXT NOT NULL DEFAULT 'noul'",
            "criteria_json": "TEXT NOT NULL DEFAULT '{}'",
            "influence": "REAL NOT NULL DEFAULT 1.0",
            "chosen_label": "TEXT",
            "probabilities_json": "TEXT NOT NULL DEFAULT '{}'",
            "batch_id": "TEXT",
            "model_name": "TEXT",
            "model_answer_json": "TEXT NOT NULL DEFAULT '{}'",
            "evaluated_at": "TEXT",
        }.items():
            ensure_column(connection, "graph_links", name, definition)
        now = utc_now()
        for identifier, name, relation_type, answer_type, question, criteria, source_paths, target_paths, threshold, influence in DEFAULT_TEMPLATES:
            connection.execute("""
                INSERT OR IGNORE INTO graph_question_templates
                (id, name, relation_type, answer_type, question, criteria_json,
                 source_paths_json, target_paths_json, threshold, influence, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (identifier, name, relation_type, answer_type, question, serialize(criteria),
                  serialize(source_paths), serialize(target_paths), threshold, influence, now, now))

    from .rule_sets import initialize_rule_sets
    initialize_rule_sets(store)
    from .flow import initialize_flows
    initialize_flows(store)

def graph_settings(store):
    with store.connection() as connection:
        custom = [dict(row) for row in connection.execute("SELECT * FROM graph_custom_nodes ORDER BY created_at")]
        paths = {row["node_id"]: deserialize(row["paths_json"], []) for row in
                 connection.execute("SELECT node_id,paths_json FROM graph_node_projections")}
        templates = [dict(row) for row in connection.execute("SELECT * FROM graph_question_templates ORDER BY created_at")]
    custom_nodes = []
    for item in custom:
        document = deserialize(item.pop("document_json"), {})
        projection = deserialize(item.pop("projection_json"), [])
        custom_nodes.append({**item, "document": document, "projectionPaths": projection})
    return {
        "custom": custom_nodes,
        "paths": paths,
        "templates": [template_public(row) for row in templates],
    }


def template_public(row):
    row = dict(row)
    return {
        "id": row["id"], "name": row["name"], "relationType": row["relation_type"],
        "answerType": row["answer_type"], "question": row["question"],
        "criteria": deserialize(row["criteria_json"], {}),
        "sourcePaths": deserialize(row["source_paths_json"], []),
        "targetPaths": deserialize(row["target_paths_json"], []),
        "threshold": row["threshold"], "influence": row["influence"],
    }


def list_templates(store):
    return graph_settings(store)["templates"]


def put_template(store, name, relation_type, answer_type, question, criteria,
                 source_paths, target_paths, threshold, influence, identifier=None):
    identifier = identifier or f"template:{uuid.uuid4().hex}"
    now = utc_now()
    with store.connection() as connection:
        connection.execute("""
            INSERT INTO graph_question_templates
            (id,name,relation_type,answer_type,question,criteria_json,source_paths_json,
             target_paths_json,threshold,influence,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,relation_type=excluded.relation_type,
                answer_type=excluded.answer_type,question=excluded.question,criteria_json=excluded.criteria_json,
                source_paths_json=excluded.source_paths_json,target_paths_json=excluded.target_paths_json,
                threshold=excluded.threshold,influence=excluded.influence,updated_at=excluded.updated_at
        """, (identifier, name, relation_type, answer_type, question, serialize(criteria),
              serialize(source_paths), serialize(target_paths), threshold, influence, now, now))
    store._changed()
    return {"id": identifier}


def delete_template(store, identifier):
    with store.connection() as connection:
        deleted = connection.execute("DELETE FROM graph_question_templates WHERE id=?", (identifier,)).rowcount
    if deleted:
        store._changed()
    return bool(deleted)


def put_custom_node(store, label, description, document, projection_paths, identifier=None):
    identifier = identifier or f"custom:{uuid.uuid4().hex}"
    if not identifier.startswith("custom:"):
        raise ValueError("Solo se pueden modificar nodos personalizados.")
    now = utc_now()
    with store.connection() as connection:
        connection.execute("""
            INSERT INTO graph_custom_nodes(id,label,description,document_json,projection_json,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET label=excluded.label, description=excluded.description,
               document_json=excluded.document_json, projection_json=excluded.projection_json,
               updated_at=excluded.updated_at
        """, (identifier, label, description, serialize(document), serialize(projection_paths), now, now))
    store._changed()
    return {"id": identifier}


def delete_custom_node(store, identifier):
    with store.connection() as connection:
        count = connection.execute("DELETE FROM graph_custom_nodes WHERE id=?", (identifier,)).rowcount
        if count:
            connection.execute("DELETE FROM graph_links WHERE source_id=? OR target_id=?", (identifier, identifier))
            connection.execute("DELETE FROM graph_positions WHERE node_id=?", (identifier,))
            connection.execute("DELETE FROM graph_node_rule_sets WHERE node_id=?", (identifier,))
    if count:
        store._changed()
    return bool(count)


def save_projection(store, identifier, paths):
    with store.connection() as connection:
        connection.execute("""
            INSERT INTO graph_node_projections(node_id, paths_json, updated_at) VALUES (?,?,?)
            ON CONFLICT(node_id) DO UPDATE SET paths_json=excluded.paths_json, updated_at=excluded.updated_at
        """, (identifier, serialize(paths), utc_now()))
    store._changed()
    return {"ok": True}


def save_positions(store, positions):
    with store.connection() as connection:
        connection.executemany("""
            INSERT INTO graph_positions(node_id, x, y) VALUES (:id, :x, :y)
            ON CONFLICT(node_id) DO UPDATE SET x=excluded.x, y=excluded.y
        """, positions)
    return {"saved": len(positions)}


def create_question(store, source_id, target_id, relation_type, question, threshold,
                    answer_type="noul", criteria=None, source_paths=None, target_paths=None,
                    influence=1.0, template_id=None, batch_id=None):
    identifier = uuid.uuid4().hex
    timestamp = utc_now()
    with store.connection() as connection:
        connection.execute("""
            INSERT INTO graph_links(id, source_id, target_id, relation_type, question,
              threshold, answer_type, criteria_json, source_paths_json, target_paths_json,
              influence, template_id, batch_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (identifier, source_id, target_id, relation_type, question, threshold,
              answer_type, serialize(criteria or {}), serialize(source_paths or []),
              serialize(target_paths or []), influence, template_id, batch_id, timestamp, timestamp))
    store._changed()
    return {"id": identifier}


def create_question_batch(store, source_id, target_ids, relation_type, question, threshold,
                          answer_type="noul", criteria=None, source_paths=None, target_paths=None,
                          influence=1.0, template_id=None, batch_id=None):
    timestamp = utc_now()
    identifiers = [uuid.uuid4().hex for _ in target_ids]
    rows = [(
        identifier, source_id, target, relation_type, question, threshold,
        answer_type, serialize(criteria or {}), serialize(source_paths or []),
        serialize(target_paths or []), influence, template_id, batch_id, timestamp, timestamp,
    ) for identifier, target in zip(identifiers, target_ids)]
    with store.connection() as connection:
        connection.executemany("""
            INSERT INTO graph_links(id, source_id, target_id, relation_type, question,
                threshold, answer_type, criteria_json, source_paths_json, target_paths_json,
                influence, template_id, batch_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)
    if rows:
        store._changed()
    return {"ids": identifiers, "count": len(identifiers), "batchId": batch_id}


def update_question(store, identifier, relation_type, question, threshold,
                    answer_type="noul", criteria=None, source_paths=None, target_paths=None,
                    influence=1.0, template_id=None):
    with store.connection() as connection:
        changed = connection.execute("""
            UPDATE graph_links SET relation_type=?, question=?, threshold=?,
               answer_type=?, criteria_json=?, source_paths_json=?, target_paths_json=?,
               influence=?, template_id=?, chosen_label=NULL, probabilities_json='{}',
               model_name=NULL, evaluated_at=NULL, score=NULL, decision=NULL,
               status='unreviewed', reviewed=0, evidence='', updated_at=? WHERE id=?
        """, (relation_type, question, threshold, answer_type, serialize(criteria or {}),
              serialize(source_paths or []), serialize(target_paths or []), influence,
              template_id, utc_now(), identifier)).rowcount
    if changed:
        store._changed()
    return bool(changed)


def save_decision(store, identifier, score, decision, evidence,
                  chosen_label=None, probabilities=None, model_name="kevala/laya-wasm", model_answer=None):
    with store.connection() as connection:
        row = connection.execute("SELECT threshold FROM graph_links WHERE id=?", (identifier,)).fetchone()
        if row is None:
            return False
        answer_type = connection.execute("SELECT answer_type FROM graph_links WHERE id=?", (identifier,)).fetchone()["answer_type"]
        if decision == "not_supported" and (answer_type == "bundle" or 1 - score >= row["threshold"]):
            status = "model_rejected"
        elif decision in {"supported", "classified"} and score >= row["threshold"]:
            status = "model_suggested"
        else:
            status = "model_uncertain"
        changed = connection.execute("""
            UPDATE graph_links SET score=?, decision=?, status=?, evidence=?,
                chosen_label=?, probabilities_json=?, model_answer_json=?, model_name=?, evaluated_at=?,
                reviewed=0, updated_at=? WHERE id=?
        """, (score, decision, status, evidence[:14000], chosen_label,
              serialize(probabilities or {}), serialize(model_answer or {}), model_name, utc_now(), utc_now(), identifier)).rowcount
    if changed:
        store._changed()
    return bool(changed)


def review_question(store, identifier, accepted):
    with store.connection() as connection:
        changed = connection.execute("""
            UPDATE graph_links SET reviewed=1, status=?, updated_at=? WHERE id=?
        """, ("accepted" if accepted else "rejected", utc_now(), identifier)).rowcount
    if changed:
        store._changed()
    return bool(changed)


def delete_question(store, identifier):
    with store.connection() as connection:
        changed = connection.execute("DELETE FROM graph_links WHERE id=?", (identifier,)).rowcount
    if changed:
        store._changed()
    return bool(changed)
