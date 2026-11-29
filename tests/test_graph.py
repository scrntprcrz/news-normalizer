from news_normalizer.graph import graph_from_store
from news_normalizer.graph_storage import (
    create_question, delete_question, initialize_graph, review_question,
    save_decision, save_positions, update_question,
)
from news_normalizer.storage import SQLiteStore


def news_data(headline, topic, source):
    return {
        "newsArticle": {
            "headline": headline,
            "description": "Información publicada sobre Ecuador y su seguridad.",
            "articleBody": "Ecuador aprobó una nueva disposición para proteger a las personas.",
            "publisher": {"name": "Diario de prueba"},
        },
        "trafilatura": {"title": headline},
        "nlp": {
            "topics": [{"label": topic, "score": 0.82, "provider": "keybert"}],
            "entities": [{"text": "Ecuador", "type": "location", "confidence": 0.9, "providers": ["gliner"]}],
        },
    }


def make_store(tmp_path):
    store = SQLiteStore(tmp_path / "test.sqlite3")
    initialize_graph(store)
    return store


def test_graph_unifies_topics_and_preserves_sources(tmp_path):
    store = make_store(tmp_path)
    urls = ["https://noticias.test/a", "https://noticias.test/b"]
    for index, url in enumerate(urls):
        store.save_extraction(url, "lightpanda", news_data(f"Noticia {index}", "provincias de Ecuador", "lightpanda"))
    store.save_extraction(urls[0], "brave", news_data("Noticia 0", "provincias de Ecuador", "brave"))
    graph = graph_from_store(store)
    articles = [node for node in graph["nodes"] if node["kind"] == "article"]
    topics = [node for node in graph["nodes"] if node["kind"] == "topic"]
    assert len(articles) == 2
    assert len(topics) == 1
    assert topics[0]["articleCount"] == 2
    assert topics[0]["sources"] == ["brave", "lightpanda"]
    assert len([edge for edge in graph["edges"] if edge["kind"] == "overlap"]) == 1


def test_question_lifecycle_survives_restart(tmp_path):
    store = make_store(tmp_path)
    store.save_extraction("https://noticias.test/a", "brave", news_data("Noticia", "seguridad financiera", "brave"))
    graph = graph_from_store(store)
    article = next(node for node in graph["nodes"] if node["kind"] == "article")
    topic = next(node for node in graph["nodes"] if node["kind"] == "topic")
    identifier = create_question(store, article["id"], topic["id"], "affects", "¿La noticia afecta este tema?", 0.7)["id"]
    assert save_decision(store, identifier, 0.79, "supported", "Evidencia de prueba")
    assert review_question(store, identifier, True)
    save_positions(store, [{"id": article["id"], "x": 121, "y": 44}])
    reopened = make_store(tmp_path)
    result = graph_from_store(reopened)
    question = next(edge for edge in result["edges"] if edge["id"] == f"question:{identifier}")
    assert question["status"] == "accepted"
    assert question["score"] == 0.79
    assert next(node for node in result["nodes"] if node["id"] == article["id"])["position"] == {"x": 121.0, "y": 44.0}
    assert update_question(reopened, identifier, "related_to", "¿Están relacionados estos elementos?", 0.8)
    question = next(edge for edge in graph_from_store(reopened)["edges"] if edge["id"] == f"question:{identifier}")
    assert question["status"] == "unreviewed"
    assert question["score"] is None
    assert delete_question(reopened, identifier)
    assert not [edge for edge in graph_from_store(reopened)["edges"] if edge["kind"] == "question"]


def test_graph_ignores_unextracted_urls(tmp_path):
    store = make_store(tmp_path)
    store.upsert_urls(["https://noticias.test/pending"])
    assert graph_from_store(store)["counts"]["articles"] == 0


def test_graph_http_question_review(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from news_normalizer.api import app

    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "api.sqlite3"))
    with TestClient(app) as client:
        store = app.state.store
        store.save_extraction("https://noticias.test/api", "brave", news_data("Reforma bancaria", "seguridad de pagos", "brave"))
        graph = client.get("/osint/graph").json()
        assert graph["counts"]["articles"] == 1
        article = next(node for node in graph["nodes"] if node["kind"] == "article")
        topic = next(node for node in graph["nodes"] if node["kind"] == "topic")
        created = client.post("/osint/questions", json={
            "source": article["id"], "target": topic["id"],
            "relationType": "affects", "question": "¿Esta reforma modifica la seguridad de pagos?",
            "threshold": 0.68,
        })
        assert created.status_code == 201
        identifier = created.json()["id"]
        scored = client.post(f"/osint/questions/{identifier}/decision", json={
            "score": 0.82, "decision": "supported", "evidence": "Texto analizado",
        })
        assert scored.status_code == 200
        assert client.post(f"/osint/questions/{identifier}/review", json={"accepted": True}).status_code == 200
        graph = client.get("/osint/graph").json()
        edge = next(edge for edge in graph["edges"] if edge["id"] == f"question:{identifier}")
        assert edge["reviewed"] is True
        assert edge["status"] == "accepted"
        assert client.delete(f"/osint/questions/{identifier}").status_code == 200
        assert client.get("/osint/graph").json()["counts"]["questions"] == 0


def test_graph_does_not_allow_unknown_node_or_self_link(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from news_normalizer.api import app

    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "validation.sqlite3"))
    with TestClient(app) as client:
        for source, target in (("article:a", "article:a"), ("article:invalid", "topic:invalid")):
            response = client.post("/osint/questions", json={
                "source": source, "target": target,
                "relationType": "related_to", "question": "¿Están relacionados?",
            })
            assert response.status_code == 422
