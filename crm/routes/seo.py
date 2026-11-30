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
    slugs = [w.slug for w in Workspace.query.filter_by(is_active=True)
             .order_by(Workspace.slug).all()]
    urls += [f"{origin}/login?ws={slug}" for slug in slugs]
    body = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    body += [f"  <url><loc>{escape(u)}</loc></url>" for u in urls]
    body.append("</urlset>")
    return Response("\n".join(body) + "\n", mimetype="application/xml")
