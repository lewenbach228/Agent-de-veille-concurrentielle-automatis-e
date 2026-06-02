# Competitive Radar — Agent de veille concurrentielle automatisée

Un agent **ReAct (Goal-based)** qui analyse n'importe quelle page concurrente en un clic, synthétise les forces/faiblesses/positionnement, et produit des recommandations actionnables — le tout en 30-60 secondes.

**Formats d'intégration :** API REST, page web, extension Chrome. Docker Compose up en 30s.

---

## Architecture

```mermaid
flowchart TD
    subgraph "Entry Points"
        EXT[Extension Chrome<br/>popup → onglet /analyze]
        WEB[Navigateur<br/>GET /analyze?url=...]
        CURL[curl / API<br/>POST /api/radar]
    end

    subgraph "Backend FastAPI"
        API[POST /api/radar<br/>scrape initial de l'URL]
        CACHE{competitor_cache<br/>PostgreSQL ?}
        AGENT[ReAct Agent<br/>boucle Thought→Action→Observation]
        HIST[GET /api/history]
        DASH[GET / → Dashboard HTML]
        PAGE[GET /analyze → Page analyse HTML]
    end

    subgraph "ReAct Loop <br/> (max 15 steps)"
        LLM[(LLM Provider<br/>OpenAI GPT-4o<br/>Gemini 2.5 Flash)]
        SEARCH[search_web<br/>→ DuckDuckGo<br/>→ Wikipedia API]
        SCRAPE[scrape_url<br/>→ HTTP + BeautifulSoup<br/>→ Fallback Wikipedia]
        VECTOR[vector_search<br/>→ pgvector<br/>→ recherches similaires]
        SQL[query_db<br/>→ SQL PostgreSQL<br/>→ research_history]
        FINAL[final_report<br/>8 champs structurés]
    end

    subgraph "Stockage"
        PG[(PostgreSQL + pgvector<br/>research_history<br/>competitor_cache)]
        REDIS[(Redis<br/>cache outil<br/>logs search_queries)]
    end

    EXT -->|nouvel onglet| WEB
    WEB --> PAGE
    PAGE --> API
    CURL --> API
    API -->|scrape la cible| SCRAPE
    API --> CACHE
    CACHE -->|hit → retour direct| FINAL
    CACHE -->|miss → lance| AGENT
    AGENT --> LLM
    LLM --> SEARCH
    LLM --> SCRAPE
    LLM --> VECTOR
    LLM --> SQL
    SEARCH -->|Wikipedia| SCRAPE
    LLM -->|données suffisantes| FINAL
    FINAL --> PG
    API --> PG
    HIST --> PG
    DASH --> HIST
    SEARCH --> REDIS
```

---

## How It Works

### 1. Entry — L'utilisateur soumet une URL

Via l'extension Chrome, la page web `/analyze`, ou un appel API direct :

```bash
curl -X POST http://localhost:8000/api/radar \
  -d '{"url":"https://example.com/competiteur"}'
```

### 2. Scrape initial — Extraction du contenu brut

Le backend télécharge la page, nettoie le HTML (supprime scripts, styles, nav, footer), et extrait le texte. Si le texte est inférieur à 200 caractères (ex: SPA YouTube), un **fallback Wikipedia** reconstruit le contenu via l'API Wikipedia.

### 3. Cache check — Éviter de re-éxécuter l'agent

```mermaid
flowchart LR
    URL[URL entrante] --> CHECK{competitor_cache<br/>PostgreSQL}
    CHECK -->|hit| OLD[Rapport existant<br/>retourné directement]
    CHECK -->|miss| AGENT[Lancement du ReAct Agent]
```

### 4. ReAct Loop — Le coeur agentique (Goal-based)

L'agent alterne **Thought → Action → Observation** jusqu'à 15 steps :

```
Tour 1 : Thought = "Je dois identifier cette entreprise"
         Action = search_web("Example Company")
         Observation = [Wikipedia, article Crunchbase, ...]

Tour 2 : Thought = "Je scrape la page Wikipedia pour les données"
         Action = scrape_url("https://en.wikipedia.org/...")
         Observation = "Fondée en 2015, 500 employés..."

Tour 3 : Thought = "Je cherche des analyses similaires dans l'historique"
         Action = vector_search("Example Company concurrence")
         Observation = [analyses passées, contextes similaires]

...

Tour N : Thought = "J'ai assez d'informations"
         Action = final_report → 8 champs structurés
```

**4 outils disponibles à l'agent :**

| Outil | Déclencheur | Source |
|-------|-------------|--------|
| `search_web(query)` | L'agent a besoin d'informations complémentaires | DuckDuckGo + Wikipedia API |
| `scrape_url(url)` | L'agent veut lire une page spécifique | HTTP + BeautifulSoup |
| `vector_search(query)` | L'agent cherche des précédents similaires | pgvector (PostgreSQL) |
| `query_db(sql)` | L'agent veut interroger l'historique | SQL direct |

### 5. Rapport final — 8 champs structurés

```json
{
  "company_name": "Example Corp",
  "summary": "Editeur SaaS spécialisé dans...",
  "strengths": ["API bien documentée", "Documentation riche"],
  "weaknesses": ["Documentation en anglais uniquement"],
  "recent_moves": ["Levé 50M$ en mars 2026"],
  "market_position": "Leader sur le segment europeen...",
  "recommendations": ["Surveiller leur expansion en Afrique"],
  "source_urls": ["https://...", "https://..."]
}
```

