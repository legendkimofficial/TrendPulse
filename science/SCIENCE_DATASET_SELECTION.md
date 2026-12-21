# Science Dataset Selection for TrendPulse

## Objective

TrendPulse will detect emerging science topics by comparing recent research activity with an earlier baseline within the same field. Upstage Solar will use read-only tools to inspect the underlying statistics, group related terms into topic candidates, and assess whether the evidence supports a surge. Each assessment should include an observed change, supporting records, and links readers can check.

This decision covers three sources for current research and one historical dataset for evaluation. The current dashboard signal represents activity in the monitored research sources. Historical press releases provide a separate record of how science announcements were communicated.

## Selection process

1. **Start with the existing science experiment.** The `science-scope` branch already compares EurekAlert! with HuffPost SCIENCE. The EurekAlert! experiment retained 480,281 releases through March 2025. Within seven days of each event, the regular Top 20 found 0 of 29 in-range cases, the surge Top 10 found 8, and 12 cases had no matching event expression in a release title. These results establish a replay baseline and show where a single press-release source leaves evidence gaps.
2. **Compare candidates against the intended workflow.** Review each source's documented fields and access method. Check whether it can supply a dated stream for comparison, enough text to identify a specific research topic, and stable references for a Solar answer. Compare coverage by discipline and by document type.
3. **Choose sources by their contribution after deduplication.** Give each selected source a specific role. Identify overlap among research indexes, particularly when a preprint and a journal article describe the same study.
4. **Verify the decision with a common sample.** Collect the same 14 completed UTC days from the three current sources. Record the collection time and repeat the queries at a fixed later cutoff to observe records added after the first pull. Keep the historical EurekAlert! experiment on its documented date range. The selection below is based on published documentation and the repository's historical results. Current field coverage, missing-field rates, cross-source overlap, and indexing lag still require measurement.

