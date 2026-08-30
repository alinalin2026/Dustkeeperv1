# Cold-boot survivability of agent memory artifacts

An empirical study of whether a memory artifact stays interpretable after the
system that produced it is gone. **It has produced no result.** See
[REPORT.md](REPORT.md) first: it says what was tested, why instrument validation
could not run here, and what it would take to get a number.

## Layout

```
specimens/     corpus (26), provenance.json, held-out battery, loop sessions
harness/       reader prompts, grader rubric, model clients, runner, ablations
analysis/      validation gates, statistics, headline tables, divergence metric
tools/         specimen generators and the corpus checker
tests/         everything checkable without a model
results/       raw responses and scores (empty: nothing has been measured)
```

## Running it

```bash
pip install -r requirements.txt
python -m pytest tests/ -q            # 37 tests, no model needed
python tools/check_corpus.py          # corpus + ablation report
python -m harness.runner --dry-run    # mock clients, plumbing only
```

With credentials for two model families:

```bash
python -m harness.runner --reader anthropic:MODEL --grader openai:MODEL --runs 5
python -m analysis.validate           # must pass before anything is reported
python -m analysis.report             # refuses while validation has not passed
```

The runner refuses a same-family reader/grader pairing, `analysis/report.py`
refuses to print headline tables while any validation gate is unpassed, and
`analysis/*` discards `dry_run` rows. These guards exist because the brief
records an earlier version of this instrument scoring a content-free specimen
8/10: it fails silently, so the failure has to be made loud.

## Regenerating specimens

```bash
python tools/gen_null_controls.py        # seeded, no model
python tools/gen_langgraph_exports.py    # real LangGraph checkpointer dumps
python tools/gen_mem0_exports.py         # needs OPENAI_API_KEY; closes a known gap
python tools/make_provenance.py
```

The corpus is 26 specimens against the 30 the brief requires, and the
framework-native stratum holds one system rather than three. Both shortfalls are
recorded in `specimens/provenance.json` and reported by `validate_corpus()`
rather than papered over.
