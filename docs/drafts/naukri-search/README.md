# Naukri Search Skill Investigation

Status: **automated portal registration blocked**.

On 30 November 2026 the repository's robots check again reported Naukri's
`/python-developer-jobs` path as disallowed for `Claude-User`. The canonical
web research workflow sends disallowed requests to employer career pages.
Portal registration requires a successful live search and detail check with
the adapter. Personal use approval and a normal browser visit do not establish
permitted access for that adapter.

## Import a posting you find manually

Search Naukri in your browser and open the listing. Prefer the employer's own
posting URL and full description when available. Save a UTF-8 JSON array with
one object per posting, including `title`, `company`, `url`, and `posting_text`.
An optional `location` field can record the city. Replace the example values
below with the listing title, company, posting URL, and full posting text.

```json
[
  {
    "title": "Python Developer",
    "company": "Example Company",
    "url": "https://example.com/careers/python-developer",
    "location": "Noida, India",
    "posting_text": "Paste the full job posting here."
  }
]
```

From the project root, import the file and rank it with your approved profile
and configured model.

```powershell
.\.venv\Scripts\jobsearch.exe jobs import .\naukri-jobs.json --portal naukri-manual
.\.venv\Scripts\jobsearch.exe jobs rank --limit 10 --top 5
```
