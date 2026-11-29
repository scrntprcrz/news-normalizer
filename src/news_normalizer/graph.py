import hashlib
import json
from collections import defaultdict

from .enrichment import identity, merge_enrichment
from .graph_storage import DEFAULT_PROJECTIONS, deserialize, graph_settings
from .rule_sets import list_node_rule_sets, list_rule_sets, default_article_banks


def node_id(kind, value):
    fingerprint = hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()[:16]
    return f"{kind}:{fingerprint}"


def display_publisher(value):
    if isinstance(value, dict):
        return value.get("name") or "Sin medio"
    return value or "Sin medio"


def graph_from_store(store, limit=100, topic_limit=8, entity_limit=7):
    with store.connection() as connection:
        articles = connection.execute("""
            SELECT url, status, updated_at FROM articles
            ORDER BY created_at DESC, rowid DESC LIMIT ?
        """, (limit,)).fetchall()
        urls = [article["url"] for article in articles]
        extractions = {}
        if urls:
            placeholders = ", ".join("?" for _ in urls)
            rows = connection.execute(f"""
                SELECT url, source, news_article_json, trafilatura_json, nlp_json
                FROM extractions WHERE url IN ({placeholders})
                ORDER BY created_at DESC
            """, urls)
            for row in rows:
                extractions.setdefault(row["url"], {})[row["source"]] = {
                    "newsArticle": json.loads(row["news_article_json"]),
                    "trafilatura": json.loads(row["trafilatura_json"]),
                    "nlp": json.loads(row["nlp_json"]),
                }
        positions = {row["node_id"]: {"x": row["x"], "y": row["y"]}
                     for row in connection.execute("SELECT node_id, x, y FROM graph_positions")}
        user_links = [dict(row) for row in connection.execute("SELECT * FROM graph_links ORDER BY created_at")]

    settings = graph_settings(store)
    assigned_rules = list_node_rule_sets(store)
    nodes = {}
    edges = {}
    topic_articles = defaultdict(set)
    for index, article in enumerate(articles):
        url = article["url"]
        sources = extractions.get(url, {})
        if not sources:
            continue
        source = sources.get("brave") or sources.get("lightpanda") or next(iter(sources.values()))
        news = source["newsArticle"]
        meta = source["trafilatura"]
        merged = merge_enrichment(sources)
        article_key = node_id("article", url)
        nodes[article_key] = {
            "id": article_key, "kind": "article",
            "label": news.get("headline") or meta.get("title") or url,
            "description": (news.get("description") or meta.get("excerpt") or "")[:500],
            "context": (news.get("articleBody") or meta.get("text") or "")[:1700],
            "url": url, "date": news.get("datePublished") or meta.get("date"),
            "publisher": display_publisher(news.get("publisher") or meta.get("source-hostname")),
            "status": article["status"], "sources": sorted(sources),
            "projectionPaths": settings["paths"].get(article_key, DEFAULT_PROJECTIONS["article"]),
            "position": positions.get(article_key, {"x": 60, "y": 100 + index * 185}),
        }
        for kind, entries, size in (("topic", merged.get("topics", []), topic_limit),
                                    ("entity", merged.get("entities", []), entity_limit)):
            for entry in entries[:size]:
                label = str(entry.get("label") if kind == "topic" else entry.get("text") or "").strip()
                if not label:
                    continue
                entity_type = entry.get("type", "entity") if kind == "entity" else "topic"
                target = node_id(kind, f"{entity_type}:{identity(label)}")
                if target not in nodes:
                    nodes[target] = {
                        "id": target, "kind": kind, "label": label,
                        "entityType": entity_type, "description": "",
                        "context": "", "articleCount": 0, "sources": [], "articleRefs": [],
                        "projectionPaths": settings["paths"].get(target, DEFAULT_PROJECTIONS[kind]),
                        "position": positions.get(target, {"x": 540 if kind == "topic" else 1020,
                                                          "y": 80 + sum(1 for n in nodes.values() if n["kind"] == kind) * 117}),
                    }
                nodes[target]["articleCount"] += 1
                nodes[target]["articleRefs"].append({
                    "url": url, "title": nodes[article_key]["label"],
                    "publisher": nodes[article_key]["publisher"],
                    "articleSources": entry.get("articleSources", []),
                })
                sample = nodes[article_key]["description"] or nodes[article_key]["context"][:380]
                reference = f"{nodes[article_key]['label']}: {sample}"
                if len(nodes[target]["context"]) < 1900:
                    nodes[target]["context"] = (nodes[target]["context"] + "\n" + reference).strip()[:1900]
                nodes[target]["sources"] = sorted(set(nodes[target]["sources"] + entry.get("articleSources", [])))
                score = entry.get("score") if kind == "topic" else entry.get("confidence")
                key = f"observation:{article_key}:{target}"
                edges[key] = {
                    "id": key, "source": article_key, "target": target,
                    "kind": "observation", "label": "tema" if kind == "topic" else "mención",
                    "score": score, "articleSources": entry.get("articleSources", []),
                    "editable": False,
                }
                if kind == "topic":
                    topic_articles[target].add(article_key)

    for topic, article_ids in topic_articles.items():
        ordered = sorted(article_ids)
        for left_index, left in enumerate(ordered):
            for right in ordered[left_index + 1:]:
                key = f"overlap:{left}:{right}"
                edge = edges.setdefault(key, {
                    "id": key, "source": left, "target": right, "kind": "overlap",
                    "label": "tema compartido", "topics": [], "editable": False,
                })
                edge["topics"].append(nodes[topic]["label"])

    for index, custom in enumerate(settings["custom"]):
        identifier = custom["id"]
        nodes[identifier] = {
            "id": identifier, "kind": "custom", "label": custom["label"],
            "description": custom["description"],
            "context": custom["description"],
            "document": custom["document"],
            "projectionPaths": settings["paths"].get(identifier, custom["projectionPaths"] or DEFAULT_PROJECTIONS["custom"]),
            "sources": [], "articleCount": 0,
            "position": positions.get(identifier, {"x": 70, "y": 70 + index * 190}),
        }

    automatic_banks = default_article_banks(store)
    available_banks = {bank["id"]: bank for bank in list_rule_sets(store)}
    for node in nodes.values():
        if node["kind"] == "custom":
            flow = node.get("document", {}).get("flow", {})
            node["flowRole"] = flow.get("role")
            node["flow"] = flow
        specific = assigned_rules.get(node["id"], [])
        active = {pack["id"] for pack in specific}
        automatic = [
            {**bank, "autoAssigned": True} for bank in automatic_banks
            if node["kind"] == "article" and bank["id"] not in active
        ]
        processor_rule_id = node.get("flow", {}).get("ruleSetId")
        if node.get("flowRole") == "processor" and processor_rule_id in available_banks and processor_rule_id not in active:
            automatic.append({**available_banks[processor_rule_id], "flowPreset": True})
        node["ruleSets"] = specific + automatic

    for item in user_links:
        if item["source_id"] not in nodes or item["target_id"] not in nodes:
            continue
        edges[f"question:{item['id']}"] = {
            "id": f"question:{item['id']}",
            "source": item["source_id"], "target": item["target_id"],
            "kind": "question", "relationType": item["relation_type"],
            "label": item["relation_type"].replace("_", " "),
            "question": item["question"], "threshold": item["threshold"],
            "score": item["score"], "decision": item["decision"],
            "status": item["status"], "evidence": item["evidence"],
            "reviewed": bool(item["reviewed"]), "updatedAt": item["updated_at"],
            "answerType": item["answer_type"],
            "rules": deserialize(item["rules_json"], []),
            "ruleResults": deserialize(item["rule_results_json"], []),
            "ruleSetId": item["rule_set_id"],
            "mode": item["combine_mode"],
            "criteria": deserialize(item["criteria_json"], {}),
            "sourcePaths": deserialize(item["source_paths_json"], []),
            "targetPaths": deserialize(item["target_paths_json"], []),
            "influence": item["influence"], "templateId": item["template_id"],
            "chosenLabel": item["chosen_label"],
            "probabilities": deserialize(item["probabilities_json"], {}),
            "modelAnswer": deserialize(item["model_answer_json"], {}),
            "batchId": item["batch_id"], "modelName": item["model_name"],
            "evaluatedAt": item["evaluated_at"],
            "weight": (round((1 - item["score"] if item["answer_type"] == "noul" and item["chosen_label"] == "false" else item["score"]) * item["influence"], 4)
                       if item["score"] is not None else None),
            "editable": True,
        }
    from .flow import route_summaries
    routes, runs_by_processor = route_summaries(store)
    for route in routes:
        if route["source"] in nodes and route["target"] in nodes:
            edges[route["id"]] = {**route, "kind": "route", "label": route["matchValue"], "editable": False}
    for processor_id, runs in runs_by_processor.items():
        for run in runs:
            if processor_id in nodes and run["articleId"] in nodes:
                result = run["result"]
                edge_id = f"flowrun:{run['articleId']}:{processor_id}"
                edges[edge_id] = {
                    "id": edge_id, "kind": "flowrun", "source": run["articleId"],
                    "target": processor_id, "label": "evaluación", "score": result.get("score"),
                    "status": result.get("decision"), "decision": result.get("decision"),
                    "ruleResults": result.get("ruleResults", []), "editable": False,
                }
    return {"nodes": list(nodes.values()), "edges": list(edges.values()),
            "counts": {"articles": sum(n["kind"] == "article" for n in nodes.values()),
                       "topics": sum(n["kind"] == "topic" for n in nodes.values()),
                       "entities": sum(n["kind"] == "entity" for n in nodes.values()),
                       "questions": len(user_links),
                       "custom": sum(n["kind"] == "custom" for n in nodes.values())},
            "templates": settings["templates"], "ruleSets": list_rule_sets(store)}
