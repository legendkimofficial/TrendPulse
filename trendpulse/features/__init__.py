"""Feature modules that attach to any TrendPulse Flask app without editing its routes.

One folder per feature:

    core.py      logic only (no Flask), unit-tested on its own
    __init__.py  install(app, ...): a Blueprint with the feature's API + its static files
    static/      the feature's JS (builds its own card) and CSS (uses style.css tokens)

A host app attaches a feature with one call after creating its engine:

    from trendpulse.features import alerts, site_keywords
    alerts.install(app, alerts.TrendEngineSource(engine), lock)
    site_keywords.install(app)

and three lines in its template:

    {{ tp_feature_styles() }}                  in <head>, after style.css
    <div data-tp-feature="alerts"></div>       where the card goes (the card replaces it)
    {{ tp_feature_scripts() }}                 before </body>, after the page's own script

The front-end parts need nothing from the page's JS. If the page defines global
``toast(html, onClick)`` / ``select(keyword)`` (the dashboard's app.js does), alerts use them;
every page also gets a ``tp:alert`` DOM event per new alert.
"""
from __future__ import annotations

import os

from flask import Flask, url_for
from markupsafe import Markup, escape

_KEY = "tp_features"


def add_assets(app: Flask, blueprint: str, static_dir: str, *, css=(), js=(), data=None) -> None:
    """Remember a feature's files so ``tp_feature_styles/scripts()`` can emit their tags.
    ``data`` becomes data-* attributes on the script tags (e.g. the API prefix)."""
    def ver(name: str) -> str:                       # cache-busting by file time
        return str(int(os.path.getmtime(os.path.join(static_dir, name))))

    entry = {"bp": blueprint, "css": [(n, ver(n)) for n in css], "js": [(n, ver(n)) for n in js],
             "data": dict(data or {})}
    reg = app.extensions.setdefault(_KEY, [])
    reg[:] = [e for e in reg if e["bp"] != blueprint] + [entry]
    app.jinja_env.globals.setdefault("tp_feature_styles", lambda: _tags(app, "css"))
    app.jinja_env.globals.setdefault("tp_feature_scripts", lambda: _tags(app, "js"))


def installed(app: Flask) -> list[str]:
    return [e["bp"] for e in app.extensions.get(_KEY, [])]


def _tags(app: Flask, kind: str) -> Markup:
    out = []
    for e in app.extensions.get(_KEY, []):
        for name, v in e[kind]:
            href = escape(f"{url_for(e['bp'] + '.static', filename=name)}?v={v}")
            if kind == "css":
                out.append(f'<link rel="stylesheet" href="{href}">')
            else:
                attrs = "".join(f' data-{escape(k)}="{escape(val)}"' for k, val in e["data"].items())
                out.append(f'<script src="{href}"{attrs}></script>')
    return Markup("\n".join(out))
