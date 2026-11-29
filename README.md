<h1 align="center">News Normalizer</h1>

<p align="center">Local news extraction, structured normalization, NLP enrichment and visual classification.</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white">
  <img alt="Vue" src="https://img.shields.io/badge/Vue-3-42B883?logo=vue.js&logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-blue">
  <img alt="Development progress (estimated): 80%" src="https://img.shields.io/badge/development-80%25-4c9a67">
</p>

News Normalizer is a personal software project for extracting news articles, converting them into structured JSON, enriching their content with NLP, and exploring relationships between articles through an interactive graph. It also supports configurable classification rules evaluated locally in the browser.

**Development progress: approximately 80%.** This is a provisional estimate based on the implemented features and remaining work, not a measured completion rate, test coverage, or model accuracy. Core extraction, storage, NLP, graph visualization and classification are implemented. End-to-end validation, security hardening and reproducible dependency installation remain pending.

## Features

- Extract article HTML with Lightpanda over CDP or a Brave browser extension (Manifest V2).
- Normalize article data into Schema.org `NewsArticle` JSON using Newspaper4k and Trafilatura, while retaining provider-specific extraction results.
- Enrich articles with spaCy, GLiNER, KeyBERT and RapidFuzz.
- Persist articles, extraction jobs, relationships, evidence and classification results in SQLite.
- Track processing queues through WebSocket events.
- Explore articles, entities, topics and custom documents in an interactive Vue Flow graph.
- Create reusable question templates with JSON field projections, thresholds, weights and required conditions.
- Evaluate binary, categorical and ordinal questions using Kevala/Laya WASM in the browser.
- Route articles through classification circuits and propagate supported decisions to related nodes.
- Inspect model outputs and evidence separately from the original article data.

## Architecture

```mermaid
flowchart TD
    U[News URLs] --> L[Lightpanda / Playwright]
    U --> B[Brave extension]
    L --> E[Newspaper4k + Trafilatura]
    B --> E
    E --> N[Schema.org NewsArticle]
    N --> P[NLP enrichment]
    E --> S[(SQLite)]
    P --> S
    S --> G[Article relationship graph]
    G --> V[Vue Flow workspace]
    V --> R[JSON projections and rules]
    R --> W[Kevala / Laya WASM]
    W --> D[Conditional decisions and classification]
    D --> S
```

Observed edges represent extracted mentions or shared topics. Evaluated edges represent configured questions between nodes; a model score is not independent verification of a claim. Source documents and model outputs are stored separately.

## Getting started

### Requirements

- Python 3.11 or newer (3.12 recommended).
- Node.js compatible with Vite 7 (20.19+ or 22.12+).
- A supported Lightpanda environment, or Brave with Manifest V2 extension support for browser-assisted extraction.
- Network access for fetching articles and initial model downloads.

```bash
git clone https://github.com/scrntprcrz/news-normalizer.git
cd news-normalizer
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[api,nlp]"
python -m spacy download es_core_news_sm
python -m spacy download en_core_web_sm
```

Start the API in the first terminal:

```bash
uvicorn news_normalizer.api:app --reload --host 127.0.0.1 --port 8000
```

Start the web workspace in a second terminal:

```bash
cd web
npm install
npm run dev
```

| Interface | URL |
| --- | --- |
| Graph workspace | http://127.0.0.1:5173/results |
| Extraction queue | http://127.0.0.1:8000/ |
| API documentation | http://127.0.0.1:8000/docs |

To use Brave-assisted extraction, enable developer mode in `brave://extensions`, load the `brave-extension-mv2/` directory as an unpacked extension if supported, and keep the local API running.

### CLI

```bash
news-normalizer "https://example.com/article" --output article.json
```

Replace the example URL with an actual news article. The CLI returns `newsArticle`, `trafilatura` and `nlp` JSON objects.

### Local configuration

| Variable | Purpose |
| --- | --- |
| `NEWS_DB_PATH` | SQLite path; defaults to `data/news.sqlite3` |
| `LIGHTPANDA_CDP_URL` | Optional local Lightpanda WebSocket endpoint |
| `NEWS_NORMALIZER_API_KEY` | Optional API key for protected extraction and queue endpoints; does not currently cover every graph endpoint |
| `NEWS_NLP_SPACY_MODEL` | Override the spaCy model |
| `NEWS_NLP_GLINER_MODEL` | Override the GLiNER model |
| `NEWS_NLP_EMBEDDING_MODEL` | Override the KeyBERT embedding model |

Back up existing SQLite data before upgrading. Keep the API bound to localhost; this prototype is not hardened for public deployment.

## Workflow

1. Submit article URLs to the extraction queue.
2. Inspect normalized article data and NLP entities and topics.
3. Explore observed graph relationships or create a custom node.
4. Attach a question template, select JSON field paths, and configure thresholds and weights.
5. Evaluate a relationship or classification circuit in the browser.
6. Inspect evidence, individual model answers, scores and decisions; review the result before using it.

Model downloads occur on first use. Laya evaluation requires the browser workspace to remain open. Incomplete or ambiguous model outputs should not be treated as verified facts.

## Project structure

```text
news-normalizer/
├── src/news_normalizer/
│   ├── api.py
│   ├── browser.py
│   ├── pipeline.py
│   ├── schema.py
│   ├── enrichment.py
│   ├── storage.py
│   ├── worker.py
│   ├── graph.py
│   ├── graph_api.py
│   ├── graph_storage.py
│   ├── rule_sets.py
│   ├── catalog.py
│   ├── flow.py
│   └── static/
├── web/
├── brave-extension-mv2/
├── tests/
├── CLASSIFICATION_CONTRACT.md
├── GRAPH_CONTRACT.md
├── pyproject.toml
└── LICENSE
```

## Testing

```bash
python -m pip install pytest httpx
python -m pytest -q
cd web
npm install
npm test
npm run build
```

The repository includes tests for extraction, storage, API endpoints, NLP, graph construction and classification contracts. End-to-end operation with live articles and models is not asserted by this README.

## Technical documentation

- [Graph contract](GRAPH_CONTRACT.md): node documents, projections, observations and evaluated edges.
- [Classification contract](CLASSIFICATION_CONTRACT.md): question templates, processors, routing and classification results.

## Limitations

Model scores represent the output of the configured questions, not independently verified facts or calibrated probabilities. Extraction quality depends on the source website and available models. The application is designed for local use; public deployment requires additional authentication, network isolation and URL-fetching hardening.

## Author

Personal project by [scrntprcrz](https://github.com/scrntprcrz).

## License

[MIT](LICENSE).
