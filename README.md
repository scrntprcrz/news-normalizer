# News Normalizer v11.1 — OSINT: conexiones observadas y preguntas de Laya

Proyecto local con **FastAPI + SQLite + Lightpanda + extensión Brave MV2 + Newspaper4k + Trafilatura + spaCy/GLiNER/RapidFuzz/KeyBERT**. La interfaz de resultados usa **Vite, Vue 3, Tailwind, Vue Flow y Kevala/Laya WASM**. No requiere APIs comerciales.

## Corrección de conexiones de v11.1

- Las conexiones **noticia → topic / entidad** y **noticia → noticia por tema compartido** se muestran de entrada; antes estaban ocultas por filtros predeterminados.
- El modo **Enfoque** no rellena el canvas con noticias desconectadas: presenta el nodo elegido, sus menciones, temas y noticias realmente relacionadas.
- El inspector distingue conexiones registradas de las visibles; ninguna relación automática exige Laya.
- El backend, SQLite, banco de preguntas, cola, WebSockets y extensión Brave permanecen intactos.
- Consulta [GRAPH_CONTRACT.md](GRAPH_CONTRACT.md) para ver ejemplos del JSON real de los nodos, aristas y plantillas.

## Qué cambia respecto a v10

- **Se recupera el explorador y el inspector** de noticias, similares a la v9. El inspector tiene pestañas claras: Resumen, Preguntas, Claves, Uniones y JSON.
- **Vista Enfoque**: presenta un nodo con sus vecinos y evita que cientos de nodos queden diminutos. La vista Todos sigue disponible. El drag & drop de posiciones en Todos persiste en SQLite; las posiciones en Enfoque son temporales para investigar sin reordenar todo el grafo.
- **Banco de preguntas arrastrable**: puedes arrastrar una plantilla sobre un nodo o seleccionarlo y pulsar Añadir. Se guarda una copia editable de las preguntas en ese nodo.
- **Varias preguntas por unión**: cada una tiene tipo `noul`, `choice` o `score`, claves A/B, opciones, respuestas que permiten pasar, umbral y peso. Hay un umbral y un peso para la unión completa.
- **Navegador de rutas JSON**: elige claves de forma visual y previsualiza valores. También admite rutas manuales de `lodash.get` con puntos e índices de arrays.
- **Laya por decisión**: no sobrescribe ni los campos de la noticia ni los resultados NLP. Cada pregunta guarda su respuesta y las rutas empleadas; el conjunto produce `pasa`, `no_pasa` o `incierto`.
- **Cadena de paso condicional**: desde un nodo con plantillas asignadas, «Evaluar y propagar a vecinos» crea/evalúa relaciones hacia noticias o entidades relacionadas por el NLP y solo continúa desde hijos cuyas uniones pasan. Por seguridad de recursos limita el recorrido a 40 relaciones y 3 niveles. Para nodos propios sin vecinos, evalúa hasta 20 noticias.
- **Compatible con v10**: conserva noticias, SQLite, extensión Brave, endpoints de cola y los links de una sola pregunta. Agrega nuevas tablas y campos sin borrarlos.

## Cómo se utiliza

1. En `/results`, selecciona una noticia, topic o nodo propio desde el explorador. Verás sus datos y relaciones en el inspector derecho.
2. Abre el **Banco** izquierdo. Arrastra una plantilla sobre el nodo del grafo, o selecciona el nodo y pulsa **Añadir al nodo**.
3. En la pestaña **Preguntas** del inspector, edita las preguntas que tendrá **ese nodo**. No se altera la plantilla del banco ni otros nodos que la usen.
4. Pulsa **Usar en unión**; selecciona nodo B o activa **Cruzar contra un conjunto** (por ejemplo, todas las noticias). Puedes guardar las uniones sin evaluarlas y ejecutarlas después.
5. Selecciona una arista; en el inspector verás sus preguntas, probabilidades, umbrales, pesos y evidencia. Pulsa **Evaluar con Laya** y revisa/acepta/rechaza el resultado. En «Editar preguntas de esta unión» también puedes cambiar los nodos A y B; la evaluación anterior se invalida.
6. Para procesar la cadena, pulsa **Evaluar y propagar a vecinos** desde el nodo con preguntas asignadas. Cuando una unión no pasa, la evaluación no sigue hacia ese hijo.

### Pipeline

```text
URLs → Lightpanda o Brave → Newspaper4k + Trafilatura → NewsArticle + NLP
                                                              │
                                              SQLite / nodos y documentos
                                                              │
                                      Banco de plantillas → Nodo A
                                                              │
                              Reglas con claves JSON A/B → Nodo B o conjunto
                                                              │
                                   Laya WASM, preguntas agrupadas por contexto JSON
                                                              │
                     [Pasa umbral y obligatorias?] ─────── No → Bloqueada
                                    │
                                   Sí
                                    │
                                   Arista → Siguiente hijo (si tiene preguntas)
```

## Formato de reglas entre nodos

