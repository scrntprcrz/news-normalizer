import uuid

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator

from .graph import graph_from_store
from .rule_sets import (
    attach_rule_set, create_rule_relation, delete_rule_set, detach_rule_set,
    list_rule_sets, put_rule_set, save_rule_results, update_rule_relation,
    rebind_rule_relation, update_bank_automatic,
)
from .graph_storage import (
    create_question, create_question_batch, delete_custom_node, delete_question, delete_template,
    list_templates, put_custom_node, put_template, review_question,
    save_decision, save_positions, save_projection, update_question,
)

router = APIRouter(prefix="/osint", tags=["OSINT"])


class GraphPosition(BaseModel):
    id: str = Field(min_length=3, max_length=100)
    x: float = Field(ge=-50000, le=50000)
    y: float = Field(ge=-50000, le=50000)


class QuestionParameters(BaseModel):
    relationType: str = Field(default="related_to", min_length=2, max_length=50)
    question: str = Field(min_length=8, max_length=2000)
    threshold: float = Field(default=0.70, ge=0.05, le=0.99)
    influence: float = Field(default=1.0, ge=0.1, le=3.0)
    answerType: str = "noul"
    criteria: dict[str, str] | list[str] = Field(default_factory=dict)
    sourcePaths: list[str] = Field(default_factory=list, max_length=20)
    targetPaths: list[str] = Field(default_factory=list, max_length=20)
    templateId: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def validate_question(self):
        if self.answerType not in {"noul", "choice", "score"}:
            raise ValueError("Respuesta admitida: noul, choice o score.")
        if self.answerType in {"choice", "score"} and len(self.criteria) < 2:
            raise ValueError("Las opciones deben contener al menos dos valores.")
        for path in self.sourcePaths + self.targetPaths:
            if not path.strip() or len(path) > 180:
                raise ValueError("Las rutas deben ser cortas y no estar vacías.")
        return self


class Question(QuestionParameters):
    source: str = Field(min_length=3, max_length=100)
    target: str = Field(min_length=3, max_length=100)


class QuestionEdit(QuestionParameters):
    pass


class QuestionBatch(QuestionParameters):
    source: str = Field(min_length=3, max_length=100)
    targets: list[str] = Field(min_length=1, max_length=100)


class Decision(BaseModel):
    score: float = Field(ge=0, le=1)
    decision: str
    evidence: str = Field(default="", max_length=14000)
    chosenLabel: str | None = Field(default=None, max_length=200)
    probabilities: dict[str, float] = Field(default_factory=dict)
    modelName: str = Field(default="kevala/laya-wasm", max_length=150)
    modelAnswer: dict = Field(default_factory=dict)


class Review(BaseModel):
    accepted: bool


class CustomNode(BaseModel):
    label: str = Field(min_length=2, max_length=180)
    description: str = Field(default="", max_length=1500)
    document: dict = Field(default_factory=dict)
    projectionPaths: list[str] = Field(default_factory=list, max_length=20)


class Projection(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=20)


class QuestionTemplate(QuestionParameters):
    name: str = Field(min_length=2, max_length=120)


class DeleteResult(BaseModel):
    ok: bool


class RuleDefinition(BaseModel):
    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-zA-Z0-9_-]+$")
    type: str = "noul"
    instructions: str = Field(min_length=8, max_length=1800)
    criteria: dict[str, str] | list[str] = Field(default_factory=dict)
    sourcePaths: list[str] = Field(default_factory=list, max_length=12)
    targetPaths: list[str] = Field(default_factory=list, max_length=12)
    threshold: float = Field(default=0.65, ge=0.05, le=0.99)
    weight: float = Field(default=1.0, ge=0.1, le=5.0)
    required: bool = False
    accept: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def verify_rule(self):
        if self.type not in {"noul", "choice", "score"}:
            raise ValueError("Tipo de pregunta inválido.")
        if self.type in {"choice", "score"} and len(self.criteria) < 2:
            raise ValueError("choice y score requieren al menos dos opciones.")
        for path in self.sourcePaths + self.targetPaths:
            if not path.strip() or len(path) > 180:
                raise ValueError("Ruta JSON inválida.")
        options = (self.criteria if isinstance(self.criteria, list) else list(self.criteria))
        if self.type in {"choice", "score"} and any(value not in options for value in self.accept):
            raise ValueError("Las respuestas aceptadas deben estar en criteria.")
        if self.type == "noul" and any(value not in {"true", "false"} for value in self.accept):
            raise ValueError("Respuesta noul inválida.")
        return self


