from fastapi.testclient import TestClient

from news_normalizer.api import app
from news_normalizer.graph_storage import initialize_graph
from news_normalizer.rule_sets import list_node_rule_sets
from news_normalizer.storage import SQLiteStore


def sample_extraction(headline):
    return {
        "newsArticle": {"headline": headline, "description": "Noticia sobre política y trigo", "publisher": {"name": "Diario"}},
        "trafilatura": {"title": headline},
        "nlp": {"topics": [{"label": "política", "score": 0.85}], "entities": []},
    }


def question_rule():
    return {
        "id": "politica", "type": "noul", "instructions": "¿La noticia menciona decisiones políticas?",
        "criteria": {}, "sourcePaths": ["node.label"], "targetPaths": ["brave.newsArticle.description"],
        "threshold": 0.6, "weight": 1.4, "required": True, "accept": ["true"],
    }


def category_rule():
    return {
        "id": "sector", "type": "choice", "instructions": "¿Qué sector se ve afectado por la noticia?",
        "criteria": {"harina": "industria de harina", "otro": "otro sector"},
        "sourcePaths": ["profile.role"], "targetPaths": ["mergedNlp.topics"],
        "threshold": 0.55, "weight": 1, "required": False, "accept": ["harina"],
    }


def payload():
    return {
        "name": "Análisis harinero", "description": "Prueba con dos preguntas", "rules": [question_rule(), category_rule()],
        "passThreshold": 0.72, "weight": 1.8, "mode": "weighted",
    }


def test_v11_migrates_v10_without_losing_edges(tmp_path):
    store = SQLiteStore(tmp_path / "news.sqlite")
    initialize_graph(store)
    with store.connection() as connection:
        connection.execute("""INSERT INTO graph_links
          (id,source_id,target_id,relation_type,question,threshold,status,evidence,reviewed,created_at,updated_at)
          VALUES('before','a','b','related','¿Se relacionan?',0.6,'accepted','Evidencia',1,'now','now')""")
    initialize_graph(store)
    with store.connection() as connection:
        row = connection.execute("SELECT * FROM graph_links WHERE id='before'").fetchone()
        assert row["status"] == "accepted"
        assert row["evidence"] == "Evidencia"
        assert row["rules_json"] == "[]"
        assert connection.execute("SELECT COUNT(*) FROM graph_rule_sets").fetchone()[0] >= 3


def test_banks_nodes_relations_batch_and_results(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "news.sqlite3"))
    with TestClient(app) as client:
        store = app.state.store
        for index in range(2):
            store.save_extraction(f"https://medio.test/{index}", "brave", sample_extraction(f"Noticia {index}"))
        personal = client.post("/osint/nodes", json={
            "label": "Soy harinero", "description": "Perfil", "document": {"role": "Harinero"},
            "projectionPaths": ["profile.role"],
        })
        assert personal.status_code == 201
        node_id = personal.json()["id"]
        articles = [node for node in client.get("/osint/graph").json()["nodes"] if node["kind"] == "article"]
        assert len(articles) == 2
        created = client.post("/osint/rule-sets", json=payload())
        assert created.status_code == 201, created.text
        bank_id = created.json()["id"]
        assert any(rule["id"] == bank_id for rule in client.get("/osint/rule-sets").json()["items"])
        attached = client.put(f"/osint/nodes/{node_id}/rule-sets/{bank_id}", json=payload())
        assert attached.status_code == 200, attached.text
        assert len(list_node_rule_sets(store)[node_id]) == 1
        node = next(node for node in client.get("/osint/graph").json()["nodes"] if node["id"] == node_id)
        assert len(node["ruleSets"][0]["rules"]) == 2
        relation = client.post("/osint/relations", json={
            **payload(), "ruleSetId": bank_id, "source": node_id, "target": articles[0]["id"],
        })
        assert relation.status_code == 201, relation.text
        link_id = relation.json()["id"]
        decision = client.post(f"/osint/relations/{link_id}/decision", json={
            "score": 0.8, "decision": "not_supported", "chosenLabel": "no_pasa",
            "evidence": "Pasa la segunda pero no la pregunta obligatoria",
            "ruleResults": [{"id": "politica", "pass": False, "score": 0.4},
                            {"id": "sector", "pass": True, "score": 0.96}],
        })
        assert decision.status_code == 200, decision.text
        edge = next(item for item in client.get("/osint/graph").json()["edges"] if item["id"] == f"question:{link_id}")
        assert edge["status"] == "model_rejected"
        assert edge["rules"][0]["id"] == "politica"
        assert edge["ruleResults"][0]["pass"] is False
        assert edge["score"] == 0.8
        updated = client.put(f"/osint/relations/{link_id}", json={
            **payload(), "name": "Análisis modificado", "ruleSetId": bank_id,
        })
        assert updated.status_code == 200
        edge = next(item for item in client.get("/osint/graph").json()["edges"] if item["id"] == f"question:{link_id}")
        assert edge["score"] is None
        assert edge["ruleResults"] == []
        rebound = client.put(f"/osint/relations/{link_id}/nodes", json={
            "source": node_id, "target": articles[1]["id"],
        })
        assert rebound.status_code == 200
        edge = next(item for item in client.get("/osint/graph").json()["edges"] if item["id"] == f"question:{link_id}")
        assert edge["target"] == articles[1]["id"]
        assert client.put(f"/osint/relations/{link_id}/nodes", json={
            "source": node_id, "target": node_id,
        }).status_code == 422
        batch = client.post("/osint/relations/batch", json={
            **payload(), "ruleSetId": bank_id, "source": node_id, "targets": [article["id"] for article in articles],
        })
        assert batch.status_code == 201, batch.text
        assert batch.json()["count"] == 2
        detach = client.delete(f"/osint/nodes/{node_id}/rule-sets/{bank_id}")
        assert detach.status_code == 200
        assert not list_node_rule_sets(store).get(node_id)
        assert client.get("/osint/graph").json()["counts"]["questions"] == 3


def test_invalid_rules_are_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "news.sqlite3"))
    with TestClient(app) as client:
        bad = payload()
        bad["rules"] = [question_rule(), question_rule()]
        assert client.post("/osint/rule-sets", json=bad).status_code == 422
        bad = payload()
        bad["rules"][1]["accept"] = ["opcion_inexistente"]
        assert client.post("/osint/rule-sets", json=bad).status_code == 422
        bad = payload()
        bad["mode"] = "magic"
        assert client.post("/osint/rule-sets", json=bad).status_code == 422