Cada plantilla lleva varias preguntas System One. El mismo contrato se guarda como una copia por nodo y como instantánea de cada unión para mantener su historia.

```json
{
  "name": "Impacto sobre un harinero",
  "description": "Filtra y clasifica los efectos relevantes para mi actividad",
  "mode": "weighted",
  "passThreshold": 0.7,
  "weight": 1.5,
  "rules": [
    {
      "id": "me_afecta",
      "type": "noul",
      "instructions": "¿$B afecta a la actividad de $A? Usa $GET_KEY como evidencia, no supongas impactos.",
      "criteria": {},
      "sourcePaths": ["profile.role", "profile.interests"],
      "targetPaths": ["preferred.newsArticle.description", "mergedNlp.topics"],
      "threshold": 0.68,
      "weight": 2,
      "required": true,
      "accept": ["true"]
    },
    {
      "id": "tipo_impacto",
      "type": "choice",
      "instructions": "¿Qué tipo de impacto para la actividad de A describe B?",
      "criteria": {
        "positivo": "beneficio demostrable",
        "negativo": "riesgo o coste demostrable",
        "neutro": "no hay efecto respaldado"
      },
      "sourcePaths": ["profile.sector"],
      "targetPaths": ["preferred.newsArticle.articleBody"],
      "threshold": 0.55,
      "weight": 1,
      "required": false,
      "accept": ["positivo", "negativo"]
    }
  ]
}
```

**Claves:** `sourcePaths` obtiene datos de A, `targetPaths` de B. Las rutas aceptan notación `brave.nlp.topics[0].label`. Dejar una lista vacía hace que use las claves predeterminadas del nodo. En las instrucciones se sustituyen `$A` y `$B` por los nombres de nodos y `$GET_KEY` por los valores seleccionados de B. También puedes usar `{{A.profile.role}}` o `{{B.preferred.newsArticle.headline}}` para sustituir rutas concretas.

### Condiciones de paso

| Campo | Interpretación |
|---|---|
| `type` | `noul` (P verdadero), `choice` (opción), `score` (escala ordinal) |
| `accept` | Respuestas consideradas favorables para **esa** pregunta |
| `threshold` de pregunta | Mínimo de puntuación favorable para que pase |
| `required` | Si falla una pregunta obligatoria, el conjunto no pasa |
| `weight` de pregunta | Peso de esa pregunta dentro de la combinación |
| `mode: weighted` | Media ponderada ≥ `passThreshold` y obligatorias superadas |
| `mode: all` | Todas las preguntas deben pasar y la media superar el umbral |
| `mode: any` | Al menos una debe pasar, respetando obligatorias y umbral general |
| `weight` de unión | Importancia **visual** para grosor de aristas, no es probabilidad |

**Importante:** los porcentajes de Laya son salidas del modelo y requieren calibración y revisión. No deben interpretarse como evidencia de hechos políticos, causas, ideologías ni consecuencias económicas. Guarda los textos y resultados para auditar cada decisión.

## Instalación

Python 3.12 recomendado, Node compatible con Vite 7 (Node 20.19+ o 22.12+).

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[api,nlp]"
python -m spacy download es_core_news_sm
```

**Terminal 1**:

```bash
uvicorn news_normalizer.api:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2**:

```bash
cd web
npm install
npm run dev
```

- Interfaz nueva: `http://127.0.0.1:5173/results`
- Cola y carga de URLs: `http://127.0.0.1:8000/`
- Documentación HTTP: `http://127.0.0.1:8000/docs`
- La extensión Brave MV2 de la v8/v9/v10 continúa funcionando, sin reinstalación.

### Mantener tu base existente

Desde la nueva carpeta, antes de arrancar FastAPI, señala la SQLite real de tu versión anterior:

```bash
export NEWS_DB_PATH="/ruta/absoluta/a/tu/news.sqlite3"
```

Se crean `graph_rule_sets` y `graph_node_rule_sets`, y se agregan campos al registro de aristas; no se modifican las noticias ni sus JSON. Haz una copia de seguridad del archivo SQLite antes de actualizar. También puedes copiar el archivo `data/news.sqlite3` anterior a la nueva carpeta.

## API nueva

| Método | Ruta | Función |
|---|---|---|
| `GET/POST` | `/osint/rule-sets` | Listar y crear plantillas del banco |
| `PUT/DELETE` | `/osint/rule-sets/{id}` | Editar o borrar plantillas personalizadas |
| `PUT` | `/osint/nodes/{id}/rule-sets/{bankId}` | Asignar una copia editable a un nodo |
| `DELETE` | `/osint/nodes/{id}/rule-sets/{bankId}` | Quitar la copia del nodo |
| `POST` | `/osint/relations` | Crear una unión compuesta entre A y B |
| `POST` | `/osint/relations/batch` | Crear hasta 100 uniones compuestas |
| `PUT` | `/osint/relations/{id}` | Editar sus preguntas y anular la evaluación anterior |
| `PUT` | `/osint/relations/{id}/nodes` | Cambiar los nodos A y B de la unión |
| `POST` | `/osint/relations/{id}/decision` | Guardar las respuestas individuales y el resultado conjunto |

