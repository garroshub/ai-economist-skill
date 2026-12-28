import email.message
import io
import os
import urllib.error
from unittest.mock import patch

from ai_economist.data import fetchers


def test_user_agent_is_not_spoofed_google_agent():
    assert "Google-Agent" not in fetchers.DEFAULT_USER_AGENT
    assert "AI-Economist-Skill" in fetchers.DEFAULT_USER_AGENT


def test_redact_url_hides_api_key():
    raw = "https://api.stlouisfed.org/fred/series/observations?series_id=GDPC1&api_key=abc123SECRET&file_type=json"
    redacted = fetchers._redact_url(raw)
    assert "abc123SECRET" not in redacted
    assert "api_key=***" in redacted


def test_fred_fallback_csv_to_html_table():
    sample_html = """
    <html><body>
      <table id="data-table-observations">
        <tr><th>2026-01-01</th><td>24,274.383</td></tr>
        <tr><th>2026-04-01</th><td>24,408.011</td></tr>
      </table>
      <div id="extra-rows">#2025-10-01 | 24,100.500 #2025-07-01 | .</div>
    </body></html>
    """

    def fake_get(url: str, timeout: int = 45, retries: int = 3) -> str:
        if "fredgraph.csv" in url:
            raise RuntimeError("HTTP 403 Forbidden")
        if "/data/GDPC1" in url:
            return sample_html
        raise AssertionError(f"Unexpected URL: {url}")

    with patch.dict(os.environ, {"FRED_API_KEY": ""}, clear=False):
        with patch.object(fetchers, "http_get_text", side_effect=fake_get):
            s = fetchers.fetch_fred_series("GDPC1")
    assert len(s) == 3
    assert float(s.loc["2025-10-01"]) == 24100.5
    assert float(s.loc["2026-04-01"]) == 24408.011


def test_fred_api_key_primary_and_csv_fallback():
    sample_json = '{"observations": [{"date": "2026-01-01", "value": "24274.383"}, {"date": "2026-04-01", "value": "."}]}'
    sample_csv = "observation_date,GDPC1\n2026-01-01,24274.383\n2026-04-01,24408.011\n"

    def fake_api_ok(url: str, timeout: int = 45, retries: int = 3) -> str:
        assert "api.stlouisfed.org" in url
        return sample_json

    with patch.dict(os.environ, {"FRED_API_KEY": "0123456789abcdef0123456789abcdef"}, clear=False):
        with patch.object(fetchers, "http_get_text", side_effect=fake_api_ok):
            s = fetchers.fetch_fred_series("GDPC1")
    assert len(s) == 1
    assert float(s.iloc[0]) == 24274.383

    def fake_api_fail_csv_ok(url: str, timeout: int = 45, retries: int = 3) -> str:
        if "api.stlouisfed.org" in url:
            raise RuntimeError("HTTP 500 Internal Server Error")
        if "fredgraph.csv" in url:
            return sample_csv
        raise AssertionError(f"Unexpected URL: {url}")

    with patch.dict(os.environ, {"FRED_API_KEY": "0123456789abcdef0123456789abcdef"}, clear=False):
        with patch.object(fetchers, "http_get_text", side_effect=fake_api_fail_csv_ok):
            s2 = fetchers.fetch_fred_series("GDPC1")
    assert len(s2) == 2
    assert float(s2.loc["2026-04-01"]) == 24408.011


def test_http_error_message_includes_status_code():
    hdrs = email.message.Message()
    hdrs["Server"] = "AkamaiGHost"
    err = urllib.error.HTTPError(
        url="https://fred.stlouisfed.org/graph/fredgraph.csv?id=GDPC1",
        code=403,
        msg="Forbidden",
        hdrs=hdrs,
        fp=io.BytesIO(b"Access Denied by Akamai"),
    )
    with patch.object(fetchers.urllib.request, "urlopen", side_effect=err):
        with patch.object(fetchers.shutil, "which", return_value=None):
            try:
                fetchers.http_get_text(
                    "https://fred.stlouisfed.org/graph/fredgraph.csv?id=GDPC1",
                    timeout=5,
                    retries=1,
                )
                raise AssertionError("Expected RuntimeError")
            except RuntimeError as exc:
                msg = str(exc)
                assert "HTTP 403 Forbidden" in msg
                assert "Server=AkamaiGHost" in msg
                assert "Access Denied" in msg
