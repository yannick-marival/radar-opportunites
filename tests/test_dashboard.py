"""Tableau de bord: failles XSS et revenu « nan »."""
import re
import sqlite3
from html.parser import HTMLParser

import pytest

import dashboard
import database

PAYLOAD_JS = "`${alert('tpl')}`'); alert('quote'); ('"


class Collector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.handlers, self.hrefs, self.scripts, self.tags = [], [], [], []
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        for name, value in attrs:
            if name.startswith("on"):
                self.handlers.append(value or "")
            if name == "href":
                self.hrefs.append(value or "")
        self._in_script = tag == "script"

    def handle_endtag(self, tag):
        self._in_script = False

    def handle_data(self, data):
        if self._in_script:
            self.scripts.append(data)


def _insert(**overrides):
    fields = dict(
        external_id="x:1", platform="X", niche="n", score=9,
        monetization_type="Recommandation d'outil", estimated_value="?",
        original_text="texte", summary="résumé", suggested_reply="r",
        dm_closing_script="d", url="https://x.com/a/status/1",
    )
    fields.update(overrides)
    return database.insert_opportunity(**fields)


@pytest.fixture
def client():
    database.init_database()
    return dashboard.app.test_client()


def _page(client):
    response = client.get("/")
    assert response.status_code == 200
    parser = Collector()
    parser.feed(response.get_data(as_text=True))
    return parser, response.get_data(as_text=True)


def test_no_injection_through_reply_dm_or_url(client):
    _insert(
        url="javascript:alert('url')",
        suggested_reply=PAYLOAD_JS,
        dm_closing_script=PAYLOAD_JS,
        summary="<script>alert('summary')</script>",
    )
    parser, html = _page(client)
    assert not any("alert" in h for h in parser.handlers), parser.handlers
    assert not any("alert" in s for s in parser.scripts)
    assert not any(h.strip().lower().startswith("javascript:") for h in parser.hrefs)
    assert "<script>alert('summary')" not in html
    # Le texte reste copiable tel quel via data-text
    assert "data-text=\"`${alert(&#39;tpl&#39;)}`&#39;); alert(&#39;quote&#39;); (&#39;\"" in html


def test_https_url_is_kept(client):
    _insert(url="https://x.com/a/status/1")
    parser, _ = _page(client)
    assert "https://x.com/a/status/1" in parser.hrefs


@pytest.mark.parametrize("raw", [
    '{"revenue": "nan"}',
    '{"revenue": NaN}',
    '{"revenue": "inf"}',
    '{"revenue": Infinity}',
    '{"revenue": -1}',
    '{"revenue": true}',
    '{"revenue": "abc"}',
    '{}',
    'pas du json',
])
def test_invalid_revenue_rejected(client, raw):
    opp_id = _insert()
    response = client.post(f"/api/opportunity/{opp_id}/revenue", data=raw,
                           content_type="application/json")
    assert response.status_code == 400
    assert database.get_all_opportunities()[0]["revenue"] == 0.0


def test_valid_revenue_saved(client):
    opp_id = _insert()
    response = client.post(f"/api/opportunity/{opp_id}/revenue", json={"revenue": "12.5"})
    assert response.status_code == 200
    assert database.get_stats()["total_revenue"] == 12.5


def test_legacy_non_finite_revenue_never_shows_nan_or_inf(client, isolated):
    _insert(external_id="x:1")
    _insert(external_id="x:2")
    with sqlite3.connect(isolated) as conn:
        conn.execute("UPDATE opportunities SET revenue = ? WHERE external_id = 'x:1'", (float("inf"),))
        conn.execute("UPDATE opportunities SET revenue = NULL WHERE external_id = 'x:2'")
    assert database.get_stats()["total_revenue"] == 0
    _, html = _page(client)
    lowered = html.lower()
    assert not re.search(r"\b(nan|inf|infinity|none)\b", lowered)
    assert "0.00 CHF" in html
    assert 'value="none"' not in lowered and 'value="inf"' not in lowered