Los endpoints v10, `/jobs`, `/ws/queue`, `/ws/extension`, `/extension/result`, `/osint/questions`, `/osint/node-data`, `/article`, `/results`, `/nlp/reprocess` y los demás siguen disponibles.

## Validar

```bash
python -m pip install pytest httpx
python -m pytest -q
cd web
npm run build
```

La inferencia de Kevala se ejecuta en tu navegador, sin servicio comercial. La primera vez descargará el modelo a la caché del navegador; necesitas memoria y espacio para los pesos.

## Referencias de diseño

- [n8n — editor visual](https://docs.n8n.io/courses/level-one/chapter-1/): biblioteca de nodos y configuración contextual.
- [Langflow — editor y componentes](https://docs.langflow.org/concepts-overview): drag & drop y parámetros por componente.
- [Vue Flow](https://vueflow.dev/): canvas, zoom, uniones y editor visual.
- [Kevala / Laya](https://github.com/bvolpato/kevala): `noul`, `choice`, `score` en WASM.

---

## v12: banco catalogado y circuitos de clasificación

La v12 conserva la extracción con Lightpanda y Brave, los JSON de Newspaper4k y Trafilatura, la normalización NewsArticle, spaCy/GLiNER/RapidFuzz/KeyBERT, la cola WebSocket, SQLite, las menciones NLP, los topics compartidos y las preguntas del grafo anterior.

### Banco de preguntas

El panel **Banco** ahora está agrupado por categoría y tiene búsqueda tolerante a errores tipográficos mediante Fuse.js. Busca por nombre, categoría, etiquetas o descripción. Puedes arrastrar una plantilla sobre cualquier nodo, modificar sus preguntas, asignar pesos, escoger respuestas que permiten avanzar y marcarla como **Predeterminada en noticias**. Las predeterminadas se muestran automáticamente en todas las noticias, incluidas las nuevas, sin ejecutar inferencias por el simple hecho de añadirlas.

El catálogo incluye política (detección, encuadre, actos de gobierno, atribución de posturas y lenguaje cargado), relaciones y contraste entre noticias, países, empresas, NVIDIA, regulaciones e impacto económico.

### Circuitos preconfigurados

Desde **Banco → Circuitos** puedes crear:

- **Política:** noticia → procesador con comprobación de contenido político y pregunta de encuadre `choice` → Izquierda / Centro / Derecha / Mixto / No determinable.
- **NVIDIA:** noticia → procesador de relevancia y acción → Producto / Alianza / Finanzas / Regulación / Mención sin acción.
- **Países:** noticia → procesador de efectos sobre Ecuador → Política pública / Economía / Seguridad / Solo mención. Puedes editar el documento del procesador y cambiar el país de referencia.

Los destinos no tienen preguntas. Son nodos visuales con un contador de noticias que superaron las condiciones previas. La ruta se crea como configuración; **solo después de evaluar** aparecen noticias clasificadas. No se fabrican relaciones cuando no hay una respuesta de Laya.

Para evaluar, selecciona un procesador en el grafo, elige la cantidad de noticias y pulsa **Evaluar noticias por este circuito**. El navegador carga Laya WASM bajo demanda, evalúa cada artículo secuencialmente y guarda en SQLite la respuesta por pregunta, probabilidad y decisión conjunta. Selecciona un destino para ver qué artículos llegaron y con qué probabilidad. Se puede repetir la evaluación sin duplicar filas.

La evaluación requiere mantener abierto el frontend porque Laya se ejecuta en tu navegador, no en FastAPI. La instalación de paquetes de NLP no sustituye la carga del modelo Laya WASM.

### Diferencia entre encuadre y sesgo del medio

**Ground News no mide por sí mismo la orientación de cada artículo individual:** agrega clasificaciones de la publicación realizadas por organizaciones externas. En este proyecto, Laya propone hipótesis sobre el **encuadre de una noticia** a partir de su texto, no una etiqueta certificada del medio o de la persona que aparece citada. Si el contenido es puramente informativo o ambiguo, utiliza la salida **No determinable**. Antes de automatizar decisiones importantes, revisa muestras y calibra los umbrales.

### Configuración y compatibilidad

La tabla de bancos añade categoría, etiquetas y modo predeterminado, preservando la edición de bancos anteriores. Los resultados de circuitos y las rutas viven en tablas nuevas, separadas de los JSON originales. La migración corre al iniciar FastAPI. Para reutilizar una base antigua, configura `NEWS_DB_PATH` con su ruta absoluta y haz una copia de seguridad antes de iniciar la versión nueva.

Desde la carpeta del proyecto, instala Python como antes usando los extras `api,nlp`, inicia FastAPI en `127.0.0.1:8000`, instala las dependencias del directorio `web` con npm y ejecuta Vite en `127.0.0.1:5173`. La extensión Brave MV2 existente sigue siendo compatible y no necesita reemplazo.
