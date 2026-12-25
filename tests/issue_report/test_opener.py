"""Black-box tests for ``anticline.issue_report.opener`` (ADR-0022 Interface)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from anticline.issue_report import is_issue_url, open_issue

GOOD = "https://github.com/octo/repo/issues/new?template=bug_report.yml&title=x"


class TestIsIssueUrl:
    @pytest.mark.parametrize(
        "url",
        [
            GOOD,
            "https://github.com/octo/repo/issues/new",
            "https://github.com/a/b.c_d-e/issues/new?title=%0Ax%20y",
        ],
    )
    def test_accepts(self, url: str) -> None:
        assert is_issue_url(url)

    @pytest.mark.parametrize(
        "url",
        [
            "",
            "http://github.com/o/r/issues/new",
            "ftp://github.com/o/r/issues/new",
            "javascript:alert(1)",
            "data:text/html,hi",
            "file:///etc/passwd",
            "//github.com/o/r/issues/new",
            "github.com/o/r/issues/new",
            "https://github.com.evil.com/o/r/issues/new",
            "https://evil.com/github.com/o/r/issues/new",
            "https://evil.com/o/r/issues/new",
            "https://www.github.com/o/r/issues/new",
            "https://GitHub.com.evil.com/o/r/issues/new",
            "https://user@github.com/o/r/issues/new",
            "https://user:pw@github.com/o/r/issues/new",
            "https://github.com@evil.com/o/r/issues/new",
            "https://evil.com@github.com/o/r/issues/new",
            "https://github.com:443/o/r/issues/new",
            "https://github.com:8080/o/r/issues/new",
            "https://github.com\\@evil.com/o/r/issues/new",
            "https://github.com/o\\r/issues/new",
            "https://github.com/o/r/issues/new\\x",
            " https://github.com/o/r/issues/new",
            "https://github.com/o/r/issues/new ",
            "https://github.com/o/r/issues/new\n",
            "https://github.com/o/r/issues/new?a=b c",
            "https://github.com/o/r/issues/new\r\nHost: evil",
            "https://github.com/o/r/issues/new\t",
            "https://github.com/o/r/issues/new\x00",
            "https://github.com/o/r/issues/new\x7f",
            "https://github.com/o/r/issues/new\u200b",
            "https://github.com/o/r/issues",
            "https://github.com/o/r/issues/new/extra",
            "https://github.com/o/r/pull/new",
            "https://github.com/o/r/issues/1",
            "https://github.com/o/issues/new",
            "https://github.com/o/r/x/issues/new",
            "https://github.com/o/../issues/new",
            "https://github.com/o/r/issues/new/../../../x",
            "https://github.com//r/issues/new",
            "https://github.com/",
            "https://github.com",
        ],
    )
    def test_rejects(self, url: str) -> None:
        assert not is_issue_url(url)

    @given(st.text(max_size=100))
    def test_property_never_raises(self, text: str) -> None:
        assert isinstance(is_issue_url(text), bool)

    @given(st.text(max_size=100))
    def test_property_accepted_means_github_issue_page(self, text: str) -> None:
        if is_issue_url(text):
            assert text.startswith("https://github.com/")
            assert "/issues/new" in text
            assert not any(c.isspace() or ord(c) < 32 or c == "\\" for c in text)


class TestOpenIssue:
    def test_good_url_returns_opener_result(self) -> None:
        seen: list[str] = []

        def opener(url: str) -> bool:
            seen.append(url)
            return True

        assert open_issue(GOOD, opener=opener) is True
        assert seen == [GOOD]

    def test_false_result_passed_through(self) -> None:
        assert open_issue(GOOD, opener=lambda _u: False) is False

    @pytest.mark.parametrize(
        "url",
        [
            "http://github.com/o/r/issues/new",
            "https://github.com.evil.com/o/r/issues/new",
            "javascript:alert(1)",
            "https://github.com/o/r/issues/new\n",
            "https://user@github.com/o/r/issues/new",
            "",
        ],
    )
    def test_bad_url_raises_and_never_opens(self, url: str) -> None:
        calls: list[str] = []

        def opener(u: str) -> bool:
            calls.append(u)
            return True

        with pytest.raises(ValueError, match=r"\S"):
            open_issue(url, opener=opener)
        assert calls == []
