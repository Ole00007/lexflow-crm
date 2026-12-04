from flask import Flask, jsonify, request
from flask_jwt_extended import jwt_required, get_jwt_identity
from pathlib import Path
import os
from .config import Config
from .extensions import db, migrate, jwt, cors, limiter


def _seed_password(email, env_key):
    """Read a seed password from environment. Never hardcode credentials.

    Returns the password string, or None if the env var is unset.
    """
    return os.environ.get(f'SEED_{env_key}_PASSWORD')


def public_site_url(slug):
    """Workspace slug -> its public website URL ("#" when unknown).

    Single source of truth for the server-rendered "main site" / "return to
    website" links (template context processor + the public /login route).
    Mirrors the client-side maps in templates/base.html and kanban.html, which
    exist because the JWT lives in localStorage and the server cannot know the
    visitor on those pages.
    """
    site_map = {
        # LexFlow marketing site (Cloudflare Pages). NOTE: the site root "/" 404s;
        # its homepage is the clean URL /lexflow-index (Pages 308s the .html form),
        # and "#hero" is the stable anchor on that page.
        "lexflow": os.environ.get("LEXFLOW_SITE_URL", "https://lexflow-site.pages.dev/lexflow-index#hero"),
        "pagliano": os.environ.get("PAGLIANO_SITE_URL", "https://verdant-crumble-021449.netlify.app"),
        "romanelli-studio": os.environ.get("ROMANELLI_SITE_URL", "https://romanelli-studio.olesya00007.workers.dev"),
        "romanelli-audit": os.environ.get("ROMANELLI_AUDIT_SITE_URL", "https://romanelli-studio.olesya00007.workers.dev"),
        "tommasoferro": os.environ.get("FERRO_SITE_URL", "#"),
        "avibeagency": os.environ.get("AVIBE_SITE_URL", "#"),
    }
    url = site_map.get(slug or "", "#")
    # Client sub-workspaces under a firm fall back to the FIRM site
    if url == "#" and slug and slug.startswith("romanelli-cl"):
        url = os.environ.get(
            "ROMANELLI_SITE_URL", "https://romanelli-studio.olesya00007.workers.dev"
        )
    return url


def _seed_default_users():
    """Seed admin user and workspace for fresh DB (idempotent)."""
    from .models.workspace import Workspace
    from .models.user import User
    # If user exists but workspace FK is stale, update it
    user = User.query.filter_by(email="olesya00007@yahoo.com").first()
    if user:
        # Check if their workspace exists
        ws = Workspace.query.get(user.workspace_id)
        if not ws:
            # Workspace was deleted — create a new one and reassign
            ws = Workspace(slug="lexflow", name="LexFlow Default", description="Default workspace", is_active=True)
            db.session.add(ws)
            db.session.flush()
            user.workspace_id = ws.id
            db.session.commit()
        return
    # Reuse existing workspace (migration may have seeded slug 'lexflow' already)
    ws = Workspace.query.filter_by(slug="lexflow").first()
    if not ws:
        ws = Workspace(slug="lexflow", name="LexFlow Default", description="Default workspace", is_active=True)
        db.session.add(ws)
        db.session.flush()
    user = User(email="olesya00007@yahoo.com", role="superadmin", workspace_id=ws.id)
    pw = _seed_password("olesya00007@yahoo.com", "OLEYA00007YAHOO")
    if pw:
        user.set_password(pw)
    db.session.add(user)
    db.session.commit()


def _ensure_test_users():
    """Idempotently ensure multi-tenant test users exist (runs on every boot)."""
    from .models.workspace import Workspace
    from .models.user import User
    ws = Workspace.query.filter_by(slug="lexflow").first()
    if not ws:
        ws = Workspace.query.first()
    # Gmail test user (Ole's multi-tenant test login)
    gmail_user = User.query.filter_by(email="olesya00007@gmail.com").first()
    if not gmail_user:
        gmail_user = User(email="olesya00007@gmail.com", role="superadmin", workspace_id=ws.id if ws else None)
        pw = _seed_password("olesya00007@gmail.com", "OLEYA00007GMAIL")
        if pw:
            gmail_user.set_password(pw)
        db.session.add(gmail_user)
    db.session.commit()


