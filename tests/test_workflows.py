"""Guard the GitHub Action's safety properties against accidental edits (plain text checks, no YAML dependency)."""

import re

from conftest import ROOT

TEXT = (ROOT / ".github" / "workflows" / "spec2code-review.yml").read_text()
REVIEW = "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))  # config, not comments


def _run_blocks(text: str) -> str:
    """Only the shell scripts (`run:` values), where ${{ }} interpolation of user input would be dangerous."""
    out, inside, indent = [], False, 0
    for line in text.splitlines():
        m = re.match(r"^(\s*)(?:- )?run: ?(.*)$", line)
        if m:
            inside, indent = True, len(m.group(1))
            out.append(m.group(2))
        elif inside and (not line.strip() or len(line) - len(line.lstrip()) > indent):
            out.append(line)
        else:
            inside = False
    return "\n".join(out)


def test_review_workflow_never_runs_with_secrets_on_forks():
    assert "pull_request_target" not in REVIEW
    assert "if: github.event.pull_request.head.repo.full_name == github.repository" in REVIEW


def test_review_workflow_can_only_read_code_and_comment():
    permissions = REVIEW.split("permissions:")[1].split("\n\n")[0]
    assert "contents: read" in permissions and "pull-requests: write" in permissions
    assert "contents: write" not in REVIEW and "persist-credentials: false" in REVIEW
    for forbidden in ("git push", "gh pr review", "--approve", "gh pr merge"):
        assert forbidden not in REVIEW


def test_pr_text_is_never_interpolated_into_a_shell_script():
    scripts = _run_blocks(REVIEW)
    assert "github.event.pull_request.title" not in scripts and "github.event.pull_request.body" not in scripts
    assert "secrets." not in scripts  # secrets reach the script only through env


def test_reviewer_and_prd_come_from_the_base_commit():
    assert "ref: ${{ github.event.pull_request.base.sha }}" in REVIEW
    assert '--prd "tool/$PRD_PATH"' in REVIEW and "pip install ./tool" in REVIEW
