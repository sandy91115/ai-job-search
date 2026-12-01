import pytest

from jobsearch.core.exceptions import ConfigurationError
from jobsearch.models import ApplicationDocument
from jobsearch.services.application_drafts import _compile_spec, _selected_cv


def test_active_cv_uses_registered_source_and_records_compile_settings(workspace):
    source = workspace / "templates/cv/single-column/template.tex"
    source.parent.mkdir(parents=True)
    source.write_text(r"\documentclass[10pt,a4paper]{article}", encoding="utf-8")
    guidance = """<!-- BEGIN ACTIVE-TEMPLATE -->
> **Active template override: `single-column`**
> - **Compile command:** `pdflatex -halt-on-error <file>.tex`
> - **Page limit:** exactly 1 page(s)
<!-- END ACTIVE-TEMPLATE -->
"""

    skeleton, settings = _selected_cv(workspace, guidance)
    assert skeleton == source.read_text(encoding="utf-8")
    assert _compile_spec(
        ApplicationDocument(kind="cv_source", context={"cv_template_compile": settings})
    ) == ("pdflatex", 1)
    assert _compile_spec(ApplicationDocument(kind="cv_source", context={})) == ("lualatex", 2)

    unsafe = guidance.replace("-halt-on-error", "-shell-escape")
    with pytest.raises(ConfigurationError, match="direct LaTeX compile command"):
        _selected_cv(workspace, unsafe)