def _ensure_workspace_users():
    """Idempotently create/update the full workspace account roster.

    Runs on every boot. Creates missing users; updates a user's password ONLY
    when it still matches a known default (i.e. the customer hasn't changed it
    yet via the change-credentials feature). Never touches a password that the
    user already changed.
    """
    from .models.workspace import Workspace
    from .models.user import User

    # (email, env_key, role, workspace_slug, old_default_env_key)
    # Passwords come from env vars: SEED_<ENV_KEY>_PASSWORD
    roster = [
        ("superadmin@lexflow.it", "SUPERADMINLEXFLOW", "superadmin", "lexflow", "OLEYA00007YAHOO"),
        ("olesya00007@yahoo.com", "OLEYA00007YAHOO", "superadmin", "lexflow", "OLEYA00007YAHOO"),
        ("alegra_007@proton.me", "ALEGRA007PROTON", "admin", "avibeagency", None),
        ("ms.okuneva@internet.ru", "MSOKUNEVAINTERNET", "admin", "pagliano", None),
        ("olesya00007@google.com", "OLEYA00007GOOGLE", "admin", "romanelli-studio", None),
        ("preview@romanelli.test", "PREVIEWROMANELLI", "admin", "romanelli-studio", None),
        ("ferro@lexflow.it", "FERROLEXFLOW", "admin", "tommasoferro", None),
    ]

    for email, env_key, role, slug, old_default_key in roster:
        ws = Workspace.query.filter_by(slug=slug).first()
        if not ws:
            ws = Workspace.query.first()
        user = User.query.filter_by(email=email).first()
        if user:
            # Only reset password if it still matches the old default (not yet changed)
            if old_default_key:
                old_pw = _seed_password(email, old_default_key)
                if old_pw and user.check_password(old_pw):
                    new_pw = _seed_password(email, env_key)
                    if new_pw:
                        user.set_password(new_pw)
                    user.role = role
                    if ws:
                        user.workspace_id = ws.id
        else:
            pw = _seed_password(email, env_key)
            if not pw:
                continue
            user = User(email=email, role=role, workspace_id=ws.id if ws else None)
            user.set_password(pw)
            db.session.add(user)
    db.session.commit()

    # Romanelli sub-workspaces (2 for test; 3rd later) — children of romanelli-studio
    parent_ws = Workspace.query.filter_by(slug="romanelli-studio").first()
    if parent_ws:
        subs = [
            ("romanelli-cl1", "Romanelli Client 1", "cl1@romanelli.test", "CL1ROMANELLI"),
            ("romanelli-cl2", "Romanelli Client 2", "cl2@romanelli.test", "CL2ROMANELLI"),
        ]
        for slug, name, email, env_key in subs:
            sub = Workspace.query.filter_by(slug=slug).first()
            if not sub:
                sub = Workspace(parent_workspace_id=parent_ws.id, slug=slug, name=name,
                                description=f"Sub-workspace under {parent_ws.name}", is_active=True)
                db.session.add(sub)
                db.session.flush()
            sub_user = User.query.filter_by(email=email).first()
            if not sub_user:
                pw = _seed_password(email, env_key)
                if not pw:
                    continue
                sub_user = User(email=email, role="admin", workspace_id=sub.id)
                sub_user.set_password(pw)
                db.session.add(sub_user)
    db.session.commit()


def _seed_code_prefixes():
    """Idempotently set each workspace's per-tenant case-ID prefix (R, P, A, F, L…).
    Only fills workspaces that don't have a code_prefix yet — never overwrites."""
    from .models.workspace import Workspace
    default_prefixes = {
        "lexflow": "L", "avibeagency": "A", "pagliano": "P",
        "romanelli-studio": "R", "romanelli-audit": "RA", "romanelli-cl1": "R1",
        "romanelli-cl2": "R2", "tommasoferro": "F",
    }
    changed = False
    for ws in Workspace.query.filter_by(is_active=True).all():
        if not ws.code_prefix and ws.slug in default_prefixes:
            ws.code_prefix = default_prefixes[ws.slug]
            changed = True
    if changed:
        db.session.commit()


def _next_case_no(workspace_id, code_prefix=None):
    """Compute the next per-workspace case display number, e.g. R-01, R-02…
    New cases only. Returns e.g. 'R-07'. Falls back to the legacy #id scheme
    if no prefix is set (frontend shows display_id)."""
    from .models.case import Case
    from .models.workspace import Workspace
    if not code_prefix:
        ws = Workspace.query.get(workspace_id)
        code_prefix = ws.code_prefix if ws else None
    if not code_prefix:
        return None
    # count existing numbered cases in this workspace to compute the next seq
    count = Case.query.filter(
        Case.workspace_id == workspace_id,
        Case.is_deleted == False,
        Case.case_no.isnot(None),
    ).count()
    return f"{code_prefix}-{count + 1:02d}"


