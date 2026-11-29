from fastapi.testclient import TestClient

from news_normalizer.api import app
from news_normalizer.graph_storage import initialize_graph
from news_normalizer.rule_sets import list_rule_sets, update_bank_automatic
from news_normalizer.storage import SQLiteStore


def sample_extraction():
    return {
        "newsArticle": {"headline": "Ecuador analiza reforma", "description": "El Gobierno propone una reforma económica", "publisher": {"name": "Periódico"}},
        "trafilatura": {"title": "Ecuador analiza reforma"},
        "nlp": {"topics": [{"label": "reforma económica", "score": 0.8}], "entities": []},
    }


def test_catalog_seed_tags_and_preferences_survive_reinitialization(tmp_path):
    store = SQLiteStore(tmp_path / "catalog.sqlite3")
    initialize_graph(store)
    banks = list_rule_sets(store)
    assert len(banks) >= 12
    assert "politica" in next(bank for bank in banks if bank["id"] == "bank:encuadre")["tags"]
    assert any(bank["autoAssignArticles"] for bank in banks)
    assert update_bank_automatic(store, "bank:politica", False)
    initialize_graph(store)
    assert not next(bank for bank in list_rule_sets(store) if bank["id"] == "bank:politica")["autoAssignArticles"]


def test_politics_flow_routes_articles_without_creating_fake_classification(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "news.sqlite3"))
    with TestClient(app) as client:
        store = app.state.store
        store.save_extraction("https://medio.test/politica", "brave", sample_extraction())
        initial = client.get("/osint/graph").json()
        article = next(node for node in initial["nodes"] if node["kind"] == "article")
        assert any(item["autoAssigned"] for item in article["ruleSets"])
        created = client.post("/osint/flows/presets/politica")
        assert created.status_code == 201, created.text
        processor_id = created.json()["processorId"]
        graph = client.get("/osint/graph").json()
        processor = next(node for node in graph["nodes"] if node["id"] == processor_id)
        assert processor["flowRole"] == "processor"
        assert len([node for node in graph["nodes"] if node.get("flowRole") == "terminal"]) == 5
        assert len([edge for edge in graph["edges"] if edge["kind"] == "route"]) == 5
        assert not any(edge["kind"] == "flowrun" for edge in graph["edges"])
        result = {
            "score": 0.81, "decision": "supported", "ruleResults": [
                {"id": "politica", "score": 0.9, "pass": True, "label": "true", "probabilities": {"true": 0.9, "false": 0.1}},
                {"id": "encuadre", "score": 0.78, "pass": True, "label": "derecha",
                 "probabilities": {"derecha": 0.78, "izquierda": 0.08, "centro": 0.06, "mixto": 0.04, "no_determinable": 0.04}},
            ],
        }
        saved = client.post("/osint/flows/runs", json={
            "processorId": processor_id, "articleId": article["id"], "ruleSetId": "bank:encuadre", "result": result,
        })
        assert saved.status_code == 200, saved.text
        routes = client.get("/osint/flows").json()["routes"]
        assert next(item for item in routes if item["matchValue"] == "derecha")["count"] == 1
        assert sum(item["count"] for item in routes) == 1
        graph = client.get("/osint/graph").json()
        assert any(edge["kind"] == "flowrun" for edge in graph["edges"])
        rejected = client.post("/osint/flows/runs", json={
            "processorId": processor_id, "articleId": article["id"], "ruleSetId": "bank:encuadre",
            "result": {**result, "decision": "not_supported"},
        })
        assert rejected.status_code == 200
        assert sum(item["count"] for item in client.get("/osint/flows").json()["routes"]) == 0


def test_flows_validate_processor_and_news(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "news.sqlite3"))
    with TestClient(app) as client:
        result = client.post("/osint/flows/presets/no-existe")
        assert result.status_code == 404
        result = client.patch("/osint/rule-sets/bank:politica/automatic", json={"enabled": False})
        assert result.status_code == 200
        graph = client.get("/osint/graph").json()
        assert not next(bank for bank in graph["ruleSets"] if bank["id"] == "bank:politica")["autoAssignArticles"]


def test_creating_preset_again_preserves_user_document(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "news.sqlite3"))
    with TestClient(app) as client:
        first = client.post("/osint/flows/presets/nvidia").json()
        processor_id = first["processorId"]
        graph = client.get("/osint/graph").json()
        original = next(node for node in graph["nodes"] if node["id"] == processor_id)
        edited = client.put(f"/osint/nodes/{processor_id}", json={
            "label": "Mi circuito NVIDIA", "description": original["description"],
            "document": original["document"], "projectionPaths": ["profile.company"],
        })
        assert edited.status_code == 200
        assert client.post("/osint/flows/presets/nvidia").status_code == 201
        graph = client.get("/osint/graph").json()
        processor = next(node for node in graph["nodes"] if node["id"] == processor_id)
        assert processor["label"] == "Mi circuito NVIDIA"
        assert processor["projectionPaths"] == ["profile.company"]
        assert len([edge for edge in graph["edges"] if edge["kind"] == "route"]) == 5


def test_processor_has_editable_bank_and_terminal_has_no_questions(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "news.sqlite3"))
    with TestClient(app) as client:
        processor_id = client.post("/osint/flows/presets/politica").json()["processorId"]
        graph = client.get("/osint/graph").json()
        processor = next(node for node in graph["nodes"] if node["id"] == processor_id)
        assert any(bank["id"] == "bank:encuadre" for bank in processor["ruleSets"])
        terminals = [node for node in graph["nodes"] if node.get("flowRole") == "terminal"]
        assert len(terminals) == 5
        assert all(not node["ruleSets"] for node in terminals)
