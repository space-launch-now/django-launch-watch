"""The module never writes a NET and never creates a launch (plan section 4)."""

import ast
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from django.apps import apps
from django.db import connection, models
from django.db.models import ForeignKey, ManyToManyField, OneToOneField
from django.test.utils import CaptureQueriesContext

import launch_watch
from launch_watch import FakeSource, RecordedReader
from launch_watch.services import (
    collect,
    plan_fetches,
    read_hits,
    send_due_cards,
    settle,
)
from tests.factories import dt, hit, launch, reading

SRC = Path(launch_watch.__file__).parent
NOW = dt(2027, 2, 10, 12)
ALLOWED_TOP = set(sys.stdlib_module_names) | {"django", "requests", "launch_watch", "anthropic"}
LAUNCH_FIELDS = {"net", "net_precision", "status", "window_start", "window_end"}


def test_static_scan_no_host_import_and_no_launch_write():
    files = sorted(SRC.rglob("*.py"))
    assert len(files) > 20
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                tops = {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                tops = {(node.module or "").split(".")[0]}
            else:
                tops = set()
            assert tops <= ALLOWED_TOP, f"{path.name} imports {tops - ALLOWED_TOP}"
            targets = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            for target in targets:
                own = (
                    isinstance(target, ast.Attribute) and getattr(target.value, "id", "") == "self"
                )
                if isinstance(target, ast.Attribute) and not own:  # self.x is the class's own
                    assert target.attr not in LAUNCH_FIELDS, f"{path.name} assigns .{target.attr}"
    source = "\n".join(p.read_text(encoding="utf-8") for p in files)
    assert "Launch.objects" not in source and "Launch(" not in source.replace("KnownLaunch(", "")


def test_models_have_no_relation_to_a_model_outside_launch_watch():
    own = apps.get_app_config("launch_watch").get_models()
    names = [m.__name__ for m in own]
    assert {"WatchFinding", "SourceScore", "WatchSpend", "WatchSwitch", "WatchRun"} <= set(names)
    for model in own:
        for field in model._meta.get_fields():
            assert not isinstance(field, (ForeignKey, OneToOneField, ManyToManyField)), (
                f"{model.__name__}.{field.name} is a relation"
            )
            assert not field.is_relation


def test_public_api_imports():
    from launch_watch import services

    for name in (
        "plan_fetches", "collect", "read_hits", "compare", "settle", "send_due_cards",
        "retry_card", "mark", "export_findings", "disable", "enable", "charge", "remaining",
    ):  # fmt: skip
        assert callable(getattr(services, name))
    for name in ("Hit", "Reading", "KnownLaunch", "XSource", "AnthropicReader", "FakeSource"):
        assert hasattr(launch_watch, name)


@pytest.mark.django_db(transaction=True)
def test_a_full_fake_pipeline_leaves_host_tables_untouched(settings):
    settings.LAUNCH_WATCH = {"ENABLED": True}

    class HostLaunch(models.Model):  # stands in for the host's launch table
        net = models.DateTimeField()

        class Meta:
            app_label = "host_sentinel"

        def __str__(self):
            return str(self.net)

    saves: list[object] = []
    real_save = models.Model.save

    def watch_save(self, *args, **kwargs):
        if self._meta.app_label != "launch_watch":
            saves.append(self)
        return real_save(self, *args, **kwargs)

    models.Model.save = watch_save
    try:
        with connection.schema_editor() as editor:
            editor.create_model(HostLaunch)
        HostLaunch.objects.create(net=dt(2027, 3, 3))
        launches = [launch(net=NOW + timedelta(days=3))]
        text = "Zephyr 7 now targets March 5."
        h = hit(text=text, published_at=NOW - timedelta(hours=2))
        source = FakeSource([h], kind="snapi")
        reader = RecordedReader({h.url: reading(quote="now targets March 5")})
        sent = []
        saves.clear()
        with CaptureQueriesContext(connection) as queries:
            plans = plan_fetches(launches, NOW)
            collected = collect([source], plans, NOW, launches)
            result = read_hits(collected.hits, launches, reader, NOW, **collected.read_kwargs())
            settle(launches, NOW + timedelta(hours=1))
            send_due_cards(sent.append, NOW + timedelta(hours=1))
        assert len(result.findings) == 1 and len(sent) == 1  # the pipeline really ran
        assert saves == []  # no host model saved
        sql = [q["sql"] for q in queries.captured_queries]
        assert not any("host_sentinel" in s for s in sql)  # the sentinel table was not queried
        writes = [s for s in sql if s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))]
        assert writes, "the pipeline wrote nothing at all"
        for statement in writes:
            assert '"launch_watch_' in statement, statement
        assert HostLaunch.objects.get().net == dt(2027, 3, 3)
    finally:
        models.Model.save = real_save
        with connection.schema_editor() as editor:
            editor.delete_model(HostLaunch)
        apps.all_models["host_sentinel"].pop("hostlaunch", None)
