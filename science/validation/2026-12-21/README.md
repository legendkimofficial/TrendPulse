# Science pipeline validation

The live collection queried December 7–20, 2026 UTC. The snapshot and reports in this directory share the cutoff recorded inside each file. The results cover attempts that returned a manifest before that cutoff. The status is `collection_gap`. No provider demonstrated complete retrieval across the full 14 days, so the live snapshot has no eligible research works and the surge report has no ranked fields. The partial samples establish that some API responses could be parsed.

| Source | Live evidence captured | Collection outcome |
|---|---|---|
| arXiv | 14,400 rows across overlapping attempts and 10,000 distinct normalized source records. The monitored request initially reported 18,696 results. | One attempt returned HTTP 500 after retrieving 10,000 rows, one observed the reported total change from 18,696 to 18,944 on page 22, and shorter retries timed out. |
| Europe PMC | Three pages with 600 normalized records out of 46,172 reported results. | The bounded diagnostic stopped at page three. The short full-window retry timed out on the initial page. |
| OpenAlex | No records or result total were received. | The first attempt returned HTTP 429. The short retry timed out. No OpenAlex API key was configured for these attempts. |

The counts and coverage rates are in [quality.md](quality.md) and the page/retry audit is in [quality.json](quality.json). The date, abstract, and source URL percentages describe the collected sample. No cross-source identifier match was found in the saved partial samples. OpenAlex's incremental contribution and live candidate scores remain unmeasured.

## Controlled verification

`python -m unittest discover` ran 81 tests.

The controlled material-science fixture has 12 eligible works in each week. A duplicate record from another source is attached to the same canonical work. The fixture produces the following scores at the default 3-day and 7-day half-lives.

| Term | Previous seven days | Recent seven days | Short weighted share | Long weighted share | Decayed change |
|---|---:|---:|---:|---:|---:|
| `co2` | 0/12 | 3/12 | 20.8607% | 16.6667% | +4.1940 pp |
| `quasiparticle` | 6/12 | 6/12 | 50.0000% | 50.0000% | 0 pp |
| `graphene` | 3/12 | 0/12 | 4.1393% | 8.3333% | −4.1940 pp |

The raw-count ranking puts `quasiparticle` first. The decayed ranking includes `co2` and its three supporting synthetic works. Tests also verify deterministic tie ordering, field isolation, count denominators, version and cross-source duplicate handling, cutoff replay, provider count drift, retry auditing, and distinction among collection gaps, zero-result searches, and insufficient samples.

## Reproduce the collection

Run from the repository root. Use a fresh output directory for each attempt.

```sh
python -m science.pipeline run --start 2026-12-07 --end 2026-12-20 --timeout 15 --output-dir data/processed/science/stage12-next
```

If an arXiv offset query fails at a high offset, collect smaller disjoint ranges using `collect --source arxiv --start … --end …`, then supply those batches with the Europe PMC and OpenAlex batches to `snapshot`. To recheck OpenAlex access, configure the account's `OPENALEX_API_KEY` in the shell environment. See the [pipeline commands](../../SCIENCE_DATASET_SELECTION.md#live-collection-quality-and-decayed-surges) for rebuilding quality and candidate outputs against a saved snapshot. The repository includes the compact validation reports and excludes raw response records.

## Solar assessment and dashboard validation

The dashboard replays a fictional 112-work, two-field corpus through the same snapshot and ranking contract. The [offline demo evaluation](demo-evaluation.json) matched four preassigned verdicts, including two rising topics. Those labels validate the fixture and reporting flow.

Controlled Solar tests used a simulated Upstage transport. They checked tool calls and argument scope, grouping related terms with shared work IDs, rejecting fabricated citations, and falling back after API or validation failure. The latest full suite ran **88 tests**.

Chromium checks at **1280 px and 375 px** exercised the field filter, ranking switch, 14-day chart, evidence panel, and offline assessment with no page errors. The committed collection snapshot rendered its collection-gap notice and disabled candidate browsing. A live Solar run needs configured Upstage credentials, which were unavailable. Real-data model quality also requires an eligible research snapshot and independently reviewed labels.

## Windows collection follow-up

The following observations come from the operator's PowerShell transcript. The run files remain on the operator's PC.

| Source | Records received in the full-window attempt | Reported outcome |
|---|---:|---|
| arXiv | 10,000 | Incomplete after HTTP 500 |
| Europe PMC | 9,600 | Incomplete after a connection timeout |
| OpenAlex | 200 | Incomplete after HTTP 401 |

The collector ran from the repository root and wrote run `run-20261221T061753257066Z` under `data/processed/science/history`. It returned exit code 1 with `collection_gap` and zero eligible research works. Each source had returned records, but none completed the full comparison window.

A separate arXiv query covering December 7–8, 2026 UTC returned `complete` with **3,722 records**. The local batch was written to `data/processed/science/arxiv-20261207-08.json`. The remaining dates, a complete real-data snapshot, candidate evidence, and an authenticated Solar assessment still require verification. The successful short query supports date partitioning as a recovery strategy. The error transcript does not establish a provider-wide pagination limit.

### Completion criteria

1. Collect the remaining dates in short batches and combine successful batches into one eligible 14-day snapshot. Record any coverage exclusions and preserve the manifests.
2. Reproduce at least one real surge. Check the recent and previous counts, decayed score, and cited work IDs against the snapshot.
3. Verify one authenticated Solar response on that snapshot. Record the response mode, tool calls, and citation validation. Use independently reviewed examples for a model-quality claim.
4. For repeated operation, partition collection automatically, retain successful date ranges, retry missing ranges, and show progress by source and date. An incomplete run should remain visible while the dashboard can still open the last eligible snapshot.
