# Template: single-column

- **Type:** CV
- **Source extension:** .tex
- **Engine/toolchain:** pdflatex (MiKTeX)
- **Page limit:** 1 page(s)
- **Fonts:** Latin Modern Sans (system font - installed by MiKTeX's `lmodern` package)
- **Class/packages:** standard `article`; `geometry`, `fontenc`, `inputenc`, `lmodern`, `xcolor`, `hyperref`, `tabularx`, and `titlesec`

## Compile command

    pdflatex -interaction=nonstopmode -halt-on-error <file>.tex

## Style rules

- Use a centered name, target role, city, phone, email, and professional links.
- Keep the section order: summary, education, experience, projects, technical skills, achievements and certifications.
- Use a compact black, single-column, sans-serif layout with uppercase section headings and thin divider rules.
- Keep one page; prioritize role-relevant facts and shorten lower-priority bullets if content overflows.
- Replace every bracketed placeholder with a reviewed candidate fact. Do not invent metrics, credentials, or responsibilities.

## Known pitfalls

- Escape LaTeX reserved characters in candidate-provided text (`%`, `&`, `#`, `_`, `$`, `{`, and `}`) before compiling.
- Long summaries, company names, dates, or skill groups can overflow the one-page budget; shorten or wrap content deliberately and compile again.
- `pdflatex` and the listed MiKTeX packages must be available on `PATH` on the machine compiling an application.
