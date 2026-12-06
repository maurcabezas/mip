# Semantic Intelligence Architecture

- **Document ID:** `MIP-DATA-003`
- **Version:** 1.0 (Phase 0 Specification)
- **Status:** Approved (Phase 0 Specification — Implementation Pending)

---

## 1. Purpose & Domain Example

Market signals arrive across fragmented phrases. For example:
- `"vintage botanical posters"` (Google Trends CSV)
- `"botanical kitchen wall art"` (Public RSS / Pinterest / Manual seed)
- `"herbarium illustrations"` (Wikimedia Pageviews)
- `"vintage floral decor"` (E-commerce taxonomy / optional API)

MIP's semantic layer unifies these into a common **Semantic Topic Cluster** (*Botanical & Herbarium Wall Decor*) while preserving each phrase's provenance, confidence, and typed relationships.

---

## 2. Embedding Strategy & Model Evaluation

Embeddings in MIP are **strictly optional** (`MIP_EMBEDDINGS_ENABLED=true|false`, `MIP_EMBEDDING_PROVIDER=local | none | gemini | openai`). When disabled (`none`), MIP operates deterministically using lexical normalisation, entity/category dictionaries, and keyword co-occurrence with zero ML model footprint.

### 2.1 Local Offline Model Evaluation

| Model | Language Coverage | Dims | Licence | Size / Runtime RAM (CPU) | Max Tokens | Retrieval & Clustering Considerations |
| :--- | :--- | :---: | :--- | :--- | :---: | :--- |
| **`intfloat/multilingual-e5-small`** *(Recommended Default)* | ~90–100 languages (XLM-RoBERTa) | `384` | **MIT** | ~118M params (~470 MB FP32 / ~235 MB FP16 / ~120 MB ONNX INT8); ~500–700 MB RAM | 512 | Best cross-lingual & multi-market clustering; **requires `"query: "` / `"passage: "` prefixes** (use `"query: "` for symmetric clustering/similarity, enforced in `BaseEmbeddingClient`). |
| **`BAAI/bge-small-en-v1.5`** *(Lightweight English Alternative)* | English-only | `384` | **MIT** | ~33.4M params (~133 MB FP32); ~250–350 MB RAM | 512 | Strong English retrieval with half the RAM of multilingual-e5-small; unsuitable for non-English markets. |
| **`sentence-transformers/all-MiniLM-L6-v2`** *(Ultra-Light Fallback)* | English-only | `384` | **Apache-2.0** | ~22.7M params (~90 MB FP32); ~180–250 MB RAM | 256 | Fastest on low-end CPUs, but shorter context and weaker retrieval quality. |

### 2.2 Cloud Embedding Alternatives (Optional)

| Option | Dimensions | Cost | Offline? | Privacy | Recommendation |
| :--- | :---: | :--- | :---: | :--- | :--- |
| **Local `sentence-transformers` (`intfloat/multilingual-e5-small`)** | `384` | `$0` | Yes | 100% local | **Recommended Phase 5 default** |
| **Gemini `gemini-embedding-001`** | `768 / 3072` | `$0` (Free Tier) / Paid | No | Free tier logs inputs for training; Tier 1+ private | Optional cloud upgrade |
| **OpenAI `text-embedding-3-small`** | `1536` (reducible) | `$0.02 / 1M` tokens | No | API non-training policy | Optional cloud upgrade |

### 2.3 Replacement Strategy & Dimension Isolation

- **Zero-Migration Local Swapping:** All three evaluated local models (`multilingual-e5-small`, `bge-small-en-v1.5`, `all-MiniLM-L6-v2`) output **384 dimensions**, enabling drop-in replacement via `MIP_EMBEDDING_MODEL` without altering `pgvector` index dimensions.
- **Model-Versioned Isolation:** Because vector spaces across models are incompatible, `embeddings` stores `(model_name, model_version, dimensions)` and similarity queries filter strictly within the active model version. Cloud models with different dimensions use per-dimension partial/expression HNSW indexes (`(vector::vector(N))`) and trigger an asynchronous re-embedding job on switch.

---

## 3. Vector Storage, Similarity & Clustering

- **Index:** `pgvector` HNSW index using cosine distance (`vector_cosine_ops`), e.g., `m = 16`, `ef_construction = 64`.
- **Clustering:** Periodic batch clustering over normalised embeddings using **HDBSCAN** (handles variable-density clusters and marks outliers as noise rather than forcing bad merges) or **Agglomerative Cosine Clustering** with a strict similarity threshold (e.g., cosine similarity `>= 0.78`).
- **Entity Extraction:** Lightweight deterministic NLP (`spacy` / rule-based noun-phrase + domain dictionary extraction) identifies attributes such as *style* (`vintage`), *subject* (`botanical`), *product format* (`posters`, `wall art`), and *room* (`kitchen`).

---

## 4. Relationship Model

Every edge in `semantic_relationships` uses a controlled vocabulary and **must** store `confidence` (`0.0–1.0`) and `evidence_json` (observation IDs, similarity scores, or co-occurrence counts):

| Relation Type | Meaning | Example |
| :--- | :--- | :--- |
| `RELATED_TO` | Symmetric semantic or co-occurrence affinity | `herbarium illustrations` `RELATED_TO` `vintage botanical posters` |
| `BELONGS_TO` | Hierarchical membership in a cluster or category | `botanical kitchen wall art` `BELONGS_TO` `Home Decor` |
| `POPULAR_IN` | Topic-to-geographic-market affinity | `vintage floral decor` `POPULAR_IN` `US` |
| `TRENDING_DURING` | Topic-to-seasonal-event linkage | `gift mug` `TRENDING_DURING` `Q4 Holiday` |
| `SUITABLE_FOR` | Topic-to-product-format suitability | `herbarium illustrations` `SUITABLE_FOR` `Framed Wall Art` |
| `DERIVED_FROM` | Provenance link from topic to source keyword/observation | `Botanical Wall Art` `DERIVED_FROM` `kw_4821` |

---

## 5. Matching Strategy Comparison & Recommendation

| Approach | Strengths | Weaknesses |
| :--- | :--- | :--- |
| **Deterministic Keyword Matching** | Zero false positives on exact/lemma variants; 100% explainable. | Misses synonyms (`herbarium` vs `botanical`). |
| **Pure Embedding Matching** | Captures synonyms and cross-domain phrasing. | Risk of semantic false positives (e.g., `botanical gin` vs `botanical poster`). |
| **Hybrid Strategy (Recommended)** | Combines lexical normalisation + entity/domain guardrails + cosine embedding similarity + cluster consensus. | Slightly more pipeline stages. |

**Recommendation:** Implement the **Hybrid Strategy** in Phase 5 inside PostgreSQL + `pgvector` (no graph database; see [ADR-008](../decisions/ADR-008-semantic-relationship-storage.md)).
