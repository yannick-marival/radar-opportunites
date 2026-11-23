"""Identifiants X: numéro /status/ de l'URL, préfixe x:, résultat sans numéro ignoré."""
import config
import scrapers

DDG_RESULTS = [
    {"href": "https://x.com/alice/status/1861234567890123456?s=20", "body": "alternative to Notion?"},
    {"href": "https://x.com/bob", "body": "profil, pas un tweet"},
    {"href": "https://twitter.com/carol/status/1860000000000000001", "body": "best tool for invoices"},
    {"href": "https://x.com/search?q=alternative", "body": "page de recherche"},
    {"href": "https://x.com/dave/status/1861234567890123456/photo/1", "body": "même tweet, autre URL"},
]


class FakeDDGS:
    def __init__(self, results):
        self.results = results

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        return list(self.results)


def test_x_external_id():
    assert scrapers.x_external_id("https://x.com/a/status/123?s=20") == "x:123"
    assert scrapers.x_external_id("https://x.com/a/status/123/photo/1") == "x:123"
    assert scrapers.x_external_id("https://x.com/a") is None
    assert scrapers.x_external_id("") is None


def test_duckduckgo_ids_from_status_and_skip_others(monkeypatch):
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS(DDG_RESULTS))
    posts = scrapers.scrape_x_duckduckgo("alternative to")
    assert [p["id"] for p in posts] == [
        "x:1861234567890123456",
        "x:1860000000000000001",
        "x:1861234567890123456",
    ]
    assert all(p["platform"] == "X" for p in posts)


def test_duckduckgo_ids_stable_across_runs(monkeypatch):
    """Ancien bug: les résultats sans /status/ recevaient ddg_<index>, donc deux
    posts différents de deux passages partageaient le même identifiant."""
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS([{"href": "https://x.com/u1", "body": "a"}]))
    first = scrapers.scrape_x_duckduckgo("q")
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS([{"href": "https://x.com/u2", "body": "b"}]))
    second = scrapers.scrape_x_duckduckgo("q")
    assert first == [] and second == []


def test_apify_ids_from_status_url(monkeypatch):
    items = [
        {"id": "999", "url": "https://x.com/a/status/111", "text": "t1"},
        {"id": "998", "url": "", "text": "sans url"},
    ]

    class FakeClient:
        def __init__(self, token):
            pass

        def actor(self, name):
            class A:
                def call(self, run_input):
                    return {"defaultDatasetId": "d"}
            return A()

        def dataset(self, _id):
            class D:
                def iterate_items(self):
                    return iter(items)
            return D()

    monkeypatch.setattr(config, "APIFY_TOKEN", "t")
    monkeypatch.setattr(scrapers, "ApifyClient", FakeClient)
    posts = scrapers.scrape_x_apify.__wrapped__("q")
    assert [p["id"] for p in posts] == ["x:111"]
