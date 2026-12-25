"""Black-box tests for ``anticline.issue_report.issue`` (ADR-0022 Decisions 2, 3)."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from anticline.issue_report import (
    FIELD_ENV,
    FIELD_LOG,
    FIELD_WHAT,
    MAX_URL_CHARS,
    BugReport,
    IssueDraft,
    IssueTarget,
    RedactionRules,
    build_draft,
    is_issue_url,
    issue_url,
)

RULES = RedactionRules(usernames=("david",), home_dirs=("C:\\Users\\David",))
TARGET = IssueTarget("octo-org", "my.repo_1")


def report(
    title: str = "T",
    description: str = "It broke.",
    env: tuple[tuple[str, str], ...] = (("App", "1.0"), ("GPU", "X")),
    log: tuple[str, ...] = ("a", "b"),
) -> BugReport:
    return BugReport(title=title, description=description, environment=env, log_lines=log)


def decode(url: str) -> dict[str, str]:
    return dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))


class TestIssueTarget:
    def test_defaults(self) -> None:
        t = IssueTarget("a", "b")
        assert t.template == "bug_report.yml"

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"owner": "", "repo": "r"},
            {"owner": "-a", "repo": "r"},
            {"owner": "a_b", "repo": "r"},
            {"owner": "a" * 40, "repo": "r"},
            {"owner": "a/b", "repo": "r"},
            {"owner": "..", "repo": "r"},
            {"owner": "a\n", "repo": "r"},
            {"owner": "a b", "repo": "r"},
            {"owner": "o", "repo": ""},
            {"owner": "o", "repo": "."},
            {"owner": "o", "repo": ".."},
            {"owner": "o", "repo": "a/b"},
            {"owner": "o", "repo": "a\\b"},
            {"owner": "o", "repo": "r\n"},
            {"owner": "o", "repo": "r" * 101},
            {"owner": "o", "repo": "r?x"},
            {"owner": "o", "repo": "r", "template": ""},
            {"owner": "o", "repo": "r", "template": "x.txt"},
            {"owner": "o", "repo": "r", "template": ".yml.x"},
            {"owner": "o", "repo": "r", "template": "../x.yml"},
            {"owner": "o", "repo": "r", "template": "x.yml\n"},
            {"owner": "o", "repo": "r", "template": "a/b.yml"},
            {"owner": "o", "repo": "r", "template": "a" * 101 + ".yml"},
        ],
    )
    def test_rejects(self, kwargs: dict[str, str]) -> None:
        with pytest.raises(ValueError, match=r"\S"):
            IssueTarget(**kwargs)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"owner": "a", "repo": "r"},
            {"owner": "a" * 39, "repo": "r" * 100},
            {"owner": "A-b-9", "repo": ".github"},
            {"owner": "o", "repo": "a.b_c-d", "template": "x.yaml"},
            {"owner": "o", "repo": "r", "template": "bug_report.yml"},
        ],
    )
    def test_accepts(self, kwargs: dict[str, str]) -> None:
        IssueTarget(**kwargs)

    def test_frozen(self) -> None:
        with pytest.raises(AttributeError):
            TARGET.owner = "x"  # type: ignore[misc]


class TestBuildDraft:
    def test_field_order_and_ids(self) -> None:
        d = build_draft(report(), RULES)
        assert [k for k, _ in d.fields] == [FIELD_WHAT, FIELD_ENV, FIELD_LOG]
        assert (FIELD_WHAT, FIELD_ENV, FIELD_LOG) == ("what-happened", "environment", "log")

    def test_env_lines(self) -> None:
        d = dict(build_draft(report(), RULES).fields)
        assert "App: 1.0" in d[FIELD_ENV]
        assert "GPU: X" in d[FIELD_ENV]
        assert d[FIELD_ENV].index("App") < d[FIELD_ENV].index("GPU")

    def test_env_value_one_line(self) -> None:
        d = dict(build_draft(report(env=(("K", "a\nb\r\nc"),)), RULES).fields)
        assert len(d[FIELD_ENV].strip().splitlines()) == 1

    def test_title_used(self) -> None:
        assert build_draft(report(title="My title"), RULES).title == "My title"

    def test_title_fallback_first_nonempty_line(self) -> None:
        d = build_draft(report(title="", description="\n\n  First line \nsecond"), RULES)
        assert d.title == "First line"

    def test_title_fallback_default(self) -> None:
        assert build_draft(report(title="", description="  \n "), RULES).title == "Bug report"

    def test_title_bounded_one_line(self) -> None:
        d = build_draft(report(title="x\ny" * 200), RULES)
        assert "\n" not in d.title
        assert len(d.title) <= 100

    def test_log_tail(self) -> None:
        lines = tuple(f"line{i:03d}" for i in range(100))
        d = dict(build_draft(report(log=lines), RULES, max_log_lines=40).fields)
        out = d[FIELD_LOG]
        assert "line099" in out
        assert "line060" in out
        assert "line059" not in out
        assert out.index("line060") < out.index("line099")

    def test_default_log_is_40_lines(self) -> None:
        lines = tuple(f"line{i:03d}" for i in range(100))
        out = dict(build_draft(report(log=lines), RULES).fields)[FIELD_LOG]
        assert "line060" in out
        assert "line059" not in out

    def test_log_omitted(self) -> None:
        d = build_draft(report(), RULES, include_log=False)
        assert FIELD_LOG not in dict(d.fields)

    def test_log_omitted_when_empty(self) -> None:
        assert FIELD_LOG not in dict(build_draft(report(log=()), RULES).fields)

    def test_description_bounded(self) -> None:
        d = dict(build_draft(report(description="x" * 10_000), RULES, max_description=100).fields)
        assert len(d[FIELD_WHAT]) <= 108

    def test_description_html_comment_escaped(self) -> None:
        d = dict(build_draft(report(description="a <!-- hidden --> b"), RULES).fields)
        assert "<!--" not in d[FIELD_WHAT]

    def test_log_and_env_fences_broken(self) -> None:
        d = dict(build_draft(report(env=(("k", "```"),), log=("```evil",)), RULES).fields)
        assert "```" not in d[FIELD_ENV]
        assert "```" not in d[FIELD_LOG]

    def test_redaction_everywhere(self) -> None:
        r = report(
            title="crash for david",
            description="C:\\Users\\David\\x.txt by david@example.com",
            env=(("Path", "C:\\Users\\David\\p"),),
            log=("ip 192.168.1.5 user david",),
        )
        d = build_draft(r, RULES)
        blob = d.title + "".join(v for _, v in d.fields)
        assert "david" not in blob.lower()
        assert "192.168.1.5" not in blob

    def test_zero_width_inside_token_still_redacted(self) -> None:
        token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
        hidden = token[:10] + "\u200b" + token[10:20] + "\u2060" + token[20:]
        r = report(
            title=hidden,
            description=f"tok {hidden}",
            env=(("t", hidden),),
            log=(f"tok {hidden}",),
        )
        d = build_draft(r, RULES)
        blob = d.title + "".join(v for _, v in d.fields)
        assert token[4:] not in blob
        assert token[10:20] not in blob
        assert "\u200b" not in blob
        assert "\u2060" not in blob

    def test_zero_width_inside_username_still_redacted(self) -> None:
        d = build_draft(report(description="da\u200bvid was here"), RULES)
        assert "david" not in dict(d.fields)[FIELD_WHAT].lower()

    def test_preview_has_title_and_fields(self) -> None:
        d = build_draft(report(title="PT"), RULES)
        p = d.preview()
        assert "PT" in p
        for _, v in d.fields:
            assert v in p


def _draft(**kw: object) -> IssueDraft:
    return build_draft(report(**kw), RULES)  # type: ignore[arg-type]


class TestIssueUrl:
    def test_prefix_and_valid(self) -> None:
        url = issue_url(TARGET, _draft())
        assert url.startswith("https://github.com/octo-org/my.repo_1/issues/new?")
        assert is_issue_url(url)

    def test_decodes_to_draft(self) -> None:
        d = _draft(title="Hi & bye = ok", description="a b\nc #1 %20 é")
        q = decode(issue_url(TARGET, d))
        assert q["template"] == "bug_report.yml"
        assert q["title"] == d.title
        for k, v in d.fields:
            # An empty field may be left out of the URL entirely.
            assert q.get(k, "") == v

    def test_template_in_url(self) -> None:
        url = issue_url(IssueTarget("o", "r", "x.yaml"), _draft())
        assert decode(url)["template"] == "x.yaml"

    def test_no_raw_specials(self) -> None:
        url = issue_url(TARGET, _draft(description="a b\n#&=?"))
        assert " " not in url
        assert "\n" not in url
        assert urlsplit(url).fragment == ""

    def test_default_limit_is_7000(self) -> None:
        assert MAX_URL_CHARS == 7000

    def test_long_log_cut_oldest_first_with_note(self) -> None:
        lines = tuple(f"entry-{i:04d}" for i in range(300))
        d = build_draft(report(log=lines), RULES, max_log_lines=300)
        url = issue_url(TARGET, d, max_chars=1500)
        assert len(url) <= 1500
        log = decode(url)[FIELD_LOG].splitlines()
        assert re.fullmatch(r"\(\d+ earlier lines? cut\)", log[0]), log[0]
        n = int(re.search(r"\d+", log[0]).group())  # type: ignore[union-attr]
        kept = log[1:]
        assert kept, "some lines should remain"
        assert kept[-1] == "entry-0299"
        assert kept == list(lines[-len(kept) :])
        assert n + len(kept) == len(lines)

    def test_no_note_when_it_fits(self) -> None:
        url = issue_url(TARGET, _draft())
        assert "earlier" not in decode(url)[FIELD_LOG]

    def test_huge_description_shortened(self) -> None:
        d = build_draft(report(description="word " * 5000), RULES, max_description=100_000)
        url = issue_url(TARGET, d, max_chars=2000)
        assert len(url) <= 2000
        assert decode(url)[FIELD_WHAT].startswith("word")

    @settings(max_examples=40, deadline=None)
    @given(
        description=st.text(max_size=6000),
        log=st.lists(st.text(max_size=300), max_size=150),
        env=st.lists(st.tuples(st.text(max_size=80), st.text(max_size=400)), max_size=20),
        title=st.text(max_size=300),
        max_chars=st.integers(400, 9000),
    )
    def test_property_always_within_limit(
        self,
        description: str,
        log: list[str],
        env: list[tuple[str, str]],
        title: str,
        max_chars: int,
    ) -> None:
        d = build_draft(
            BugReport(title, description, tuple(env), tuple(log)),
            RULES,
            max_log_lines=150,
            max_description=6000,
        )
        url = issue_url(TARGET, d, max_chars=max_chars)
        assert len(url) <= max_chars
        assert url.startswith("https://github.com/octo-org/my.repo_1/issues/new?")
        assert is_issue_url(url)

    @settings(max_examples=40, deadline=None)
    @given(st.text(max_size=300), st.lists(st.text(max_size=100), max_size=20))
    def test_property_roundtrip_when_it_fits(self, description: str, log: list[str]) -> None:
        d = build_draft(report(description=description, log=tuple(log)), RULES)
        url = issue_url(TARGET, d, max_chars=1_000_000)
        q = decode(url)
        assert q["title"] == d.title
        for k, v in d.fields:
            # An empty field may be left out of the URL entirely.
            assert q.get(k, "") == v


class TestV2Draft:
    def test_description_pre_cut_bounds_work(self) -> None:
        import time

        big = "a@b.c 192.168.0.1 " * 400_000
        start = time.perf_counter()
        d = build_draft(report(description=big), RULES, max_description=100)
        assert time.perf_counter() - start < 4.0
        assert len(dict(d.fields)[FIELD_WHAT]) <= 108

    def test_title_cut(self) -> None:
        d = build_draft(report(title="t" * 100_000), RULES)
        assert len(d.title) <= 100
