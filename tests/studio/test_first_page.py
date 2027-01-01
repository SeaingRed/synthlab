"""What the first page of a studio just started does not do again
(studio docs/render-and-caches.md, "The first page")."""

from __future__ import annotations

import sys

from synthlab.studio import app
from synthlab.studio.agent.client import sdk_available


def test_the_agents_sdk_is_looked_for_and_not_imported(monkeypatch):
    for name in [n for n in sys.modules if n.startswith("google.genai")]:
        monkeypatch.delitem(sys.modules, name)
    sdk_available()
    assert "google.genai" not in sys.modules


def test_compiled_templates_are_kept_and_follow_their_source_and_the_code(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(app, "user_dir", lambda: tmp_path)
    name = "fragments/project_bar.html"

    def compiled() -> int:
        env = app.make_templates().env
        ran, real = [], env.compile
        monkeypatch.setattr(
            env, "compile", lambda *a, **k: ran.append(a) or real(*a, **k)
        )
        env.get_template(name)
        return len(ran)

    assert compiled() == 1
    assert compiled() == 0  # read back
    monkeypatch.setattr(app, "engine", lambda: "other code")
    assert compiled() == 1  # a filter may have changed
    assert compiled() == 0


def test_a_folder_that_cannot_be_made_is_only_slower(tmp_path, monkeypatch):
    (tmp_path / "templates").write_text("a file in its place")
    monkeypatch.setattr(app, "user_dir", lambda: tmp_path)
    assert app.template_cache() is None
    assert app.make_templates().env.get_template("base.html")