Le rapport est stocké dans `competitor_cache` (cache PostgreSQL) + `research_history` (historique).

---

## Stack

| Couche | Technologie | Usage |
|--------|-------------|-------|
| **Backend** | Python 3.12 + FastAPI | API REST, pages HTML |
| **BDD relationnelle + vectorielle** | PostgreSQL 17 + pgvector | `research_history`, `competitor_cache`, embeddings |
| **Cache** | Redis 7 | Cache outil, logs search_queries |
| **Provider principal** | OpenAI (GPT-4o) | Moteur ReAct, extraction, scoring |
| **Provider fallback** | Google (Gemini 2.5 Flash) | Fallback si OpenAI timeout |
| **Infrastructure** | Docker Compose | PostgreSQL + Redis + Backend |
| **Extension** | Chrome Manifest V3 | Popup → nouvel onglet analyse |
| **Scraping** | httpx + BeautifulSoup (lxml) | Extraction texte des pages web |

---

## Quick Start

```bash
# 1. Démarrer l'infrastructure
docker compose up -d

# 2. Tester l'API
curl http://localhost:8000/api/health
# → {"status": "ok"}

# 3. Analyser un concurrent
curl -X POST http://localhost:8000/api/radar \
  -H "Content-Type: application/json" \
  -d '{"url":"https://fr.wikipedia.org/wiki/Mistral_AI"}'

# 4. Voir le dashboard
# → http://localhost:8000/

# 5. Charger l'extension Chrome
# → chrome://extensions → Mode développeur → Charger extension non empaquetée
# → Sélectionner agents/p1-radar/extension
# → Cliquer "Radar this" sur n'importe quelle page
```

```yaml
# docker-compose.yml (extrait)
services:
  postgres: pgvector/pgvector:pg17
  redis: redis:7-alpine
  backend: build ./backend → port 8000

# Variables d'environnement requises :
# RADAR_OPENAI_API_KEY=sk-...
# RADAR_GOOGLE_API_KEY=...  (fallback)
```

---

## Ce que ça prouve

### Compétences agentiques

| Compétence | Comment |
|------------|---------|
| **ReAct loop** | Thought → Action → Observation, max 15 steps avec fallback de provider |
| **Tool use / Function calling** | L'LLM décide quand et comment appeler 4 outils |
| **Plan-and-Execute** | L'agent décompose l'analyse en sous-tâches (identifier → chercher → scraper → comparer → rapporter) |
| **Agentic RAG** | L'agent décide quand interroger le vecteur store, pas de retrieval automatique |
| **Multi-provider fallback** | OpenAI → Gemini si timeout, avec logging |
| **Memory hierarchy** | Court-terme (contexte ReAct), long-terme (PostgreSQL + pgvector) |
| **Cache pattern** | Cache PostgreSQL des rapports + Redis pour les résultats de search |

### Leçons de fabrication (Walking Skeleton)

Ce projet a été construit horizontalement (API + DB + extension + dashboard en parallèle), ce qui a causé des bugs découverts tardivement :

- **SPA fallback** — YouTube et autres apps JavaScript rendent du HTML vide ; résolu par un fallback Wikipedia
- **DuckDuckGo rate-limité depuis Docker** — les containers Docker sont bloqués ; résolu par Wikipedia API comme source secondaire
- **Conflit d'échappement Python/JS** — les templates HTML inline dans `"""..."""` Python souffraient d'une confusion `\'` → `'` ; résolu par des fichiers templates séparés

**Leçon retenue :** pour les projets suivants, commencer par un Walking Skeleton (script minimal sans infra) avant d'ajouter la DB, l'API, l'UI et Docker.

---

## Limitations

- **Sources publiques uniquement** — pas d'accès Crunchbase/Pitchbook, pas de scraping Twitter/LinkedIn, pas de veille RSS automatisée
- **Dépendance Wikipedia** — pour les startups obscures ou sites vitrines, si Wikipedia n'a pas de page, l'analyse repose uniquement sur le texte du site cible
- **Pas de social listening** — l'agent n'écoute pas les réseaux sociaux, forums, ou communautés en temps réel
- **Pas de surveillance continue** — l'analyse est déclenchée manuellement, pas de veille programmée
- **Persistance du cache** — le cache PostgreSQL (`competitor_cache`) est permanent : un concurrent analysé une fois ne sera pas ré-analysé sauf suppression manuelle

---

## Structure du projet

```
p1-radar/
├── backend/
│   ├── Dockerfile
│   └── app/
│       ├── main.py              # FastAPI app, routes / et /analyze
│       ├── config.py            # Settings (providers, DB, models)
│       ├── agent/
│       │   ├── react_loop.py    # ReActAgent class, LLM calls, parsing
│       │   ├── prompts.py       # System prompt + scraping prompt
│       │   └── tools.py         # 4 outils + TOOL_REGISTRY
│       ├── api/
│       │   └── routes.py        # POST /api/radar, GET /api/history
│       ├── db/
│       │   ├── postgres.py      # asyncpg pool + pgvector
│       │   └── redis.py         # Redis async client
│       ├── models/
│       │   └── schemas.py       # Pydantic models
│       └── templates/           # HTML templates
│           ├── dashboard.html
│           └── analyze.html
├── extension/
│   ├── manifest.json            # Chrome Extension V3
│   └── popup/
│       ├── popup.html
│       └── popup.js
├── docker-compose.yml
├── .env.example
└── seed_data/
```
