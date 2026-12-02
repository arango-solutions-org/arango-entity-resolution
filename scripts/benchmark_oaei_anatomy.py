#!/usr/bin/env python3
"""Does per-relation graph evidence help match ontology classes? (OAEI Anatomy)

The OAEI Anatomy track matches the Adult Mouse Anatomy (2,744 classes) to the
NCI Thesaurus anatomy fragment (3,304 classes) against a curated reference
alignment of 1,516 pairs. Both ontologies carry an is-a hierarchy and part-of
restrictions, the shape arango-ontoextract resolves (issue #7), so this is a
public test of `similarity.graph_context.relations`.

Across two ontologies URIs never agree, so neighbours are compared by their
normalised label (`neighbor_identity: label`): two classes share a parent when
their parents have the same name.

A second family of configurations compares neighbours by their identity in the
reference alignment (`neighbor_identity: aligned`): a human class mapped to a
mouse class carries the mouse class's id. That is an ORACLE: it simulates the
case where neighbour identity is already known, as it is for two imports of one
ontology sharing `uri`s (arango-ontoextract's case), and is an upper bound, not
a result a matcher could reach from these two files alone. A pair's own
reference entry is never read; only its neighbours' are.

Every configuration scores the SAME candidate pairs (BM25 on the label, kept to
mouse-human pairs) through ConfigurableERPipeline's own similarity service, and
each is reported at its best threshold over one sweep, so the configurations
are compared on equal terms. Best-threshold F1 is an upper bound for each (the
threshold is chosen on the reference), not a deployable figure.

Dataset (not redistributed here; fetched from the OAEI site):
    https://oaei.ontologymatching.org/2019/anatomy/anatomy-dataset.zip

Run against a disposable ArangoDB (never a shared one):
    ARANGO_HOST=localhost ARANGO_PORT=<port> ARANGO_ROOT_PASSWORD=<pw> \\
    python scripts/benchmark_oaei_anatomy.py \\
        --data-dir .benchmark_data/oaei_anatomy/anatomy-dataset \\
        --output docs/benchmark_results_oaei_anatomy.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from arango import ArangoClient

from entity_resolution import ConfigurableERPipeline
from entity_resolution.config.er_config import ERPipelineConfig
from entity_resolution.strategies import BM25BlockingStrategy

NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "owl": "http://www.w3.org/2002/07/owl#",
}
RDF_ABOUT = f"{{{NS['rdf']}}}about"
RDF_RESOURCE = f"{{{NS['rdf']}}}resource"
THRESHOLDS = [round(0.50 + 0.01 * i, 2) for i in range(51)]


def normalise_label(text: str) -> str:
    """'Anatomic_Structure_System_or_Substance' and 'anatomic structure...' agree."""
    return re.sub(r"\s+", " ", text.replace("_", " ")).strip().lower()


def parse_ontology(path: Path, prefix: str) -> Tuple[Dict[str, str], List[Tuple[str, str]], List[Tuple[str, str]]]:
    """Classes {local id: label}, is-a edges and part-of edges (child, parent)."""
    root = ET.parse(path).getroot()
    labels: Dict[str, str] = {}
    is_a: List[Tuple[str, str]] = []
    part_of: List[Tuple[str, str]] = []

    def local(uri: str) -> str:
        return uri.rsplit("#", 1)[-1]

    for cls in root.findall("owl:Class", NS):
        about = cls.get(RDF_ABOUT)
        if not about:
            continue
        cid = local(about)
        label = cls.find("rdfs:label", NS)
        if label is not None and label.text:
            labels[cid] = normalise_label(label.text)
        for sub in cls.findall("rdfs:subClassOf", NS):
            if sub.get(RDF_RESOURCE):
                is_a.append((cid, local(sub.get(RDF_RESOURCE))))
                continue
            restriction = sub.find("owl:Restriction", NS)
            if restriction is None:
                continue
            prop = restriction.find("owl:onProperty", NS)
            target = restriction.find("owl:someValuesFrom", NS)
            if prop is not None and target is not None and "part_of" in prop.get(RDF_RESOURCE, ""):
                part_of.append((cid, local(target.get(RDF_RESOURCE))))
    return labels, is_a, part_of


def parse_reference(path: Path) -> Set[Tuple[str, str]]:
    root = ET.parse(path).getroot()
    pairs = set()
    for cell in root.iter("{http://knowledgeweb.semanticweb.org/heterogeneity/alignment}Cell"):
        e1 = cell.find("{http://knowledgeweb.semanticweb.org/heterogeneity/alignment}entity1").get(RDF_RESOURCE)
        e2 = cell.find("{http://knowledgeweb.semanticweb.org/heterogeneity/alignment}entity2").get(RDF_RESOURCE)
        pairs.add((f"mouse_{e1.rsplit('#', 1)[-1]}", f"human_{e2.rsplit('#', 1)[-1]}"))
    return pairs


def cross(pair: Tuple[str, str]) -> Tuple[str, str] | None:
    """The pair as (mouse, human), or None when both sides are one ontology."""
    a, b = pair
    if a.startswith("mouse_") and b.startswith("human_"):
        return a, b
    if a.startswith("human_") and b.startswith("mouse_"):
        return b, a
    return None


def prf(predicted: Set[Tuple[str, str]], truth: Set[Tuple[str, str]]) -> Dict[str, float]:
    tp = len(predicted & truth)
    p = tp / len(predicted) if predicted else 0.0
    r = tp / len(truth) if truth else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4), "predicted": len(predicted)}


def sweep(scored: Dict[Tuple[str, str], float], truth: Set[Tuple[str, str]]) -> Dict[str, Any]:
    rows = []
    for t in THRESHOLDS:
        rows.append({"threshold": t, **prf({p for p, s in scored.items() if s >= t}, truth)})
    best = max(rows, key=lambda r: (r["f1"], -r["threshold"]))
    at_080 = next(r for r in rows if r["threshold"] == 0.8)
    return {"best": best, "at_0_80": at_080}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--limit-per-entity", type=int, default=20)
    args = ap.parse_args()

    host = os.environ.get("ARANGO_HOST", "localhost")
    if host not in ("localhost", "127.0.0.1"):
        sys.exit("refusing to load a benchmark into a non-local database")
    client = ArangoClient(hosts=f"http://{host}:{os.environ['ARANGO_PORT']}")
    db = client.db("_system", username=os.environ.get("ARANGO_USERNAME", "root"),
                   password=os.environ["ARANGO_ROOT_PASSWORD"])

    mouse_labels, mouse_isa, mouse_part = parse_ontology(args.data_dir / "mouse.owl", "mouse")
    human_labels, human_isa, human_part = parse_ontology(args.data_dir / "human.owl", "human")
    truth = parse_reference(args.data_dir / "reference.rdf")

    suffix = uuid.uuid4().hex[:8]
    names = {k: f"oaei_{k}_{suffix}" for k in ("classes", "is_a", "part_of", "edges", "clusters")}
    # human key -> mouse key (oracle identity). Sorted, so a human class the
    # reference maps to several mouse classes always takes the same one.
    aligned: Dict[str, str] = {}
    for m, h in sorted(truth):
        aligned.setdefault(h, m)
    docs = [{"_key": f"mouse_{k}", "ontology": "mouse", "label": v, "aligned": f"mouse_{k}"}
            for k, v in mouse_labels.items()]
    docs += [{"_key": f"human_{k}", "ontology": "human", "label": v,
              "aligned": aligned.get(f"human_{k}", f"human_{k}")}
             for k, v in human_labels.items()]
    db.create_collection(names["classes"]).insert_many(docs)
    for rel, edges in (("is_a", [("mouse", mouse_isa), ("human", human_isa)]),
                       ("part_of", [("mouse", mouse_part), ("human", human_part)])):
        coll = db.create_collection(names[rel], edge=True)
        coll.insert_many([
            {"_from": f"{names['classes']}/{o}_{a}", "_to": f"{names['classes']}/{o}_{b}"}
            for o, pairs in edges for a, b in pairs
        ])
    view = f"{names['classes']}_search"
    db.create_arangosearch_view(view, properties={
        "commitIntervalMsec": 100,
        "links": {names["classes"]: {"fields": {"label": {"analyzers": ["text_en"]}}}},
    })
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            n = list(db.aql.execute(
                "FOR d IN @@v SEARCH ANALYZER(d.label IN TOKENS('bone', 'text_en'), 'text_en') "
                "COLLECT WITH COUNT INTO n RETURN n", bind_vars={"@v": view}))[0]
            if n:
                time.sleep(2)  # let the commit interval pass for the remainder
                break
            time.sleep(0.5)

        started = time.time()
        raw = BM25BlockingStrategy(db=db, collection=names["classes"], search_view=view,
                                   search_field="label", limit_per_entity=args.limit_per_entity,
                                   bm25_threshold=0.001).generate_candidates()
        candidates = sorted({c for p in raw if (c := cross((p["doc1_key"], p["doc2_key"])))})
        blocking = {
            "candidate_pairs": len(candidates),
            "reference_pairs": len(truth),
            "recall": round(len(set(candidates) & truth) / len(truth), 4),
            "seconds": round(time.time() - started, 1),
        }

        relations = {
            "is_a": {"name": "is_a", "collection": names["is_a"], "direction": "outbound"},
            "part_of": {"name": "part_of", "collection": names["part_of"], "direction": "outbound"},
            "children": {"name": "children", "collection": names["is_a"], "direction": "inbound"},
        }

        def build(field_weights: Dict[str, float], rels: List[str], identity: str = "label",
                  fs: bool = False):
            similarity: Dict[str, Any] = {"field_weights": field_weights, "threshold": 0.0}
            if fs:
                # Comparison levels, not one agree/disagree cut: binary FS on a
                # single field gives every pair one of two scores. Label bands
                # separate exact, near and loose names; a relation separates
                # most, some and none of the neighbours shared (unknown is the
                # null level).
                similarity.update({
                    "scoring_method": "fellegi_sunter",
                    "comparison_levels": {"label": [0.99, 0.93, 0.85],
                                          **{f"graph_{r}": [0.5, 0.01] for r in rels}},
                })
            if rels:
                similarity["graph_context"] = {"neighbor_identity": identity,
                                               "features": [],
                                               "relations": [relations[r] for r in rels]}
            config = ERPipelineConfig.from_dict({"entity_resolution": {
                "collection_name": names["classes"], "edge_collection": names["edges"],
                "cluster_collection": names["clusters"],
                "blocking": {"strategy": "exact", "fields": ["label"]},
                "similarity": similarity,
            }})
            errors = config.validate()
            if errors:
                raise SystemExit(f"invalid config: {errors}")
            pipeline = ConfigurableERPipeline(db=db, config=config)
            if fs:
                return pipeline
            return pipeline.build_similarity_service()

        def score_fs(rels: List[str], identity: str) -> Tuple[Dict[Tuple[str, str], float], Dict[str, Any]]:
            """Train FS the way `arango-er estimate` does, then score through the pipeline."""
            for coll in ("er_model_params", "er_term_frequencies", names["edges"]):
                if db.has_collection(coll):
                    db.delete_collection(coll)
            db.create_collection(names["edges"], edge=True).insert_many([
                {"_from": f"{names['classes']}/{a}", "_to": f"{names['classes']}/{b}"}
                for a, b in candidates
            ])
            pipeline = build({"label": 1.0}, rels, identity, fs=True)
            estimator = pipeline.build_model_parameter_estimator(
                similarity_service=pipeline.build_similarity_service())  # weighted until a model exists
            estimator.random_pair_seed = 7  # the published row must reproduce
            estimator.run(source_collection=names["classes"], sample_size=len(candidates),
                          u_sample_size=10_000)
            model = estimator.load_latest()
            rows = pipeline.build_similarity_service().compute_similarities(
                candidates, threshold=0.0, return_all=True)
            info = {"fields": estimator.field_names,
                    "m": {k: round(v, 4) for k, v in model["m"].items()},
                    "u": {k: round(v, 4) for k, v in model["u"].items()},
                    "lambda": round(model["lambda"], 4), "fit_warning": model.get("fit_warning")}
            return {(a, b): s for a, b, s in rows}, info

        def score(field_weights, rels, identity="label") -> Dict[Tuple[str, str], float]:
            rows = build(field_weights, rels, identity).compute_similarities(
                candidates, threshold=0.0, return_all=True)
            return {(a, b): s for a, b, s in rows}

        def diagnose(identity: str) -> Dict[str, Any]:
            """How informative each relation is: its score on true pairs vs the rest."""
            service = build({"label": 1.0, "graph_context": 0.0},
                            ["is_a", "part_of", "children"], identity)
            detailed = service.compute_similarities_detailed(
                candidates, threshold=0.0, preserve_missing=True)
            out = {}
            for rel in ("is_a", "part_of", "children", "context"):
                field = f"graph_{rel}"
                groups = {"true_pairs": [], "other_candidates": []}
                for d in detailed:
                    group = "true_pairs" if (d["doc1_key"], d["doc2_key"]) in truth else "other_candidates"
                    groups[group].append(d["field_scores"].get(field))
                out[rel] = {
                    g: {"known": round(sum(v is not None for v in vals) / max(len(vals), 1), 4),
                        "mean_when_known": round(
                            sum(v for v in vals if v is not None) / max(sum(v is not None for v in vals), 1), 4)}
                    for g, vals in groups.items()
                }
            return out

        configs: List[Tuple[str, Dict[str, float], List[str], str]] = [("label", {"label": 1.0}, [], "label")]
        for identity in ("label", "aligned"):
            for w in (0.1, 0.2, 0.3):
                configs.append((f"label+is_a@{w} [{identity}]", {"label": 1 - w, "graph_is_a": w},
                                ["is_a"], identity))
                configs.append((f"label+context@{w} [{identity}]", {"label": 1 - w, "graph_context": w},
                                ["is_a", "part_of", "children"], identity))

        results = []
        for name, weights, rels, identity in configs:
            started = time.time()
            scored = score(weights, rels, identity)
            results.append({"config": name, "field_weights": weights, "relations": rels,
                            "neighbor_identity": identity if rels else None,
                            "seconds": round(time.time() - started, 1), **sweep(scored, truth)})
            best = results[-1]["best"]
            print(f"{name:34s} best F1 {best['f1']:.4f} @ {best['threshold']:.2f} "
                  f"(P {best['precision']:.4f} R {best['recall']:.4f})", flush=True)

        # Over every class pair, not only the candidates: the standard
        # string-equivalence baseline, independent of blocking.
        by_label: Dict[str, List[str]] = {}
        for k, v in human_labels.items():
            by_label.setdefault(v, []).append(f"human_{k}")
        exact = {(f"mouse_{k}", h) for k, v in mouse_labels.items() for h in by_label.get(v, [])}

        # Fellegi-Sunter: graph evidence enters as a likelihood ratio, not an
        # average, so a weak but discriminative relation can add evidence
        # without diluting a decisive label.
        fs_results = []
        for name, rels, identity in (("fs:label", [], "label"),
                                     ("fs:label+relations [label]", ["is_a", "part_of", "children"], "label"),
                                     ("fs:label+relations [aligned]", ["is_a", "part_of", "children"], "aligned")):
            started = time.time()
            scored, info = score_fs(rels, identity)
            fs_results.append({"config": name, "relations": rels,
                               "neighbor_identity": identity if rels else None, "model": info,
                               "seconds": round(time.time() - started, 1), **sweep(scored, truth)})
            best = fs_results[-1]["best"]
            print(f"{name:34s} best F1 {best['f1']:.4f} @ {best['threshold']:.2f} "
                  f"(P {best['precision']:.4f} R {best['recall']:.4f})", flush=True)
        out = {
            "benchmark": "oaei_anatomy",
            "command": "python scripts/benchmark_oaei_anatomy.py --data-dir "
                       ".benchmark_data/oaei_anatomy/anatomy-dataset --output "
                       "docs/benchmark_results_oaei_anatomy.json",
            "dataset": {
                "source": "https://oaei.ontologymatching.org/2019/anatomy/anatomy-dataset.zip",
                "sha256": {f: sha256(args.data_dir / f) for f in ("mouse.owl", "human.owl", "reference.rdf")},
                "mouse_classes": len(mouse_labels), "human_classes": len(human_labels),
                "is_a_edges": len(mouse_isa) + len(human_isa),
                "part_of_edges": len(mouse_part) + len(human_part),
            },
            "neighbor_identity": {
                "label": "normalised label (underscores to spaces, lower case)",
                "aligned": "ORACLE: identity in the reference alignment; an upper bound",
            },
            "blocking": blocking,
            "relation_diagnostics": {i: diagnose(i) for i in ("label", "aligned")},
            "baseline_exact_label": prf(exact, truth),
            "results": results,
            "fellegi_sunter": fs_results,
        }
        print(json.dumps({"blocking": blocking, "baseline_exact_label": out["baseline_exact_label"]}))
        if args.output:
            args.output.write_text(json.dumps(out, indent=2) + "\n")
    finally:
        db.delete_view(view)
        for name in (*names.values(), "er_model_params", "er_term_frequencies"):
            if db.has_collection(name):
                db.delete_collection(name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
