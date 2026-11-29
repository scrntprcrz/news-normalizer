# Contrato del grafo de clasificación v12

## Documentos

- **Noticia:** nodo respaldado por su URL. Su documento completo incluye `brave`, `lightpanda`, `preferred`, `mergedNlp` y los objetos originales por proveedor.
- **Topic y entidad:** nodos derivados de NLP. Las menciones y coincidencias de temas no necesitan Laya ni esperan preguntas.
- **Procesador:** nodo personalizado con `document.flow.role = processor`, `ruleSetId` y `answerRuleId`. Define qué plantilla se aplica y qué pregunta determina la ruta de salida. Puede almacenar contexto adicional, como el país o la empresa que se investiga.
- **Destino:** nodo personalizado con `document.flow.role = terminal`. No evalúa; visualiza coincidencias filtradas y permite abrir las noticias que llegaron por una ruta.

## Plantilla

Contiene `category`, `tags`, `autoAssignArticles`, `rules`, `mode`, `passThreshold` y `weight`. Cada regla mantiene `type`, `instructions`, `sourcePaths`, `targetPaths`, `criteria`, `accept`, `threshold`, `weight` y `required`. En la evaluación de circuitos el documento del procesador es A y el de la noticia es B.

## Ejecución

Cada noticia evaluada por un procesador y una plantilla tiene una fila en `graph_flow_runs`, identificada por `processor_id`, `article_id` y `rule_set_id`. Contiene la respuesta conjunta y las respuestas individuales. La tabla `graph_flow_routes` define desde qué procesador a qué destino apunta un determinado `answer_value` de `rule_id` y con qué umbral.

La interfaz construye los enlaces `flowrun` entre noticia y procesador y los enlaces `route` entre procesador y destino. Los enlaces no alteran la tabla de enlaces de preguntas que ya existía. Si falla una pregunta obligatoria, las rutas de clasificación positiva no reciben esa noticia. Las salidas negativas o indeterminadas pueden mostrar coincidencias de esas opciones específicas, sin presentarlas como evidencia de una clasificación política positiva.

## Evaluación responsable

No existe una relación lógica automática entre “noticia sobre un presidente” y “de derecha”. La ideología de una persona, un partido, la orientación histórica de una publicación y el encuadre de un artículo son dimensiones diferentes. Las respuestas del modelo son resultados de inferencia sujetos a revisión, no hechos confirmados.
