"""SEO routes: /robots.txt and /sitemap.xml are public, typed, and leak no app paths."""
import xml.etree.ElementTree as ET

from crm.extensions import db
from crm.models.workspace import Workspace

NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
AUTH_PATHS = ("/kanban", "/tasks", "/contacts", "/calendar", "/agent", "/api/")


def test_robots_txt(client, monkeypatch):
    monkeypatch.setenv("LEXFLOW_ORIGIN", "https://example.test/")
    r = client.get("/robots.txt")
    assert r.status_code == 200
    assert r.content_type.startswith("text/plain")
    body = r.get_data(as_text=True)
    assert "Allow: /" in body
    for p in AUTH_PATHS:
        assert f"Disallow: {p}" in body
    assert "Sitemap: https://example.test/sitemap.xml" in body


def test_sitemap_xml(client, app, monkeypatch):
    monkeypatch.setenv("LEXFLOW_ORIGIN", "https://example.test")
    with app.app_context():
        if not Workspace.query.filter_by(slug="seo-active").first():
            db.session.add(Workspace(slug="seo-active", name="Seo Active", is_active=True))
        if not Workspace.query.filter_by(slug="seo-inactive").first():
            db.session.add(Workspace(slug="seo-inactive", name="Seo Off", is_active=False))
        db.session.commit()
    r = client.get("/sitemap.xml")
    assert r.status_code == 200
    assert r.content_type.startswith("application/xml")
    root = ET.fromstring(r.data)  # well-formed
    locs = [e.text for e in root.findall("s:url/s:loc", NS)]
    assert "https://example.test/" in locs
    assert "https://example.test/login?ws=seo-active" in locs
    assert not any("seo-inactive" in l for l in locs)
    for l in locs:
        path = l.replace("https://example.test", "")
        assert not path.startswith(AUTH_PATHS)