def create_app():
    app = Flask(__name__,
                template_folder=str(Path(__file__).resolve().parent.parent / "templates"),
                static_folder=str(Path(__file__).resolve().parent.parent / "static"))
    app.config.from_object(Config)

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    cors.init_app(app, resources={r"/api/*": {"origins": app.config.get("CORS_ORIGINS", ["*"])}})
    limiter.init_app(app)

    # Inject current user (and their workspace) into every template
    @app.context_processor
    def inject_current_user():
        from .models.user import User
        user = None
        try:
            uid = get_jwt_identity()
            if uid:
                user = User.query.filter_by(id=int(uid), is_deleted=False).first()
        except Exception:
            user = None

        # Per-workspace public site (the client's own website / landing page)
        # -> see public_site_url() (module-level single source of truth)
        # Per-workspace favicon (matches each tenant's landing-page favicon)
        favicon_map = {
            "romanelli-studio": "/static/favicons/romanelli.svg",
            "romanelli-audit": "/static/favicons/romanelli.svg",
        }
        # Per-tenant 'Secure Workspace' heading label (what the user sees on top)
        secure_label_map = {
            "lexflow": "LexFlow Secure Workspace",
            "avibeagency": "Avibe Agency Secure Workspace",
            "pagliano": "Avv.Pagl Secure Workspace",
            "romanelli-studio": "Romanelli-Studio Secure Workspace",
            "romanelli-audit": "Romanelli Audit Secure Workspace",
            "romanelli-cl1": "Romanelli Client 1 Secure Workspace",
            "romanelli-cl2": "Romanelli Client 2 Secure Workspace",
            "tommasoferro": "Ferro-Studio Secure Workspace",
        }
        main_site_url = "#"
        favicon_url = None
        secure_label = None
        if user and user.workspace:
            main_site_url = public_site_url(user.workspace.slug)
            favicon_url = favicon_map.get(user.workspace.slug)
            secure_label = secure_label_map.get(
                user.workspace.slug,
                f"{user.workspace.name} Secure Workspace",
            )

        _on = ('1', 'true', 'yes', 'on')
        return {
            "graph_enabled": os.environ.get('GRAPH_VIEW_ENABLED', 'false').strip().lower() in _on,
            "gantt_enabled": os.environ.get('GANTT_VIEW_ENABLED', 'false').strip().lower() in _on,
            "agent_enabled": os.environ.get('AGENT_ENABLED', 'false').strip().lower() in _on,
            "notify_enabled": os.environ.get('NOTIFY_BUTTONS_ENABLED', 'false').strip().lower() in _on,
            "roi_calculator_enabled": os.environ.get('ROI_CALCULATOR_ENABLED', 'false').strip().lower() in _on,
            "insights_enabled": os.environ.get('INSIGHTS_ENABLED', 'false').strip().lower() in _on,
            "roi_tracker_enabled": os.environ.get('ROI_TRACKER_ENABLED', 'false').strip().lower() in _on,
            "app_version": __import__('crm.version', fromlist=['get_version']).get_version(),
            "repo_url": os.environ.get('LEXFLOW_REPO_URL', 'https://github.com/Ole00007/lexflow-crm').rstrip('/'),
            "current_user": user,
            "main_site_url": main_site_url,
            "favicon_url": favicon_url,
            "secure_label": secure_label,
            "is_superadmin": bool(user and user.role == "superadmin"),
        }

    app.url_map.strict_slashes = False

    # API Blueprints
    from .routes.health import health_bp
    from .routes.contacts import contacts_bp
    from .routes.cases import cases_bp
    from .routes.auth import auth_bp
    from .routes.tasks import tasks_bp
    from .routes.deadlines import deadlines_bp
    from .routes.admin import admin_bp
    from .routes.webhooks import webhooks_bp
    from .routes.notes import notes_bp
    from .routes.activity import activity_bp
    from .routes.calendar import calendar_bp
    from .routes.notifications import notifications_bp
    from .routes.saved_views import saved_views_bp
    from .routes.attachments import attachments_bp
    from .routes.firm_team import firm_team_bp
    from .routes.roadmap import roadmap_bp
    from .routes.gantt import gantt_bp
    from .routes.context_notes import context_notes_bp
    from .routes.task_team import task_team_bp
    from .routes.notify import notify_bp
    from .routes.agent import agent_bp
    from .routes.context_memory import context_memory_bp
    from .routes.agent_drafts import agent_drafts_bp
    from .routes.roi import roi_bp
    from .routes.insights import insights_bp
    from .routes.checklist import checklist_bp

    app.register_blueprint(health_bp)
    app.register_blueprint(contacts_bp)
    app.register_blueprint(cases_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(tasks_bp)
    app.register_blueprint(deadlines_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(webhooks_bp)
    app.register_blueprint(notes_bp)
    app.register_blueprint(activity_bp)
    app.register_blueprint(calendar_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(saved_views_bp)
    app.register_blueprint(attachments_bp)
    app.register_blueprint(firm_team_bp)
    app.register_blueprint(roadmap_bp)
    app.register_blueprint(gantt_bp)
    app.register_blueprint(context_notes_bp)
    app.register_blueprint(task_team_bp)
    app.register_blueprint(notify_bp)
    app.register_blueprint(agent_bp)
    app.register_blueprint(context_memory_bp)
    app.register_blueprint(agent_drafts_bp)
    app.register_blueprint(roi_bp)
    app.register_blueprint(insights_bp)    # self-gated by INSIGHTS_ENABLED (404 when off)
    app.register_blueprint(checklist_bp)   # self-gated by MATTER_CHECKLIST_ENABLED

    # Google Calendar OAuth
    from .routes.google_oauth_routes import google_oauth_bp
    app.register_blueprint(google_oauth_bp)

    # Public SEO routes (/robots.txt, /sitemap.xml)
    from .routes.seo import seo_bp
    app.register_blueprint(seo_bp)

    # View Blueprint
    from .routes.views import views_bp
    app.register_blueprint(views_bp)

    # Security headers middleware
    BASE_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self' https:")

    @app.after_request
    def inject_version_badge(response):
        """Review/demo hosts only (SHOW_VERSION_BADGE=1, default off): a small fixed
        badge with version, branch and commit on every HTML page, so nobody has to guess
        which build a port serves. Production is unchanged (flag off)."""
        if os.environ.get('SHOW_VERSION_BADGE', 'false').strip().lower() not in ('1', 'true', 'yes', 'on'):
            return response
        try:
            if response.status_code != 200 or not (response.mimetype or '').startswith('text/html') \
                    or response.direct_passthrough:
                return response
            from html import escape
            from .version import get_version
            v = get_version()
            label = os.environ.get('LEXFLOW_BUILD_LABEL', '')
            text = escape(f"{label + ' | ' if label else ''}{v['version']} | {v['branch']} @ {v['commit']} | port {request.host.rsplit(':', 1)[-1]}")
            badge = ('<div id="lf-build-badge" style="position:fixed;left:8px;bottom:8px;z-index:2147483647;'
                     'background:#111;color:#9fe;font:11px/1.3 ui-monospace,Menlo,monospace;padding:3px 8px;'
                     'border-radius:4px;opacity:.85;pointer-events:none">' + text + '</div>')
            body = response.get_data(as_text=True)
            if '</body>' in body and 'lf-build-badge' not in body:
                response.set_data(body.replace('</body>', badge + '</body>', 1))
        except Exception:
            pass
        return response

    @app.after_request
    def add_security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-XSS-Protection'] = '1; mode=block'
        response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'

        # Default: the whole app refuses to be framed (stable baseline).
        response.headers['X-Frame-Options'] = 'DENY'

        # PART C — embed:m only the /roi-calculator page may be framed, and ONLY
        # by the LexFlow marketing-site origins listed in ROI_EMBED_ORIGINS, and
        # ONLY when the caller passed ?embed=1 while the calculator flag is on.
        # We express the allowlist with CSP `frame-ancestors` (the modern way)
        # and REMOVE X-Frame-Options for this one response so it cannot conflict.
        # The rest of the app keeps its DENY protection (set above). The body-of-
        # page CSP is preserved and frame-ancestors merely appended as a directive.
        roi_flag_on = request.args.get('embed') == '1' and (
            os.environ.get('ROI_CALCULATOR_ENABLED', 'false').strip().lower()
            in ('1', 'true', 'yes', 'on')
        )
        if roi_flag_on and request.path in ('/roi-calculator', '/roi-calculator/'):
            origins = [
                o.strip()
                for o in os.environ.get(
                    'ROI_EMBED_ORIGINS', 'https://lexflow-site.pages.dev'
                ).split(',')
                if o.strip()
            ]
            if origins:
                frame = "frame-ancestors " + " ".join(origins)
                existing = response.headers.get('Content-Security-Policy') or BASE_CSP
                response.headers['Content-Security-Policy'] = (
                    existing.rstrip(';') + '; ' + frame
                )
                response.headers.pop('X-Frame-Options', None)

        response.headers.setdefault('Content-Security-Policy', BASE_CSP)
        return response

    @app.errorhandler(400)
    def bad_request(error):
        return jsonify({"error": "Bad request"}), 400

    @app.errorhandler(404)
    def not_found(error):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(409)
    def conflict(error):
        return jsonify({"error": "Conflict"}), 409

    @app.errorhandler(500)
    def server_error(error):
        return jsonify({"error": "Internal server error"}), 500

    # Schema refresh on first request (detects old Railway DB schema)
    @app.before_request
    def _ensure_schema():
        """Ensure DB schema matches models. Runs once per worker."""
        if not getattr(app, '_schema_checked', False):
            from sqlalchemy import inspect, text
            from .models.user import User
            import logging
            log = logging.getLogger(__name__)
            inspector = inspect(db.engine)
            tables = inspector.get_table_names()
            db.create_all()
            if tables:
                cols = [c['name'] for c in inspector.get_columns('cases')]
                if 'workspace_id' not in cols:
                    log.info("Old schema — recreating tables with CASCADE...")
                    with db.engine.connect() as conn:
                        conn.execute(text("DROP SCHEMA public CASCADE"))
                        conn.execute(text("CREATE SCHEMA public"))
                        conn.commit()
                    db.create_all()
                    log.info("✓ Tables recreated")
            # Ensure the new contacts.lifecycle_stage, tags, updated_at columns exist
            try:
                c_cols = [c['name'] for c in inspector.get_columns('contacts')]
                if 'lifecycle_stage' not in c_cols:
                    with db.engine.connect() as conn:
                        conn.execute(text("ALTER TABLE contacts ADD COLUMN lifecycle_stage VARCHAR(20) DEFAULT 'lead'"))
                        conn.execute(text("ALTER TABLE contacts ADD COLUMN tags TEXT"))
                        conn.execute(text("ALTER TABLE contacts ADD COLUMN updated_at TIMESTAMP"))
                        conn.commit()
                    log.info("✓ Added contacts lifecycle_stage/tags/updated_at")
            except Exception as e:
                log.warning(f"ensure contacts fields skipped: {e}")

            # Ensure agent_pending_actions.payload_hash / expires_at exist (additive, nullable).
            try:
                pa_cols = [c['name'] for c in inspector.get_columns('agent_pending_actions')]
                with db.engine.connect() as conn:
                    if 'payload_hash' not in pa_cols:
                        conn.execute(text("ALTER TABLE agent_pending_actions ADD COLUMN payload_hash VARCHAR(64)"))
                    if 'expires_at' not in pa_cols:
                        conn.execute(text("ALTER TABLE agent_pending_actions ADD COLUMN expires_at TIMESTAMP"))
                    conn.commit()
            except Exception as e:
                log.warning(f"ensure agent_pending_actions fields skipped: {e}")

            # Ensure the new workspaces.parent_workspace_id column exists
            # (prod DBs predate this column; db.create_all() only creates missing
            # tables, not columns — so we add it explicitly if missing).
            try:
                ws_cols = [c['name'] for c in inspector.get_columns('workspaces')]
                if 'parent_workspace_id' not in ws_cols:
                    with db.engine.connect() as conn:
                        conn.execute(text("ALTER TABLE workspaces ADD COLUMN parent_workspace_id INTEGER"))
                        conn.commit()
                    log.info("✓ Added workspaces.parent_workspace_id")
            except Exception as e:
                log.warning(f"ensure parent_workspace_id skipped: {e}")

            # Ensure the new cases.case_no and workspaces.code_prefix columns exist
            # (additive — same pattern as parent_workspace_id above).
            try:
                case_cols = [c['name'] for c in inspector.get_columns('cases')]
                if 'case_no' not in case_cols:
                    with db.engine.connect() as conn:
                        conn.execute(text("ALTER TABLE cases ADD COLUMN case_no VARCHAR(20)"))
                        conn.commit()
                    log.info("✓ Added cases.case_no")
            except Exception as e:
                log.warning(f"ensure case_no skipped: {e}")
            try:
                ws_cols2 = [c['name'] for c in inspector.get_columns('workspaces')]
                if 'code_prefix' not in ws_cols2:
                    with db.engine.connect() as conn:
                        conn.execute(text("ALTER TABLE workspaces ADD COLUMN code_prefix VARCHAR(5)"))
                        conn.commit()
                    log.info("✓ Added workspaces.code_prefix")
            except Exception as e:
                log.warning(f"ensure code_prefix skipped: {e}")

            # Ensure tasks.startdate exists (added by M2 migration)
            try:
                task_cols = [c['name'] for c in inspector.get_columns('tasks')]
                if 'startdate' not in task_cols:
                    with db.engine.connect() as conn:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN startdate DATE NULL"))
                        conn.commit()
                    log.info("✓ Added tasks.startdate")
            except Exception as e:
                log.warning(f"ensure tasks.startdate skipped: {e}")

            # Ensure tasks.depends_on exists (Gantt dependency arrows; additive, nullable)
            try:
                task_cols2 = [c['name'] for c in inspector.get_columns('tasks')]
                if 'depends_on' not in task_cols2:
                    with db.engine.connect() as conn:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN depends_on VARCHAR(255) NULL"))
                        conn.commit()
                    log.info("✓ Added tasks.depends_on")
            except Exception as e:
                log.warning(f"ensure tasks.depends_on skipped: {e}")

            # Ensure tasks.vault_ref exists (documents folder per task; additive, nullable)
            try:
                task_cols3 = [c['name'] for c in inspector.get_columns('tasks')]
                if 'vault_ref' not in task_cols3:
                    with db.engine.connect() as conn:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN vault_ref VARCHAR(255) NULL"))
                        conn.commit()
                    log.info("✓ Added tasks.vault_ref")
            except Exception as e:
                log.warning(f"ensure tasks.vault_ref skipped: {e}")

            # Ensure notes.source / notes.source_ref exist (provenance for the
            # Mindmap: human vs promoted-agent note). Additive, nullable/defaulted.
            try:
                note_cols = [c['name'] for c in inspector.get_columns('notes')]
                with db.engine.connect() as conn:
                    if 'source' not in note_cols:
                        conn.execute(text("ALTER TABLE notes ADD COLUMN source VARCHAR(16) NOT NULL DEFAULT 'human'"))
                    if 'source_ref' not in note_cols:
                        conn.execute(text("ALTER TABLE notes ADD COLUMN source_ref VARCHAR(64) NULL"))
                    conn.commit()
                log.info("✓ Ensured notes.source/source_ref")
            except Exception as e:
                log.warning(f"ensure notes provenance fields skipped: {e}")

            # Seed per-tenant code_prefix for case IDs (additive; only fills blank)
            _seed_code_prefixes()

            # Always ensure at least one user exists
            if not User.query.first():
                _seed_default_users()
                logging.getLogger(__name__).info("✓ Default user seeded")

            # Ensure test/multi-tenant users exist on every boot (idempotent)
            _ensure_workspace_users()
            # Create any missing tables (e.g. new models added after prod was first
            # deployed). db.create_all() is checkfirst+additive — it only creates
            # tables that don't exist and never alters/drops existing data.
            db.create_all()

            # Heal out-of-range task dates (e.g. a task whose duedate has year
            # 92026). These crash GET /api/tasks with "year XXXX is out of range"
            # during result conversion. Reset the bad date to NULL so the list
            # renders. Runs on boot, idempotent, additive.
            #
            # Portable predicate: EXTRACT() is Postgres-only and raised
            # "near FROM: syntax error" on SQLite, so the heal silently never ran
            # on the local/demo DB. Bound date literals compare correctly on both
            # engines (SQLite stores DATE as ISO text; Postgres casts the literal).
            try:
                from sqlalchemy import text as _text
                with db.engine.connect() as conn:
                    conn.execute(_text(
                        "UPDATE tasks SET duedate = NULL "
                        "WHERE duedate IS NOT NULL "
                        "AND (duedate < :lo OR duedate > :hi)"
                    ), {"lo": "1900-01-01", "hi": "2100-12-31"})
                    conn.commit()
            except Exception as e:
                logging.getLogger(__name__).warning(f"heal task dates skipped: {e}")

            app._schema_checked = True

    return app