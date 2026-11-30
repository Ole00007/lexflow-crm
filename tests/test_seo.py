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
    # Only allow-listed tenants may be published (client anonymity).
    monkeypatch.setenv("LEXFLOW_PUBLIC_TENANTS", "seo-active")
    with app.app_context():
        if not Workspace.query.filter_by(slug="seo-active").first():
            db.session.add(Workspace(slug="seo-active", name="Seo Active", is_active=True))
        if not Workspace.query.filter_by(slug="seo-inactive").first():
            db.session.add(Workspace(slug="seo-inactive", name="Seo Off", is_active=False))
        if not Workspace.query.filter_by(slug="seo-private").first():
            db.session.add(Workspace(slug="seo-private", name="Seo Private", is_active=True))
        db.session.commit()
    r = client.get("/sitemap.xml")
    assert r.status_code == 200
    assert r.content_type.startswith("application/xml")
    root = ET.fromstring(r.data)  # well-formed
    locs = [e.text for e in root.findall("s:url/s:loc", NS)]
    assert "https://example.test/" in locs
    assert "https://example.test/login?ws=seo-active" in locs
    assert not any("seo-inactive" in l for l in locs)
    # An ACTIVE but not allow-listed tenant must never appear: a sitemap is a
    # public document and must not enumerate the client roster.
    assert not any("seo-private" in l for l in locs)
    for l in locs:
        path = l.replace("https://example.test", "")
        assert not path.startswith(AUTH_PATHS)


def test_sitemap_default_publishes_platform_tenant_only(client, app, monkeypatch):
    """With no override, only the platform tenant's login is published — never a client's."""
    monkeypatch.delenv("LEXFLOW_PUBLIC_TENANTS", raising=False)
    r = client.get("/sitemap.xml")
    assert r.status_code == 200
    locs = [e.text or "" for e in ET.fromstring(r.data).findall("s:url/s:loc", NS)]
    logins = [l for l in locs if "/login?ws=" in l]
    assert all("/login?ws=lexflow" in l for l in logins), logins
    # No client workspace login may leak into the public document (e.g. /login?ws=pagliano).
    assert not any("/login?ws=pagliano" in l or "/login?ws=romanelli" in l for l in locs), locs
