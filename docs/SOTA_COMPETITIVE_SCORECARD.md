# State-of-the-Art and Competitive Scorecard

**Evaluated:** December 14, 2026  
**Release baseline:** `v3.15.7`  
**Overall competitive score:** **6.4/10 — differentiated mid-tier contender**

The project now has one of the broadest **open, graph-native ER toolkits** rather
than merely hosting a generic matcher in a graph database. Its overall score is
held below the leaders because this scorecard counts only shipped, wired
behavior: Splink remains ahead in probabilistic *tooling* — interactive model
diagnostics and proven scale — though the modeling itself is now near parity;
Zingg leads in learned blocking and active learning; and Senzing/AWS/commercial
MDM platforms lead in entity-centric operation, scale, and governance.

Re-evaluated at 3.15.7 on December 14, with every score held. Eleven releases
since 3.12.2 mostly repaired capability this card already counted:
cross-collection matching now visits every source record and keeps verdicts,
the Workbench's review queue shows verdicts, and Optimize Thresholds learns
from human verdicts only and saves the band it chooses. One finding cuts
against the Workbench score already given: no wheel or sdist through 3.15.1
contained its frontend, so the Workbench this card credited could not be
reached from a PyPI install until 3.15.2. New capability (`arango-er demo`,
standard-format field profiling, several matches per record in
cross-collection matching) does not change any position against the leaders.

Checked again on December 3, after a contributor's cleanup (PR #8) was merged.
Hybrid blocking and cross-collection matching now apply every filter operator to
both records, through the shared builder. That repairs library-only paths this
card already counted, so every score holds.

Re-evaluated at 3.12.2 on December 2. Graph-context matching moves up one
point, from 5 to 6, and the total from 6.3 to 6.4. Graph evidence is no longer
one undirected union over every edge collection, compared by document id and
reaching only the Fellegi-Sunter scorer:
- each relation is scored on its own, with a direction, a weight, and edge and
  vertex filters;
- neighbours can be compared by an attribute such as `uri`;
- either scorer can use the result;
- a relation with no evidence on either side counts as unknown, not as a
  disagreement.

This was built for a consumer resolving ontology classes and proven on a real
database. It stays below 7, and a measurement the same day confirms that.
OAEI Anatomy (mouse against NCI anatomy) finds the relation evidence real but
nearly useless for quality there:
- as a weighted field it lowers the best F1 at every weight tried;
- under Fellegi-Sunter it adds 0.006 (0.7615 to 0.7674);
- comparing neighbours by known identity changes neither.

The score stays at 6 because it credits the capability, which works as
specified; the quality gain is now measured, and small.

Every other capability holds:
- **Blocking** gains multi-strategy runs from config and filters that hold on
  both sides of every pair, but it was already scored as the breadth leader.
- **Field comparison** gains `exact`, `cosine`, match-only fields and Unicode
  normalisation. None has been benchmarked.

Re-evaluated at 3.10.2 on December 1 with every score held. That release changed
dependencies and the reported version, neither of which this scorecard grades;
the edit-distance scores it computes are unchanged. A second pass the same day,
after 1c32d91 on `main`, also holds: review-band derivation is now in the
library, but no derived band has been benchmarked.

## Capability scorecard

Scores use a 0–10 scale and compare usable, verified capability rather than
roadmap intent.

