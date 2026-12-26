# Entity Resolution Enrichments

**Package:** `entity_resolution.enrichments`

---

## Overview

The Enrichments package provides components that address common challenges in entity resolution for hierarchical knowledge graphs and technical domains:

1. **Type Compatibility Filter** - Pre-filters candidates by type to prevent nonsensical matches (e.g., preventing a 'Signal' from matching an 'Instruction').
2. **Hierarchical Context Resolver** - Uses parent entity context to disambiguate similar names by looking for token overlap in parent descriptions.
3. **Acronym Expansion Handler** - Expands domain-specific abbreviations during search to improve recall for abbreviated terms.
4. **Relationship Provenance Sweeper** - Remaps relationships after deduplication while maintaining an audit trail of the original sources.

---

## Validation Results

The components, used together, were compared with name-only matching on two small
labelled sets: 15 hardware pairs and 12 medical pairs, labelled by one person. Read
these as a proof of concept, not as evidence of how they will do on your data. The
[methodology](validation/validation_methodology.md) lists the limits.

### Hardware Domain

| Metric | Baseline | Enhanced | Delta |
|--------|----------|----------|---|
| Precision | 0.50 | 1.00 | +0.50 |
| Recall | 0.11 | 0.44 | +0.33 |
| F1 | 0.18 | 0.62 | +0.43 |

No false positives remained (4 of 4 predicted matches were correct); 5 of the 9 true matches were still missed.

### Medical Domain

| Metric | Baseline | Enhanced | Delta |
|--------|----------|----------|---|
| Precision | 0.00 | 0.89 | +0.89 |
| Recall | 0.00 | 1.00 | +1.00 |
| F1 | 0.00 | 0.94 | +0.94 |

The names are abbreviations, so name-only matching found none of the 8 true matches; acronym expansion is what makes them comparable.

---

## Technical Details

### Type Compatibility Filter

**What it does:** Pre-filters candidates using a compatibility matrix before similarity scoring.

**Example:**
```python
from entity_resolution.enrichments import TypeCompatibilityFilter

type_filter = TypeCompatibilityFilter({
    'diagnosis': {'condition', 'disease', 'syndrome'},
    'medication': {'drug', 'treatment'}
})

# diagnosis <-> medication will be blocked even if names are similar
is_ok = type_filter.is_compatible('diagnosis', 'medication') # False
```

### Hierarchical Context Resolver

**What it does:** Blends base similarity with token overlap between parent context and candidate description.

**Example:**
```python
from entity_resolution.enrichments import HierarchicalContextResolver

resolver = HierarchicalContextResolver(context_weight=0.3)
matches = resolver.resolve_with_context(
    item={"name": "valve disease"},
    candidates=[{"name": "mitral valve disease", "description": "cardiology department"}],
    parent_context="cardiology department",
    base_similarity_fn=lambda candidate: 0.8,   # your own scoring function
)
print(matches[0]["final_score"])
```

### Acronym Expansion Handler

**What it does:** Expands search terms using a domain-specific abbreviation dictionary.

**Example:**
```python
from entity_resolution.enrichments import AcronymExpansionHandler

handler = AcronymExpansionHandler({'MI': ['Myocardial Infarction']})
terms = handler.expand_search_terms('MI')
# Returns: ['MI', 'Myocardial Infarction']
```

### Relationship Provenance Sweeper

**What it does:** After entity deduplication, remaps relationships to golden entities with provenance tracking.

**Example:**
```python
from entity_resolution.enrichments import RelationshipProvenanceSweeper

sweeper = RelationshipProvenanceSweeper()
golden_relationships = sweeper.sweep_relationships(
    entity_mapping={"conditions/a": "golden/1", "conditions/b": "golden/1"},
    relationships=[
        {"_id": "r/1", "_from": "conditions/a", "_to": "drugs/x", "type": "treated_by"},
        {"_id": "r/2", "_from": "conditions/b", "_to": "drugs/x", "type": "treated_by"},
    ],
)
# One relationship from golden/1 to drugs/x, whose provenance lists both originals
```

---

## Usage

All components are available in the `entity_resolution.enrichments` package.

```python
from entity_resolution.enrichments import (
    HierarchicalContextResolver,
    TypeCompatibilityFilter,
    AcronymExpansionHandler,
    RelationshipProvenanceSweeper
)
```

For a complete working example, see `examples/enrichments/domain_agnostic_examples.py`.

---

## Testing

All components include comprehensive unit tests:
```bash
pytest tests/enrichments/test_components.py -v
```

To reproduce the numbers above:
```bash
python3 docs/validation/validate_metrics.py --domain hardware
python3 docs/validation/validate_metrics.py --domain medical
```
