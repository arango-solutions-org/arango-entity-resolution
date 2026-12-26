# Ground Truth Validation Framework

This directory checks the [enrichment components](../enrichments.md) against two small,
hand-labelled sets of pairs. The sets are too small to generalise from; see the
[methodology](validation_methodology.md) for the limits.

## Methodology

### 1. Ground Truth Creation
- Manually labeled entity pairs as "match" or "no-match"
- Two domains
- Conservative labeling (when in doubt, mark as uncertain and exclude)

### 2. Experimental Design
- **Baseline**: Name-only Jaro-Winkler similarity (threshold 0.7)
- **Enhanced**: Baseline + the enrichment components
- **Metrics**: Precision, recall and F1

### 3. Domains
- Hardware: 15 pairs from the OR1200 processor
- Medical: 12 pairs of simulated clinical data

## Results

```bash
python docs/validation/validate_metrics.py --domain hardware
python docs/validation/validate_metrics.py --domain medical
```

Each run prints the metrics and writes `validation_results_<domain>.json` here.