class RuleSetPayload(BaseModel):
    name: str = Field(min_length=3, max_length=130)
    description: str = Field(default="", max_length=400)
    rules: list[RuleDefinition] = Field(min_length=1, max_length=16)
    passThreshold: float = Field(default=0.7, ge=0.05, le=0.99)
    weight: float = Field(default=1.0, ge=0.1, le=3.0)
    mode: str = "weighted"
    category: str = Field(default="Personalizadas", min_length=2, max_length=65)
    tags: list[str] = Field(default_factory=list, max_length=18)
    autoAssignArticles: bool = False

    @model_validator(mode="after")
    def verify_set(self):
        if self.mode not in {"weighted", "all", "any"}:
            raise ValueError("Modo inválido: weighted, all, any.")
        if len({rule.id for rule in self.rules}) != len(self.rules):
            raise ValueError("Cada pregunta debe tener un id diferente.")
        return self


class AttachRuleSet(RuleSetPayload):
    ruleSetId: str = Field(min_length=3, max_length=100)


class RuleRelation(AttachRuleSet):
    source: str = Field(min_length=3, max_length=100)
    target: str = Field(min_length=3, max_length=100)


class RuleRelationBatch(AttachRuleSet):
    source: str = Field(min_length=3, max_length=100)
    targets: list[str] = Field(min_length=1, max_length=100)


class RuleResults(Decision):
    ruleResults: list[dict] = Field(min_length=1, max_length=16)


def store_for(request: Request):
    return request.app.state.store


def check_nodes(request, identifiers):
    graph = graph_from_store(store_for(request), limit=200, topic_limit=20, entity_limit=20)
    available = {node["id"] for node in graph["nodes"]}
    if any(identifier not in available for identifier in identifiers):
        raise HTTPException(422, "Alguno de los nodos ya no está disponible en el grafo.")
    return graph


def question_args(data):
    return {
        "relation_type": data.relationType,
        "question": data.question,
        "threshold": data.threshold,
        "answer_type": data.answerType,
        "criteria": data.criteria,
        "source_paths": data.sourcePaths,
        "target_paths": data.targetPaths,
        "influence": data.influence,
        "template_id": data.templateId,
    }


@router.get("/graph")
def read_graph(request: Request, limit: int = Query(default=100, ge=1, le=200),
               topics: int = Query(default=8, ge=1, le=20),
               entities: int = Query(default=7, ge=1, le=20)):
    return graph_from_store(store_for(request), limit, topics, entities)


@router.get("/node-data")
def node_data(request: Request, nodeId: str):
    graph = check_nodes(request, [nodeId])
    node = next(item for item in graph["nodes"] if item["id"] == nodeId)
    if node["kind"] == "article":
        article = store_for(request).get_article(node["url"])
        sources = article["sources"]
        return {"node": node, "article": article, "sources": sources,
                "brave": sources.get("brave", {}),
                "lightpanda": sources.get("lightpanda", {}),
                "preferred": sources.get("brave") or sources.get("lightpanda") or {},
                "mergedNlp": article["mergedNlp"]}
    if node["kind"] == "custom":
        return {"node": node, "profile": node["document"], "document": node["document"]}
    return {"node": node, "value": node["label"],
            "relatedArticles": node.get("articleRefs", [])}


@router.get("/templates")
def read_templates(request: Request):
    return {"items": list_templates(store_for(request))}


@router.post("/templates", status_code=201)
def new_template(request: Request, template: QuestionTemplate):
    return put_template(store_for(request), template.name, template.relationType,
                        template.answerType, template.question, template.criteria,
                        template.sourcePaths, template.targetPaths,
                        template.threshold, template.influence)


@router.put("/templates/{identifier}")
def edit_template(request: Request, identifier: str, template: QuestionTemplate):
    if identifier not in {item["id"] for item in list_templates(store_for(request))}:
        raise HTTPException(404, "Plantilla no encontrada.")
    return put_template(store_for(request), template.name, template.relationType,
                        template.answerType, template.question, template.criteria,
                        template.sourcePaths, template.targetPaths,
                        template.threshold, template.influence, identifier)


@router.delete("/templates/{identifier}")
def remove_template(request: Request, identifier: str):
    if not delete_template(store_for(request), identifier):
        raise HTTPException(404, "Plantilla no encontrada.")
    return {"ok": True}