| Capability | Weight | Score | Position | Assessment |
|---|---:|---:|---|---|
| Probabilistic modeling / EM / TF | 9% | **8** | Near parity with Splink on modeling | Binary and categorical multi-level EM, posterior scoring, null semantics, TF adjustment, config-hashed persistence, bands inferred from the score distribution, an explicit and recorded reference population for `u`, and degenerate-fit detection on both estimation paths are shipped and benchmarked. FS loses to weighted scoring on text and wins on structured records via comparison levels — the binary model collapses there and is now flagged as unfit. FS's measured advantage is calibration: it holds at the shipped threshold where the weighted score does not. Splink still leads on interactive diagnostics and proven scale |
| Blocking breadth and ANN | 8% | **8** | Leader in breadth | Nine exported strategies include native vector ANN and graph embeddings; six are selectable from pipeline config and four are library-only, now stated as such. Since 3.12.0 the pipeline's strategies can be combined in one run, and every strategy applies filters to both sides of a pair. Hybrid blocking no longer uses near-exact PHRASE retrieval. Rules are not learned |
| Active learning | 5% | **5** | Behind Zingg | Verdicts mutate edges/clusters and tune LLM thresholds, but there is no uncertainty-sampled iterative matcher or blocker training loop |
| Threshold tuning | 6% | **7** | Partial parity | Supervised selection and guarded unsupervised selection are wired, and comparison bands are placed automatically per field by trough detection, matching label-tuned placement without labels; the UI still lacks a labelled precision/recall/F1 operating curve, and selection correctly declines on unimodal product scores. Held on December 14: Optimize Thresholds now chooses the band from human verdicts only (it fitted the model's own) and saves it for the next run; the UI still has no labelled precision/recall/F1 curve |
| Cluster QA and repair | 6% | **6** | Partial parity | B-cubed, coherence/bridge analysis, suspect clusters, and repair operations exist; the graph-metric and policy suite is narrower than leaders |
| Steward Workbench | 7% | **6** | OSS parity; behind MDM | Merge/split/remove, batch verdicts, audit, profiling, thresholds, and survivorship exist; workflow assignment, RBAC, and tenancy do not. Held on December 14: the frontend was absent from every PyPI install through 3.15.1, and four pages read fields nothing writes until 3.15.0; both fixed, and the position against the leaders is unchanged |
| Explainability | 5% | **6** | Partial parity | FS waterfall, field evidence, TF effects, and optional graph evidence exist; explanations are not uniformly tied to the production scorer and structured why-not/history is incomplete. Held on December 14: a golden record's page now shows, per field, which source record supplied the value and the rule that chose it; still no why-not |
| Incremental resolution | 6% | **6** | Partial parity | Resolve-and-commit and sequence-neutral maintenance are shipped; blocking is narrower than the batch stack and update-driven cluster retraction is open |
| Entity-centric resolution / golden records | 7% | **5** | Behind Senzing/Quantexa | Survivorship and persistent golden records are useful, but the resolution model remains fundamentally record-pairwise |
| Graph-context / collective matching | 7% | **6** | OSS niche leader | Shared-neighbor/path evidence and collective fixpoint resolution are wired but opt-in and not proven at Senzing-class maturity or scale. Up one on December 2: per-relation evidence (direction, weight, edge and vertex filters) is scored relation by relation and combined by weight. Neighbours can be compared by an attribute rather than by document id. Either scorer can use the evidence, and a relation without evidence on either side is unknown rather than a disagreement. Proven on a real two-import ontology fixture. Measured on OAEI Anatomy (December 2): the evidence discriminates (combined score 0.26 on true pairs against 0.06 on other candidates), but adds only 0.006 F1 under Fellegi-Sunter and lowers it as a weighted field, even with oracle neighbour identity. Two imports of one ontology, where URIs agree, remain unmeasured |
| Graph embeddings | 4% | **4** | Prototype | Graph-embedding blocking exists, but the current DeepWalk/count-SVD implementation is bounded and not a production GraphSAGE/GNN path |
| Enterprise clustering | 6% | **7** | Near parity architecture | GAE WCC plus multiple local backends and automatic selection are strong; default clustering remains WCC-centric |
| LLM matcher tier | 5% | **7** | Partial parity, now measured | Uncertain-band verification, retries, budgets, and provider abstraction exist and are benchmarked: a competent frontier model is worth +0.25 accuracy on the ambiguous band for ~$4 per dataset, and the cheap tier equals the expensive one. The shipped 0.55–0.80 band still holds only 8.5% of errors; the provider docs now say the local model does not work here. The pipeline previously dropped the structured `llm:` config block and could not enable masking; both are now wired. Precision is the weak side — every model over-merges. Held on November 19: the table is now artifact-backed (600 per-pair verdicts, reproduced within 0.005), and the cost budget actually works. Until 780628d the verifier recorded $0 for any model litellm cannot price, including both measured hosted models, so the "budgets" this cell credited were inert for them; cost now comes from the provider's reported charge and an unpriced call stops a budgeted run. Held on December 1: since 1c32d91 a band can be measured and derived from labelled errors (`learning.review_band`), and a run on the unset default reports it as unmeasured. The default is unchanged and no derived band has been benchmarked, so the band remains the gap |
| Privacy and governance | 5% | **5** | Behind | Masking is now configurable from the pipeline, reviewer attribution is bound to tokens, and exports are confined to a server-owned directory; all remain optional, and there is no default PII policy, erasure propagation, RBAC, or tenant isolation |
| Benchmarks and regression evidence | 6% | **8** | Strong | Two public dataset families covering both task shapes, machine-readable artifacts, B-cubed, quality floors, an oracle-bounded LLM tier, and published negative results. The FEBRL and review-band tables are committed artifacts that reproduce to every digit (seeded training) and are test-checked against the docs; a table once had five of nine rows wrong, and a retraction note names the withdrawn figures. Held at 8. The LLM-judge table, one of the two reasons, is now artifact-backed and test-checked (November 16 re-run); the other remains: two Leipzig tables predate seeding. Also against it this cycle: BENCHMARKS quoted ~17 and ~19 minutes for the same run (the artifact says 1,160 s), corrected November 19. December 2: a third public family, OAEI Anatomy ontology matching, published as a negative result for graph evidence, with a committed, test-checked artifact that reproduces exactly |
| Candidate-generation scale | 10% | **6** | Behind | BM25 executes in adaptive chunks sized to a wall-clock budget, verified at 66,879 records against the default client timeout it previously exceeded, with a streaming `iter_candidates()` path available; the batch path still materializes pairs client-side, and nothing above ~67k is evidenced against Splink's 100M+ Spark/Athena claims |

**Weighted total:** 6.4/10 (6.373), normalized across 102% of stated weights.

## Competitive position by product

| Comparator | Where this project wins | Where the comparator leads |
|---|---|---|
| [Splink](https://moj-analytical-services.github.io/splink/) | Graph context, collective and incremental resolution, native vector/graph execution, steward write workflows, MCP/LLM integration, automatic band placement without labels, and published evidence on both linkage and deduplication task shapes | EM/TF controls and diagnostics, interactive model charts, proven million-record laptop and 100M+ Spark/Athena scale |
| [Zingg](https://github.com/zinggAI/zingg) | No-label weighted baseline, graph-native evidence, richer analyst UI, transparent benchmark harness, MCP | Learned blocking, uncertainty-driven active learning, Spark-scale matching; incremental production flow is stronger in Enterprise |
| [Senzing](https://senzing.com/) | Open Python implementation, configurable algorithms, ArangoDB-native deployment and analytics, reproducibility | Real-time entity-centric learning, global identity/relationship intelligence, why/why-not/how explanations, multilingual matching, operational scale into billions |
| AWS Entity Resolution | Deployment control, transparent scoring, graph context, richer explainability and curation, no managed-service lock-in | Managed real-time rules, incremental ML processing at enterprise scale, operational SLAs and AWS data-plane integration |
| Quantexa / Tamr / Reltio-class MDM | Developer accessibility, open algorithms, embeddability, graph/LLM experimentation, cost control | Governance, source connectors, stewardship assignment, survivorship policy, RBAC/multi-tenancy, observability, support and deployment maturity |

## Measured quality position

The benchmarks demonstrate credible but **uneven and shape-dependent** matching
quality. On **linkage** tasks over free text (Leipzig), unsupervised:

- **DBLP-ACM:** pairwise F1 **0.937**, B-cubed F1 **0.977**.
- **DBLP-Scholar:** pairwise F1 **0.840**, B-cubed F1 **0.987** over
  66,879 records.
- **Abt-Buy:** pairwise F1 **0.541**, ahead of the cited Magellan supervised
  baseline but well behind PLM/LLM matchers.
- **Amazon-Google:** pairwise F1 **0.488**, approximately level with the cited
  Magellan supervised baseline and behind deep/PLM approaches.

On **deduplication** tasks over structured person records (FEBRL), unsupervised:

- **febrl1** (1,000 records): Fellegi–Sunter pairwise F1 **1.000**, B-cubed
  **1.000**, against weighted similarity's 0.998 / 0.999.
- **febrl3** (5,000 records, clusters of 1–6 including 835 singletons):
  Fellegi–Sunter pairwise F1 **0.9954**, B-cubed **0.9989**, against weighted
  similarity's 0.9936 / 0.9963. Close at the best threshold — the decisive gap is
  at the shipped default, **0.9950 against 0.547**, because FS posteriors are
  calibrated and a uniform weighted average over ten corrupted fields is not. The
  result holds with the identifier field dropped (0.980 vs 0.443 at that default),
  so it is not an artifact of one giveaway column.
- Both figures are from FS with **comparison levels**. The binary model collapses
  on these two datasets to an unfit solution and is now flagged as such. An
  earlier version of this section cited the binary row at 0.9995; that number was
  wrong and has been withdrawn.

The honest conclusion has changed since August 6, and in the project's favour.
The earlier version of this section stated that "the current FS implementation is
also not yet the answer", citing 0.868 / 0.117 / 0.127 on the text datasets, and
named learned multi-level categories as the binding improvement. Those categories
have since been built, benchmarked, and — on text — found to close most of the
gap without crossing it. The larger finding came from adding a second task shape:

**Neither scoring method is the answer; the data shape decides, and it is
knowable in advance.** Weighted similarity wins on free text, Fellegi–Sunter wins
on structured multi-field records (decisively at the shipped threshold, and
roughly level at the best swept one), and the deciding variable is the
spread in per-field chance agreement — the sum of each field's squared value
frequencies — which requires no labels to compute. Publishing a rule for choosing
a matcher, rather than a single recommended matcher, is a position few
comparators state at all.

Two caveats hold this short of a SOTA claim. The project is still not a SOTA
product matcher on noisy e-commerce text. And neither FS variant is uniformly
better: binary FS edges out multi-level on the small, clean febrl1 set (1.000
against 0.987) but collapses to an unfit model on both febrl3 sets, where only
comparison levels fit. The library flags the collapse but cannot yet
auto-select between the two.

## SOTA claims the project can defend

1. **Unusually integrated graph-native OSS ER.** Candidate generation, match
   evidence, collective refinement, clustering, persistence, and analytics can
   run in one ArangoDB-centered system.
2. **Strong open-source steward workflow.** Most OSS ER libraries stop at model
   diagnostics or exported clusters; this project supports binding cluster
   edits, audit, golden-record survivorship, profiling, and threshold tuning.
3. **First-class agent interface.** The 17-tool MCP surface supports
   authentication, model-derived explanations, and budgeted/masked LLM
   verification.
4. **Unusually honest quality evidence.** The benchmark publishes poor as well
   as strong results, reports blocking recall and entity-level metrics, and
   documents its own failures and reversals: the scaling failure and its fix, a
   statistically superior matcher losing to a simpler one on text, and a
   theoretically correct parameter change that had to be rejected because it
   measured worse at the shipped operating point.
5. **A published rule for choosing a matcher, not just a matcher.** The
   condition under which the probabilistic path beats the weighted one is stated
   as a measurable property of the data and validated on both task shapes.
   Comparators generally ship a default and leave the question unaddressed.

## Claims the project should not make yet

- Overall best-in-class or SOTA matching accuracy, particularly on noisy
  e-commerce text.
- Splink-equivalent probabilistic **tooling**. The modeling is now comparable —
  categorical multi-level EM is trained, persisted, wired, and benchmarked — but
  Splink's interactive diagnostics and its demonstrated scale are not matched.
- Million-record or real-time candidate-generation scale. Adaptive chunking is
  verified to 66,879 records; beyond that there is no evidence, and the batch
  path still materializes pairs client-side.
- Automatic selection between scoring methods or between binary and multi-level
  comparisons. The *rule* for choosing is now measured and documented, but the
  library does not yet apply it for the user.
- That a local model is adequate for the verification tier. `llama3.1:8b`
  answered "match" for 87% of ambiguous pairs when 38% were matches — no evidence
  it beats the plain score threshold. Local inference remains the right answer
  where data cannot leave the network, but only after verifying on your own data.
- That the shipped 0.55–0.80 verification band is suitable as a default. On the
  one dataset measured it contains 8.5% of the matcher's errors; a wider band
  reaches 61%. The band should be placed from the error distribution, not
  assumed. Since 1c32d91 a run using it says so.
- Enterprise MDM readiness before RBAC, tenant isolation, immutable audit,
  deployment packaging, telemetry, and lifecycle operations exist.
- Production GraphSAGE/GNN matching; current graph embeddings are a bounded
  DeepWalk/count-SVD prototype.

## Highest-leverage moves

The August 6 list led with finishing multi-level Fellegi–Sunter and streaming
candidate generation. Both are done, which is what moved this scorecard from 5.8
to 6.3. The remaining list is reordered accordingly.

1. **Auto-select the scoring configuration.** The rule is measured — per-field
   chance-agreement spread predicts whether Fellegi–Sunter or weighted
   similarity wins, and on structured data comparison levels are the
   configuration that reliably fits (the binary model collapses). Profile the
   collection and recommend (or default to) the right configuration instead of
   leaving it to the user to read a benchmark document.
2. **Close the active-learning loop:** select uncertain/diverse pairs, train
   from adjudications, compare lift per label, and expose the loop in the
   Workbench. This is the largest remaining gap against Zingg.
3. **Push candidate generation past 67k:** consume the streaming iterator in the
   batch path so pairs are not materialised client-side, then add memory and
   throughput gates at 100k–1M records.
4. **Productize operations and governance:** container, telemetry, RBAC,
   tenant/source policies, immutable audit, and erasure propagation. This is now
   the single largest weighted drag on the score.
5. **Broaden automatic cluster repair:** build on the existing coherence and
   bridge-edge repair path with hard-identifier vetoes and benchmarked policies.
6. **Derive the verification band from the error distribution.** The cascade is
   now benchmarked; what it showed is that the fixed default band is nearly
   inert. Measuring and deriving a band is in the library since 1c32d91
   (`learning.review_band`). Remaining: run the derivation on both benchmark
   families and publish the derived bands' oracle gain, then decide whether the
   pipeline should derive the band itself when labels exist.
7. **Express hard identifiers in scoring.** There is no way to say "two records
   grounding to different canonical IDs cannot merge." That conflicting-identifier
   veto is worth more than any positive grounding bonus, and it is the missing
   piece for ontology-grounded resolution.
8. **Gate prose claims.** A README quality claim and a benchmark table were both
   wrong for weeks because no gate reads documentation. Numbers in docs should be
   checked against the artifacts they cite; the scorecards now carry a staleness
   check for the same reason.
9. **Add interactive model diagnostics** to close the remaining Splink gap now
   that the underlying modeling is comparable.

## Sources and comparison boundary

Project evidence:

- [Public benchmark results](BENCHMARKS.md)
- [Current shipped and open scope](PRD.md)
- [June 2026 gap analysis](PROJECT_REVIEW_2026-06.md)

Competitor capabilities were checked against current public material:

- [Splink overview](https://moj-analytical-services.github.io/splink/) and
  [Cluster Studio](https://moj-analytical-services.github.io/splink/charts/cluster_studio_dashboard.html)
- [Zingg repository and feature summary](https://github.com/zinggAI/zingg)
- [Senzing explainability](https://senzing.com/explainability/)
- [AWS Entity Resolution workflows](https://docs.aws.amazon.com/entityresolution/latest/userguide/create-matching-workflow.html),
  [incremental ML announcement](https://aws.amazon.com/about-aws/whats-new/2026/05/aws-entity-resolution-ml/),
  and [advanced real-time matching](https://aws.amazon.com/about-aws/whats-new/2026/07/aws-entity-resolution/)

Commercial claims are not treated as independently reproduced benchmarks. This
scorecard compares documented capability and this project's measured evidence;
it is not a controlled head-to-head product evaluation.
