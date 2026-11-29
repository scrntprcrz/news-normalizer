# Contrato del grafo OSINT — v11.1

## Principio de funcionamiento

El backend crea automáticamente nodos y relaciones observadas desde SQLite. El navegador no necesita Laya para dibujar menciones ni temas compartidos. Laya solamente evalúa preguntas configuradas por el usuario y guarda sus respuestas sin modificar la fuente.

Los objetos de `GET /osint/graph` son **proyecciones ligeras** para Vue Flow. El JSON original de una noticia no se duplica en el nodo del grafo; está accesible por `GET /osint/node-data?nodeId=...`.

## Estructura real de un nodo de artículo

```json
{
  "id": "article:<identificador_estable>",
  "kind": "article",
  "label": "Renovación del estado de excepción",
  "description": "Resumen textual disponible",
  "context": "Fragmento del cuerpo del artículo",
  "url": "https://medio.example/noticia",
  "date": "2026-11-11",
  "publisher": "Medio de ejemplo",
  "sources": ["brave", "lightpanda"],
  "projectionPaths": [
    "brave.newsArticle.headline",
    "mergedNlp.topics"
  ],
  "ruleSets": [],
  "position": { "x": 60, "y": 100 }
}
```

El `node-data` de ese artículo devuelve `node`, `article`, `sources`, `brave`, `lightpanda`, `preferred` y `mergedNlp`, permitiendo usar `lodash.get` sobre claves como `brave.newsArticle.description`, `lightpanda.trafilatura.text` o `mergedNlp.topics[0].label`.

## Estructura real de un nodo topic

```json
{
  "id": "topic:<identificador_estable>",
  "kind": "topic",
  "label": "estado de excepción",
  "entityType": "topic",
  "context": "Título y fragmento de noticias donde aparece",
  "articleCount": 2,
  "articleRefs": [
    {
      "url": "https://medio.example/noticia-a",
      "title": "Noticia A",
      "publisher": "Medio A",
      "articleSources": ["brave"]
    }
  ],
  "sources": ["brave", "lightpanda"],
  "projectionPaths": ["node.label", "node.context", "node.articleRefs"],
  "ruleSets": [],
  "position": { "x": 540, "y": 80 }
}
```

Los topics se unifican si sus nombres coinciden después de normalizar mayúsculas, tildes y espacios. `provincias de Ecuador` y `ocho provincias de Ecuador` **no son idénticos** y no deben fusionarse automáticamente. Relacionarlos semánticamente requiere una pregunta o una etapa separada de candidatos.

El `node-data` del topic devuelve `node`, `value` y `relatedArticles`. Para las preguntas entre topic y noticia, los campos de la noticia deben apuntar a `brave.*`, `lightpanda.*`, `preferred.*` o `mergedNlp.*`.

## Estructura real de un nodo personal

```json
{
  "id": "custom:<identificador>",
  "kind": "custom",
  "label": "Mi actividad harinera",
  "description": "Industria alimentaria en Ecuador",
  "document": {
    "role": "Harinero",
    "sector": "Producción de harina",
    "interests": ["trigo", "electricidad", "transporte"],
    "location": "Ecuador"
  },
  "projectionPaths": ["profile.role", "profile.interests"],
  "ruleSets": []
}
```

En `node-data`, el documento personal se expone como `profile`, así que `profile.role` y `profile.interests` funcionan como rutas.

## Tres clases de aristas

**Observación automática** — artículo a topic o entidad:

```json
{
  "id": "observation:article:a:topic:t",
  "source": "article:a",
  "target": "topic:t",
  "kind": "observation",
  "label": "tema",
  "score": 0.54,
  "articleSources": ["brave"],
  "editable": false
}
```

**Tema compartido automático** — artículo a artículo:

```json
{
  "id": "overlap:article:a:article:b",
  "source": "article:a",
  "target": "article:b",
  "kind": "overlap",
  "label": "tema compartido",
  "topics": ["estado de excepción"],
  "editable": false
}
```

**Pregunta evaluable** — nodos A y B, uno o varios filtros Laya:

```json
{
  "id": "question:<identificador>",
  "source": "custom:harinero",
  "target": "article:a",
  "kind": "question",
  "answerType": "bundle",
  "question": "Impacto para mi actividad",
  "threshold": 0.7,
  "influence": 1.5,
  "score": null,
  "status": "unreviewed",
  "ruleSetId": "bank:impacto",
  "mode": "weighted",
  "rules": [],
  "ruleResults": [],
  "evidence": "",
  "editable": true
}
```

`score` de la unión es la agregación de las preguntas; `influence` controla el peso visual y no es una probabilidad. Una pregunta guardada puede existir con `score: null` hasta ser evaluada.

## Formato del banco de preguntas

```json
{
  "id": "bank:impacto",
  "name": "Impacto para mi actividad",
  "description": "Evaluar posibles efectos sobre el perfil",
  "mode": "weighted",
  "passThreshold": 0.7,
  "weight": 1.5,
  "rules": [
    {
      "id": "afecta",
      "type": "noul",
      "instructions": "¿Los hechos de $GET_KEY afectan a $A?",
      "criteria": {},
      "sourcePaths": ["profile.role", "profile.interests"],
      "targetPaths": ["preferred.newsArticle.description", "mergedNlp.topics"],
      "threshold": 0.65,
      "weight": 2,
      "required": true,
      "accept": ["true"]
    },
    {
      "id": "impacto",
      "type": "choice",
      "instructions": "¿Qué tipo de impacto expresa B?",
      "criteria": {
        "beneficio": "potencial beneficio relacionado con la actividad",
        "perjuicio": "riesgo o coste relacionado con la actividad",
        "incierto": "no hay evidencia suficiente"
      },
      "sourcePaths": ["profile.sector"],
      "targetPaths": ["preferred.newsArticle.articleBody"],
      "threshold": 0.55,
      "weight": 1,
      "required": false,
      "accept": ["beneficio", "perjuicio"]
    }
  ]
}
```

Las instrucciones admiten `$A`, `$B`, `$GET_KEY`, `{{A.profile.role}}` y `{{B.preferred.newsArticle.headline}}`. Para `score` el contrato requiere `criteria` con al menos dos opciones. El resultado incluye `ruleResults`, cada respuesta, su `score`, `pass`, `label`, `probabilities` y la evidencia empleada.

## Visualización

En v11.1 las capas de artículos, topics, entidades, observaciones, compartidos y preguntas están activadas por defecto. En enfoque, al seleccionar un artículo, se incluyen sus topics y noticias enlazadas; al seleccionar un topic, se incluyen sus noticias. Los filtros solo afectan la visualización: **no borran datos ni aristas de SQLite**.