@router.post("/nodes", status_code=201)
def new_custom_node(request: Request, node: CustomNode):
    return put_custom_node(store_for(request), node.label, node.description,
                           node.document, node.projectionPaths)


@router.put("/nodes/{identifier}")
def edit_custom_node(request: Request, identifier: str, node: CustomNode):
    if identifier not in {item["id"] for item in check_nodes(request, [identifier])["nodes"]}:
        raise HTTPException(404, "Nodo no encontrado.")
    try:
        return put_custom_node(store_for(request), node.label, node.description,
                               node.document, node.projectionPaths, identifier)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.delete("/nodes/{identifier}")
def remove_custom_node(request: Request, identifier: str):
    if not delete_custom_node(store_for(request), identifier):
        raise HTTPException(404, "Nodo personalizado no encontrado.")
    return {"ok": True}


@router.put("/nodes/{identifier}/projection")
def update_projection(request: Request, identifier: str, projection: Projection):
    check_nodes(request, [identifier])
    return save_projection(store_for(request), identifier, projection.paths)


@router.post("/positions")
def update_positions(request: Request, positions: list[GraphPosition]):
    if len(positions) > 500:
        raise HTTPException(422, "Hasta 500 posiciones por solicitud.")
    return save_positions(store_for(request), [position.model_dump() for position in positions])


@router.post("/questions", status_code=201)
def add_question(request: Request, question: Question):
    if question.source == question.target:
        raise HTTPException(422, "Selecciona dos nodos diferentes.")
    check_nodes(request, [question.source, question.target])
    return create_question(store_for(request), question.source, question.target, **question_args(question))


@router.post("/questions/batch", status_code=201)
def add_question_batch(request: Request, batch: QuestionBatch):
    targets = [identifier for identifier in dict.fromkeys(batch.targets) if identifier != batch.source]
    if not targets:
        raise HTTPException(422, "Selecciona al menos un nodo destino diferente.")
    check_nodes(request, [batch.source, *targets])
    batch_id = f"batch:{uuid.uuid4().hex}"
    return create_question_batch(store_for(request), batch.source, targets,
                                 **question_args(batch), batch_id=batch_id)


@router.put("/questions/{identifier}")
def edit_question(request: Request, identifier: str, question: QuestionEdit):
    if not update_question(store_for(request), identifier, **question_args(question)):
        raise HTTPException(404, "Relación no encontrada.")
    return {"ok": True}


@router.post("/questions/{identifier}/decision")
def update_decision(request: Request, identifier: str, decision: Decision):
    if decision.decision not in {"supported", "not_supported", "uncertain", "classified"}:
        raise HTTPException(422, "Decisión inválida.")
    if not save_decision(store_for(request), identifier, decision.score,
                         decision.decision, decision.evidence,
                         decision.chosenLabel, decision.probabilities,
                         decision.modelName, decision.modelAnswer):
        raise HTTPException(404, "Relación no encontrada.")
    return {"ok": True}


@router.post("/questions/{identifier}/review")
def review_decision(request: Request, identifier: str, review: Review):
    if not review_question(store_for(request), identifier, review.accepted):
        raise HTTPException(404, "Relación no encontrada.")
    return {"ok": True}


@router.delete("/questions/{identifier}")
def remove_question(request: Request, identifier: str):
    if not delete_question(store_for(request), identifier):
        raise HTTPException(404, "Relación no encontrada.")
    return {"ok": True}


@router.get("/rule-sets")
def get_rule_sets(request: Request):
    return {"items": list_rule_sets(store_for(request))}


@router.post("/rule-sets", status_code=201)
def create_rule_set(request: Request, rules: RuleSetPayload):
    return put_rule_set(store_for(request), rules)


@router.put("/rule-sets/{identifier}")
def edit_rule_set(request: Request, identifier: str, rules: RuleSetPayload):
    if identifier not in {item["id"] for item in list_rule_sets(store_for(request))}:
        raise HTTPException(404, "Plantilla no encontrada.")
    return put_rule_set(store_for(request), rules, identifier)


@router.delete("/rule-sets/{identifier}")
def remove_rule_set(request: Request, identifier: str):
    if not delete_rule_set(store_for(request), identifier):
        raise HTTPException(422, "No se puede eliminar una plantilla base o inexistente.")
    return {"ok": True}


