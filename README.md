# pashto-english-dataset

Scraped data from the Khyber News site for fine tuning.

## Khyber News scraper

The `scripts/scrape_khybernews.py` script fetches articles from the Khyber News WordPress REST API and builds
parallel Pashto/English sentence pairs using the translation metadata exposed by the site. The script only uses
Python's standard library so it can run in restricted environments.

### Usage

```bash
python scripts/scrape_khybernews.py \
  --base-url https://khybernews.tv \
  --lang-a en \
  --lang-b ps \
  --output data/khybernews_parallel.jsonl
```

### Notes

- If the site uses a different language query parameter, override `--lang-param`.
- If no data is returned, check the REST endpoint in `--endpoint` or increase `--max-pages`.
- The output file is JSONL with `source_sentence` and `target_sentence` fields suitable for machine translation.
