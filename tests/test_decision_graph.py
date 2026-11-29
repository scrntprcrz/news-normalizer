from fastapi.testclient import TestClient

from news_normalizer.api import app
from news_normalizer.graph_storage import initialize_graph
from news_normalizer.storage import SQLiteStore


def sample_extraction(headline):
    return {
        "newsArticle": {"headline": headline, "description": "Nuevo cambio sobre trigo y logística", "publisher": {"name": "Periódico"}},
        "trafilatura": {"title": headline},
        "nlp": {"topics": [{"label": "costos de producción", "score": 0.8}], "entities": []},
    }


def test_v10_migrates_v9_database_without_losing_questions(tmp_path):
    path = tmp_path / "existing.sqlite3"
    store = SQLiteStore(path)
    with store.connection() as connection:
        connection.execute("""
            CREATE TABLE graph_links(id TEXT PRIMARY KEY,source_id TEXT NOT NULL,target_id TEXT NOT NULL,
              relation_type TEXT NOT NULL,question TEXT NOT NULL,threshold REAL NOT NULL,
              score REAL,decision TEXT,status TEXT NOT NULL,evidence TEXT NOT NULL,
              reviewed INTEGER NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)
        """)
        connection.execute("""INSERT INTO graph_links VALUES
            ('old','article:a','topic:b','related_to','¿Están relacionados?',0.7,0.8,'supported',
             'accepted','Texto',1,'2026-11-11','2026-11-11')""")
    initialize_graph(store)
    initialize_graph(store)
    with store.connection() as connection:
        row = connection.execute("SELECT * FROM graph_links WHERE id='old'").fetchone()
        assert row["score"] == 0.8
        assert row["status"] == "accepted"
        assert row["answer_type"] == "noul"
        assert connection.execute("SELECT COUNT(*) FROM graph_question_templates").fetchone()[0] >= 6


def test_custom_profiles_templates_and_batch_work_in_sqlite(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "new.sqlite3"))
    with TestClient(app) as client:
        store = app.state.store
        for index in range(2):
            store.save_extraction(f"https://medio.test/{index}", "brave", sample_extraction(f"Noticia {index}"))
        created = client.post("/osint/nodes", json={
            "label": "Soy harinero", "description": "Cadena de harina",
            "document": {"role": "Harinero", "interests": ["precio de trigo", "logística"]},
            "projectionPaths": ["profile.role", "profile.interests"],
        })
        assert created.status_code == 201
        profile_id = created.json()["id"]
        graph = client.get("/osint/graph").json()
        articles = [node for node in graph["nodes"] if node["kind"] == "article"]
        assert len(articles) == 2
        assert graph["counts"]["custom"] == 1
        assert client.get("/osint/node-data", params={"nodeId": profile_id}).json()["profile"]["role"] == "Harinero"
        assert client.get("/osint/node-data", params={"nodeId": articles[0]["id"]}).json()["brave"]["newsArticle"]["headline"] in {"Noticia 0", "Noticia 1"}
        template = client.post("/osint/templates", json={
            "name": "Impacto en harina", "relationType": "affects", "question": "¿Cómo afecta esta noticia al sector harinero?",
            "answerType": "choice", "criteria": {"positivo": "beneficia", "negativo": "perjudica", "otro": "sin pruebas"},
            "sourcePaths": ["profile.role", "profile.interests"], "targetPaths": ["brave.newsArticle.description"],
            "threshold": 0.6, "influence": 1.7,
        })
        assert template.status_code == 201
        template_id = template.json()["id"]
        assert any(item["id"] == template_id for item in client.get("/osint/templates").json()["items"])
        batch = client.post("/osint/questions/batch", json={
            "source": profile_id, "targets": [node["id"] for node in articles],
            "question": "¿Cómo afecta esta noticia al sector harinero?", "relationType": "affects",
            "answerType": "choice", "criteria": {"positivo": "beneficia", "negativo": "perjudica", "otro": "sin pruebas"},
            "sourcePaths": ["profile.interests"], "targetPaths": ["brave.newsArticle.description"],
            "threshold": 0.6, "influence": 1.7, "templateId": template_id,
        })
        assert batch.status_code == 201
        assert batch.json()["count"] == 2
        first_id = batch.json()["ids"][0]
        result = client.post(f"/osint/questions/{first_id}/decision", json={
            "score": 0.78, "decision": "classified", "chosenLabel": "negativo",
            "probabilities": {"negativo": 0.78, "positivo": 0.07, "otro": 0.15},
            "evidence": "A.profile.interests: precio del trigo\nB.brave.newsArticle.description: nuevo cambio",
        })
        assert result.status_code == 200
        edge = next(item for item in client.get("/osint/graph").json()["edges"] if item["id"] == f"question:{first_id}")
        assert edge["score"] == 0.78
        assert edge["chosenLabel"] == "negativo"
        assert edge["influence"] == 1.7
        assert edge["targetPaths"] == ["brave.newsArticle.description"]
        assert edge["probabilities"]["negativo"] == 0.78
        assert client.put(f"/osint/nodes/{articles[0]['id']}/projection", json={"paths": ["brave.newsArticle.headline"]}).status_code == 200
        stored = client.get("/osint/graph").json()
        assert next(node for node in stored["nodes"] if node["id"] == articles[0]["id"])["projectionPaths"] == ["brave.newsArticle.headline"]
        assert client.delete(f"/osint/nodes/{profile_id}").status_code == 200
        assert client.get("/osint/graph").json()["counts"]["questions"] == 0


def test_question_validation_requires_options_and_known_nodes(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "errors.sqlite3"))
    with TestClient(app) as client:
        response = client.post("/osint/questions", json={
            "source": "custom:a", "target": "custom:b", "question": "¿Qué implicación tiene?",
            "answerType": "choice", "criteria": {},
        })
        assert response.status_code == 422
        assert client.get("/osint/node-data", params={"nodeId": "custom:missing"}).status_code == 422


def test_false_answer_is_not_treated_as_unrelated_uncertainty(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWS_DB_PATH", str(tmp_path / "false.sqlite3"))
    with TestClient(app) as client:
        store = app.state.store
        store.save_extraction("https://medio.test/negative", "brave", sample_extraction("No afecta al mercado"))
        node = next(item for item in client.get("/osint/graph").json()["nodes"] if item["kind"] == "article")
        other = client.post("/osint/nodes", json={"label": "Comercio local", "document": {"sector": "harina"}}).json()["id"]
        question = client.post("/osint/questions", json={
            "source": other, "target": node["id"], "question": "¿Esta noticia implica un cambio comercial?",
            "answerType": "noul", "threshold": 0.7, "influence": 1.5,
        }).json()["id"]
        saved = client.post(f"/osint/questions/{question}/decision", json={
            "score": 0.1, "decision": "not_supported", "chosenLabel": "false",
            "probabilities": {"true": 0.1, "false": 0.9},
            "evidence": "Se compararon textos publicados",
            "modelAnswer": {"noul": 0.1, "type": "noul"},
        })
        assert saved.status_code == 200
        edge = next(item for item in client.get("/osint/graph").json()["edges"] if item["id"] == f"question:{question}")
        assert edge["status"] == "model_rejected"
        assert edge["score"] == 0.1
        assert edge["weight"] == 1.35
        assert edge["modelAnswer"]["noul"] == 0.1
