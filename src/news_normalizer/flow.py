import json
from uuid import uuid4

from .storage import utc_now


PRESETS = {
    "politica": {
        "title": "Analizar encuadre político", "category": "Política",
        "ruleSetId": "bank:encuadre", "answerRuleId": "encuadre",
        "outputs": [("Izquierda", "izquierda"), ("Centro", "centro"),
                    ("Derecha", "derecha"), ("Mixto", "mixto"),
                    ("No determinable", "no_determinable")],
    },
    "nvidia": {
        "title": "Acciones de NVIDIA", "category": "Empresas",
        "ruleSetId": "bank:nvidia", "answerRuleId": "accion",
        "outputs": [("Producto", "producto"), ("Alianza", "alianza"),
                    ("Finanzas", "finanzas"), ("Regulación", "regulacion"),
                    ("Mención sin acción", "mencion")],
    },
    "paises": {
        "title": "Impactos en Ecuador", "category": "Geopolítica",
        "ruleSetId": "bank:pais-impacto", "answerRuleId": "efecto",
        "outputs": [("Política pública", "medida"), ("Economía", "economia"),
                    ("Seguridad", "seguridad"), ("Solo mención", "mencion")],
    },
}


def initialize_flows(store):
    with store.connection() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS graph_flow_routes (
                id TEXT PRIMARY KEY, processor_id TEXT NOT NULL, output_id TEXT NOT NULL,
                rule_id TEXT NOT NULL, answer_value TEXT NOT NULL, threshold REAL NOT NULL DEFAULT 0.5,
                created_at TEXT NOT NULL,
                UNIQUE(processor_id, output_id, rule_id, answer_value)
            );
            CREATE TABLE IF NOT EXISTS graph_flow_runs (
                processor_id TEXT NOT NULL, article_id TEXT NOT NULL, rule_set_id TEXT NOT NULL,
                result_json TEXT NOT NULL, updated_at TEXT NOT NULL,
                PRIMARY KEY(processor_id, article_id, rule_set_id)
            );
        """)


def create_flow_preset(store, name):
    from .graph_storage import put_custom_node
    preset = PRESETS.get(name)
    if not preset:
        raise ValueError("Flujo desconocido.")
    identifier = f"custom:processor:{name}"
    profile = {"country": "Ecuador"} if name == "paises" else {"company": "NVIDIA"} if name == "nvidia" else {}
    with store.connection() as connection:
        processor_exists = connection.execute("SELECT 1 FROM graph_custom_nodes WHERE id=?", (identifier,)).fetchone()
    if not processor_exists:
        put_custom_node(store, preset["title"],
                        f"Procesador de preguntas · {preset['category']}",
                        {"profile": profile, "flow": {"role": "processor", "category": preset["category"],
                                  "ruleSetId": preset["ruleSetId"], "answerRuleId": preset["answerRuleId"]}},
                        ["node.label", "node.description", "node.context"], identifier)
    now = utc_now()
    outputs = []
    for label, value in preset["outputs"]:
        output_id = f"custom:terminal:{name}:{value}"
        with store.connection() as connection:
            output_exists = connection.execute("SELECT 1 FROM graph_custom_nodes WHERE id=?", (output_id,)).fetchone()
        if not output_exists:
            put_custom_node(store, label, "Destino visual de clasificación", {
                "flow": {"role": "terminal", "preset": name, "output": value}
            }, ["node.label"], output_id)
        with store.connection() as connection:
            connection.execute("""
                INSERT OR IGNORE INTO graph_flow_routes
                (id,processor_id,output_id,rule_id,answer_value,threshold,created_at)
                VALUES (?,?,?,?,?,?,?)
            """, (f"route:{name}:{value}", identifier, output_id,
                  preset["answerRuleId"], value, .5, now))
        outputs.append({"id": output_id, "label": label, "match": value})
    return {"processorId": identifier, "outputs": outputs}


def route_summaries(store):
    with store.connection() as connection:
        routes = [dict(row) for row in connection.execute("SELECT * FROM graph_flow_routes ORDER BY created_at")]
        runs = [dict(row) for row in connection.execute("SELECT * FROM graph_flow_runs ORDER BY updated_at")]
    report = []
    runs_index = {}
    for run in runs:
        result = json.loads(run["result_json"])
        runs_index.setdefault(run["processor_id"], []).append({
            "articleId": run["article_id"], "ruleSetId": run["rule_set_id"],
            "result": result, "updatedAt": run["updated_at"]
        })
    for route in routes:
        matches = []
        for run in runs_index.get(route["processor_id"], []):
            decision = run["result"]
            matching = next((item for item in decision.get("ruleResults", []) if item.get("id") == route["rule_id"]), None)
            if not matching:
                continue
            label = matching.get("label")
            likelihood = float(matching.get("probabilities", {}).get(route["answer_value"], 0))
            neutral_outputs = {"no_determinable", "mencion"}
            allowed = decision.get("decision") == "supported" or route["answer_value"] in neutral_outputs
            if allowed and label == route["answer_value"] and likelihood >= route["threshold"]:
                matches.append({"articleId": run["articleId"], "probability": round(likelihood, 4),
                                "aggregateScore": decision.get("score"), "updatedAt": run["updatedAt"]})
        report.append({
            "id": route["id"], "source": route["processor_id"],
            "target": route["output_id"], "ruleId": route["rule_id"],
            "matchValue": route["answer_value"], "threshold": route["threshold"],
            "count": len(matches), "matches": matches,
        })
    return report, runs_index


def save_flow_result(store, processor_id, article_id, rule_set_id, result):
    with store.connection() as connection:
        processor = connection.execute("SELECT document_json FROM graph_custom_nodes WHERE id=?", (processor_id,)).fetchone()
        if not processor:
            raise ValueError("El procesador no existe.")
        flow = json.loads(processor["document_json"]).get("flow", {})
        if flow.get("role") != "processor" or flow.get("ruleSetId") != rule_set_id:
            raise ValueError("La plantilla no pertenece al procesador.")
        connection.execute("""
            INSERT INTO graph_flow_runs(processor_id,article_id,rule_set_id,result_json,updated_at)
            VALUES (?,?,?,?,?) ON CONFLICT(processor_id,article_id,rule_set_id)
            DO UPDATE SET result_json=excluded.result_json,updated_at=excluded.updated_at
        """, (processor_id, article_id, rule_set_id, json.dumps(result, ensure_ascii=False), utc_now()))
    store._changed()
    return {"ok": True}