[Existing science experiment](https://github.com/legendkimofficial/TrendPulse/blob/science-scope/experiments/results/science/summary.md)

## Selection criteria

| Criterion | What to verify | Why it matters |
|---|---|---|
| Scientific relevance and coverage | Count eligible records per field and identify fields each source adds after deduplication. Inspect a sample of assigned categories. | A source should contribute useful coverage for the sciences being monitored. Field-level comparisons also account for differences in publication volume. |
| Text suitable for topic detection | Measure title and abstract or summary availability. Check whether the text distinguishes specific methods, materials, or findings, and whether topic labels are usable. | Solar needs enough context to group related terms without merging distinct research topics. |
| Time suitable for surge detection | Inspect publication or submission date precision, first observation time, daily counts, backfill behavior, and collection gaps. | TrendPulse needs reliable dates and comparable denominators for the two windows. A metadata update can occur long after the underlying research was released. |
| Evidence and identity | Measure stable ID and resolvable link coverage. Inspect exact identifier matches and available preprint-to-journal links. | Solar should cite retrievable records. Repeated indexing and paper revisions should not inflate the signal. |
| Operational viability | Check pagination, rate and access limits, historical availability, reproducible queries, and terms for storing, displaying, and sending record text to Solar. | A source should support repeatable collection, a reproducible demo, and the intended handling of its content. |

For each source and field, report total records, eligible records, missing dates, usable abstracts or summaries, resolvable links, duplicates removed, and unique records added. Record query parameters, page retrieval status, and observed gaps in a collection manifest. Inspect a small sample of records and Solar candidate topics against their original sources. Apply the same eligibility rules to the numerator and denominator in both comparison periods. Mark a comparison as deferred if collection is incomplete or the field has insufficient support.

## Selected datasets

| Dataset | Role | Fields to extract | Conditions for use |
|---|---|---|---|
| **arXiv** | Current preprints, particularly in physics, astronomy, mathematics, and computing | Base arXiv ID, title, abstract, primary and secondary categories, first submission date, version or update date, and abstract-page URL | Keep versions under one base ID. Store first observation separately from submission time so the analysis can distinguish publication activity from when TrendPulse could observe it. |
| **Europe PMC** | Current life science and biomedical literature | Source and record ID, DOI or PMID where available, title, abstract, first publication date, publication type, available keywords or MeSH terms, and source link | Preserve the preprint and journal article types. Link them when supported by source identifiers or explicit metadata. Measure abstract and field coverage in the selected records. |
| **OpenAlex** | Current coverage in fields such as chemistry, materials science, and environmental science | Work ID, DOI, title, primary topic or field, publication date, publication-date precision, primary location, and abstract inverted index where available | Use day-precision publication dates for the weekly comparison. Measure how many eligible works and fields OpenAlex adds beyond the other research sources. Track records with missing abstracts and verify permitted text reuse. |
| **EurekAlert! (DataverseNL snapshot)** | Historical science communication and replay evaluation | Release ID, title, summary, posting date, subject, release type, institution, and release URL | Use the snapshot already adopted on `science-scope`, which ends in March 2025. Track release volume separately from research publication volume and review the dataset's CC BY-NC 4.0 license for the intended use. |

[arXiv API manual](https://info.arxiv.org/help/api/user-manual.html) · [Europe PMC REST API](https://europepmc.org/RestfulWebService) · [OpenAlex work attributes](https://help.openalex.org/data/works/attributes/) · [EurekAlert! dataset](https://doi.org/10.34894/EZO4JE)

**Alternatives reviewed.** Keep Crossref available for DOI and publication metadata enrichment if the sample identifies substantial gaps. Its bibliographic records may overlap with OpenAlex, so adoption as a separate detection source depends on additional usable coverage. GDELT GAL remains available for a future science-news comparison once the team has a tested science filter and a way to track syndicated coverage. HuffPost SCIENCE remains a historical comparator because its sparse daily counts limited the quality of the existing science ranking. [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) · [GDELT GAL overview](https://blog.gdeltproject.org/announcing-the-gdelt-article-list-rss-feed/)

## Data supplied to Solar

Normalize records to a source, record ID, canonical work ID where known, field, document type, title, optional abstract or summary, dated event with its precision, first observation time, and source URL. Retain source provenance when multiple records describe one study. Treat scholarly records and press releases as separate signals.

Start with the latest seven completed UTC days and the preceding seven days. The engine supplies counts, denominators, changes in share, and decayed activity by field and source. Solar retrieves candidates, statistics, and evidence from a common snapshot. It groups related terms, proposes a topic label, and evaluates the candidate using the size of the change, the amount of evidence, and corroboration where available. Store the assessment and supporting IDs so the team can compare Solar's decisions with independently reviewed cases. Validate cited IDs against the evidence returned to Solar.

## Decision

Adopt **arXiv, Europe PMC, and OpenAlex** for current research monitoring and **EurekAlert!** for historical evaluation. Confirm the current-source integration order from the common sample. OpenAlex's contribution to underrepresented fields and the amount of usable, citable text across all three sources are the first checks. The selection is ready for implementation once the team can reproduce a comparison snapshot and trace at least one Solar-assessed topic to its dated source records.

## Pipeline commands

Run the collector separately for each source. The example uses a completed 14-day UTC window. For current monitoring, replace both dates and retain the output from each collection attempt.

```sh
python -m science.pipeline collect --source arxiv --start 2026-12-07 --end 2026-12-20 --output data/science/arxiv.json
python -m science.pipeline collect --source europe_pmc --start 2026-12-07 --end 2026-12-20 --output data/science/europe_pmc.json
python -m science.pipeline collect --source openalex --start 2026-12-07 --end 2026-12-20 --output data/science/openalex.json
```

Set `OPENALEX_API_KEY` in the execution environment when running under an OpenAlex API account. Choose an `--as-of` timestamp at or after the latest completed collection that should appear in the snapshot. The example below uses that form. A batch collected after the cutoff is excluded.

```sh
python -m science.pipeline snapshot --end 2026-12-20 --as-of 2026-12-22T00:00:00Z --output data/science/snapshot.json data/science/arxiv.json data/science/europe_pmc.json data/science/openalex.json
```

Each batch captures normalized evidence, its UTC collection time, retrieval status, and record counts. The snapshot reports the sources with complete retrieval across both weeks, unique research works, their evidence and dates, counts by field and period, and source overlap. Coverage describes retrieval from the source index. It can change when a provider indexes records later, so keep earlier batch files for replay. Supply available prior batches as well as the two-week batches to identify earlier versions. A preprint beyond the collected history can only affect the first-publication decision if its record and relationship are available. The snapshot treats matching titles as review candidates.

An optional `--links` JSON file accepts verified links with `left` and `right` identifiers such as normalized `doi:10.…`, `evidence_url`, and an ISO UTC `observed_at`. These links apply only at or after their observation time. Output files are written atomically and retained for reproducibility. Use a new filename for a later snapshot.

To normalize the existing `science-scope` EurekAlert! export for historical evaluation, run the following command.

```sh
python -m science.pipeline archive --input data/raw/eurekalert_2025.jsonl.gz --output data/science/eurekalert.json
```

Run `python -m unittest science.test_pipeline` to verify the parser, pagination, cutoff, duplicate handling, and snapshot command with controlled data. The pipeline produces inputs for Solar evidence tools. The live Solar workflow and dashboard consume these inputs in a subsequent integration step.

## Live collection quality and decayed surges

From the repository root, run the three collectors for the most recent 14 completed UTC days and build a fixed comparison snapshot.

```sh
python -m science.pipeline run --output-dir data/processed/science/latest
```

Use `--start` and `--end` to choose a different 14-day window. The default cutoff is the time collection finishes. An explicit `--as-of` excludes any batch observed after that instant. For a historical cutoff, build from batch files already collected by then. The OpenAlex key is sent as an HTTPS authorization header. Collection output includes the public query, reported count, received count, page and retry status, and coverage gaps.

The command writes one JSON batch per source, `snapshot.json`, `quality.json`, `quality.md`, and `surges.json`. A source enters the comparison only after its successful batches cover both weeks. A completed zero-result search, a missing collection, and a field with insufficient sample size have distinct statuses. The OpenAlex contribution is measured against the other sources that completed the same window. The quality report records the providers available for that comparison.

To rebuild the reports separately from saved batches, use the same end date and UTC cutoff.

```sh
python -m science.pipeline snapshot --end 2026-12-20 --as-of 2026-12-21T04:00:00Z --output data/processed/science/snapshot.json data/processed/science/latest/arxiv.json data/processed/science/latest/europe_pmc.json data/processed/science/latest/openalex.json
python -m science.pipeline quality --snapshot data/processed/science/snapshot.json --output data/processed/science/quality.json data/processed/science/latest/arxiv.json data/processed/science/latest/europe_pmc.json data/processed/science/latest/openalex.json
python -m science.pipeline rank --snapshot data/processed/science/snapshot.json --short-half-life 3 --long-half-life 7 --min-recent-works 3 --output data/processed/science/surges.json
python -m unittest discover
```

Each unique work contributes its canonical title once. Title terms include unigrams and adjacent bigrams. Unicode normalization preserves scientific expressions such as `CO₂` as `co2`. The title tokenizer maps spelling variants such as `Li ion` and `solid state` to their hyphenated forms. Abstracts and source records stay in the snapshot for evidence retrieval by work ID.

The default half-lives are three and seven days. Each weight is `2^(-age / half_life)`, with age in UTC days from the snapshot end date. For each half-life, divide the total weight of works mentioning a term by the total weight of eligible works in that field. The surge score is the short share minus the long share in percentage points. The two unweighted seven-day counts are provided separately. A field needs at least one previous-period work and the configured minimum recent works. A surge candidate needs at least that many recent mentions and a positive score.

The output compares the recent raw-count ranking, weekly share-change ranking, and decay-based surge ranking computed over the same field and snapshot. Each ranking sorts its metric descending and breaks ties alphabetically. Candidate details and evidence are published for the union of the three top lists. The snapshot identifier is shared across the reports so downstream consumers can resolve the same evidence. Unavailable or partial collections are recorded in the quality report.

## Science assessment and dashboard

The dashboard evaluates and visualizes one immutable snapshot. It recalculates the three ranking views from that snapshot. Field selection, term detail, the 14-day mention-share chart, and cited works all use the same snapshot ID. The existing verified collection-gap snapshot is useful for exercising the unavailable-data state.

```sh
python -m science.dashboard --demo
python -m science.dashboard --snapshot science/validation/2026-12-21/snapshot.json
```

Open `http://127.0.0.1:5003`. Demo mode uses fictional works and labels the data as synthetic. Pass the output of `science.pipeline run` as `--snapshot` to display collected research.

Enter the Solar API key in the local dashboard. The server keeps it in memory until disconnect or process exit. The evaluation CLI reads `UPSTAGE_API_KEY` from its environment. The default model is `solar-pro-4`, configurable with `UPSTAGE_MODEL`. Solar calls read-only tools for the selected field to list candidates, fetch measured statistics, and find dated evidence. Evidence includes titles, up to 600 characters of an available abstract, stable work IDs, and source links. Use only source material cleared for the intended API transfer when creating a snapshot.

The application validates that the model looked up each proposed term and that citations belong to the works it retrieved. Grouped terms must share recorded evidence with the selected term. A hot-topic verdict needs a positive, eligible signal and a recent citation. The page renders measured counts and scores from the snapshot. Missing credentials use the offline rule-based assessment. API failures and invalid answers use an explicitly labeled offline fallback.

[Upstage Chat Completions API](https://console.upstage.ai/api/chat)

### Evaluation and replay

```sh
python -m science.evaluate --demo --output data/processed/science/demo-evaluation.json
python -m science.evaluate --snapshot data/processed/science/latest/snapshot.json --reviews reviewed-science-cases.json --output data/processed/science/solar-evaluation.json
python -m unittest discover
```

For real data, use a JSON object with the exact `snapshot_id` and a `cases` array. Each review contains a `field`, `term`, and `expected` verdict (`hot_topic`, `watch`, or `insufficient_evidence`). Freeze the review labels before invoking Solar. The result tracks unavailable candidates, verdict mismatches, hot-topic matches, false positives, and misses. Inspect response modes before reporting model quality. Offline and synthetic evaluations exercise the pipeline and can be repeated locally.


### Independent collection and session credentials

Run these in separate terminals from the repository root.

```sh
python -m science.collector --output-root data/processed/science/history --interval-minutes 60
python -m science.dashboard --latest-dir data/processed/science/history
```

The collector uses the existing 14-day pipeline, preserves each run, and continues when the dashboard terminates. Use `--once` to perform one collection from an external scheduler. The collector needs its own running host. An OpenAlex credential, when available, is configured independently.

Reload the dashboard to open the last eligible published run. The dashboard reports the latest collection separately when it has a gap. The results keep their collection time and snapshot ID, including runs with incomplete coverage. Candidates await assessment until a user requests it. The dashboard binds to loopback. Saving a key in the form only changes that server process's memory. Browser reloads reuse that key, and restarting the server requires re-entry. Disconnect clears the key for subsequent requests.

### Resume a fixed window

```powershell
git pull --ff-only origin project-plan
python -m science.collector --once --source arxiv --start 2026-12-07 --end 2026-12-20 --timeout 30 --import-batch data/processed/science/arxiv-20261207-08.json --output-root data/processed/science/history
python -m science.dashboard --latest-dir data/processed/science/history
```

A collector run uses two-day UTC chunks by default and publishes each completed chunk immediately to `completed-batches/`. A later run reuses saved coverage and requests the dates still missing. Failed attempts are recorded in the run directory. `--import-batch` seeds the cache with an existing complete collector export. If access is rejected or rate-limited, remaining ranges for that provider are left for a later run. Start the dashboard in a separate shell to view collection results as they are published.

For live validation, confirm an eligible snapshot, check a rendered candidate against its evidence records, and use the dashboard's ephemeral key entry for a Solar assessment. Preserve the response mode and tool trace for an authenticated run.

### Field-level candidate comparison

Select a field and click **분야 후보 비교**. The dashboard offers Solar up to three candidates from the decay, weekly share-change, and raw-count rankings. Terms with identical supporting work sets count as one comparison candidate. Solar must fetch both statistics and evidence for every selected comparison candidate before naming a topic. The page shows the selected term's decay score, the candidates actually compared, and citations drawn from the same snapshot. The single-term assessment remains available for individual investigations. An offline result uses the leading available ranking candidate and displays the offline mode.
