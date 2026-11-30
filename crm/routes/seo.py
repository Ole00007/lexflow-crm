"""Public SEO routes: /robots.txt and /sitemap.xml.

Public (no auth), read-only (no DB writes). ORIGIN comes from the
LEXFLOW_ORIGIN env var so the domain swap is config, not code.
"""
import os
from xml.sax.saxutils import escape

from flask import Blueprint, Response

from ..models.workspace import Workspace

seo_bp = Blueprint('seo', __name__)

DEFAULT_ORIGIN = "https://web-production-031a6.up.railway.app"

# Authenticated app surfaces — never crawlable.
DISALLOWED = ("/kanban", "/tasks", "/contacts", "/calendar", "/agent", "/api/")
# Public, unauthenticated entry points besides per-workspace login.
PUBLIC_PATHS = ("/", "/intake", "/pagliano")


def _origin():
    return os.getenv("LEXFLOW_ORIGIN", DEFAULT_ORIGIN).rstrip("/")


def _public_tenant_slugs():
    """Slugs allowed in the PUBLIC sitemap.

    A sitemap is published to Google and every AI crawler, so it must never
    enumerate the firm's client roster (client anonymity is a standing rule).
    Only tenants named in LEXFLOW_PUBLIC_TENANTS are listed; the default is the
    platform tenant alone. Add a client slug to that env var to publish it.
    """
    allow = {s.strip().lower() for s in
             os.getenv("LEXFLOW_PUBLIC_TENANTS", "lexflow").split(",") if s.strip()}
    if not allow:
        return []
    rows = (Workspace.query.filter_by(is_active=True)
            .order_by(Workspace.slug).all())
    return [w.slug for w in rows if (w.slug or "").lower() in allow]


@seo_bp.route('/robots.txt', methods=['GET'])
def robots_txt():
    lines = ["User-agent: *", "Allow: /"]
    lines += [f"Disallow: {p}" for p in DISALLOWED]
    lines += ["", f"Sitemap: {_origin()}/sitemap.xml", ""]
    return Response("\n".join(lines), mimetype="text/plain")


@seo_bp.route('/sitemap.xml', methods=['GET'])
def sitemap_xml():
    origin = _origin()
    urls = [origin + p for p in PUBLIC_PATHS]
    urls += [f"{origin}/login?ws={slug}" for slug in _public_tenant_slugs()]
    body = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    body += [f"  <url><loc>{escape(u)}</loc></url>" for u in urls]
    body.append("</urlset>")
    return Response("\n".join(body) + "\n", mimetype="application/xml")