@router.put("/nodes/{identifier}/rule-sets/{bank_id}")
def attach_rules(request: Request, identifier: str, bank_id: str, rules: RuleSetPayload):
    check_nodes(request, [identifier])
    if bank_id not in {item["id"] for item in list_rule_sets(store_for(request))}:
        raise HTTPException(422, "La plantilla no existe en el banco.")
    return attach_rule_set(store_for(request), identifier, rules, bank_id)


@router.delete("/nodes/{identifier}/rule-sets/{bank_id}")
def detach_rules(request: Request, identifier: str, bank_id: str):
    if not detach_rule_set(store_for(request), identifier, bank_id):
        raise HTTPException(404, "Plantilla no vinculada al nodo.")
    return {"ok": True}


@router.post("/relations", status_code=201)
def create_relation(request: Request, relation: RuleRelation):
    if relation.source == relation.target:
        raise HTTPException(422, "Selecciona nodos diferentes.")
    check_nodes(request, [relation.source, relation.target])
    return create_rule_relation(store_for(request), relation.source, relation.target, relation)


@router.post("/relations/batch", status_code=201)
def create_relations_batch(request: Request, relation: RuleRelationBatch):
    targets = list(dict.fromkeys(target for target in relation.targets if target != relation.source))
    check_nodes(request, [relation.source, *targets])
    return {"ids": [create_rule_relation(store_for(request), relation.source, target, relation)["id"]
                    for target in targets], "count": len(targets)}


@router.put("/relations/{identifier}")
def edit_relation(request: Request, identifier: str, relation: AttachRuleSet):
    if not update_rule_relation(store_for(request), identifier, relation):
        raise HTTPException(404, "Relación de preguntas no encontrada.")
    return {"ok": True}


@router.post("/relations/{identifier}/decision")
def decide_relation(request: Request, identifier: str, result: RuleResults):
    if result.decision not in {"supported", "not_supported", "uncertain"}:
        raise HTTPException(422, "Decisión inválida.")
    if not save_rule_results(store_for(request), identifier, result.ruleResults):
        raise HTTPException(404, "Relación no encontrada.")
    if not save_decision(store_for(request), identifier, result.score, result.decision,
                         result.evidence, result.chosenLabel, result.probabilities,
                         result.modelName, result.modelAnswer):
        raise HTTPException(404, "Relación no encontrada.")
    return {"ok": True}


class RelationNodes(BaseModel):
    source: str = Field(min_length=3, max_length=100)
    target: str = Field(min_length=3, max_length=100)


@router.put("/relations/{identifier}/nodes")
def change_relation_nodes(request: Request, identifier: str, pair: RelationNodes):
    if pair.source == pair.target:
        raise HTTPException(422, "Selecciona dos nodos diferentes.")
    check_nodes(request, [pair.source, pair.target])
    if not rebind_rule_relation(store_for(request), identifier, pair.source, pair.target):
        raise HTTPException(404, "Relación no encontrada.")
    return {"ok": True}


class BankAutomatic(BaseModel):
    enabled: bool


@router.patch("/rule-sets/{identifier}/automatic")
def update_automatic_bank(request: Request, identifier: str, payload: BankAutomatic):
    if not update_bank_automatic(store_for(request), identifier, payload.enabled):
        raise HTTPException(404, "Banco no encontrado.")
    return {"ok": True, "autoAssignArticles": payload.enabled}


class FlowRunPayload(BaseModel):
    processorId: str = Field(min_length=3, max_length=120)
    articleId: str = Field(min_length=3, max_length=120)
    ruleSetId: str = Field(min_length=3, max_length=120)
    result: dict


@router.post("/flows/presets/{name}", status_code=201)
def add_flow_preset(request: Request, name: str):
    from .flow import create_flow_preset
    try:
        return create_flow_preset(store_for(request), name)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/flows")
def read_flow_routes(request: Request):
    from .flow import route_summaries
    routes, runs = route_summaries(store_for(request))
    return {"routes": routes, "runs": runs}


@router.post("/flows/runs")
def add_flow_run(request: Request, payload: FlowRunPayload):
    from .flow import save_flow_result
    graph = check_nodes(request, [payload.processorId, payload.articleId])
    if next(node for node in graph["nodes"] if node["id"] == payload.articleId)["kind"] != "article":
        raise HTTPException(422, "El origen debe ser una noticia.")
    try:
        return save_flow_result(store_for(request), payload.processorId, payload.articleId,
                                payload.ruleSetId, payload.result)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
