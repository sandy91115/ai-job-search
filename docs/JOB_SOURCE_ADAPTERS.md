# Job source adapters

The runtime discovers Python adapters through the jobsearch.job_sources entry
point group. No portal adapters are bundled. This keeps portal commands and site
specific flags inside reviewed adapters instead of guessing from portal output.

An adapter is a zero argument factory returning an object with name, optional
source_kind (cli or websearch), and search(filters). Search receives a
JobSearchFilters object with query, optional location, a 14 day publication
window by default, and a result limit. It returns an iterable of mappings with:

- required title and HTTP(S) url
- company (may be null), location, date or posted_date
- optional deadline, employment_type, and description (a search-result snippet)
- optional `posting_text` containing the full posting body actually fetched from the
  job portal or employer page. Ranking never treats `description` as full text.

The runtime validates each record independently, removes standard tracking
parameters from URLs, filters dated stale results, and deduplicates against the
database, job_scraper/seen_jobs.json, job_search_tracker.csv, and the current
batch. One adapter failure does not cancel other sources. Run history stores counts
and exception type without storing raw exception text or job descriptions.

Register an adapter in its package metadata:

    [project.entry-points."jobsearch.job_sources"]
    my_portal = "my_portal_adapter:create_adapter"

Example contract:

    from jobsearch.schemas import JobSearchFilters

    class MyPortal:
        name = "my-portal"
        source_kind = "cli"

        def search(self, filters: JobSearchFilters):
            return [{
                "title": "Software Engineer",
                "company": "Example",
                "location": "Noida",
                "url": "https://jobs.example.test/123",
                "date": None,
                "description": "Untrusted posting text",
            }]

    def create_adapter():
        return MyPortal()

Use jobsearch jobs sources to inspect adapters, jobsearch jobs search to query
them, and jobsearch jobs runs to review isolated failures. When no adapter is
installed, export results to UTF-8 JSON and import them with
jobsearch jobs import <file> --portal <name> --source cli|websearch. The runtime
does not execute arbitrary commands or interpret portal skill Markdown as shell
instructions. Once records include `posting_text`, run `jobsearch jobs rank`; pass
an optional focus string as its first argument and use `--limit`, `--top`, and
`--all` to control the run. Scoring uses the
approved profile, canonical evaluation rubric, and posting text after the integrity
guard. A cache entry is reused only while all of its source fingerprints and versions
still match.
