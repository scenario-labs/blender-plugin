# SPDX-FileCopyrightText: 2026 Scenario Inc.
# SPDX-License-Identifier: GPL-3.0-or-later
"""Catalog choices and each schema become available before slow warmup completes."""

import logging
import threading
from concurrent.futures import Future
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from scenario.core.api import catalog as catalog_lanes
from scenario.core.api.errors import ModelRetiredError, ScenarioError
from scenario.core.jobs.manager import JobManager
from tests.unit.test_sdk_catalog import catalog


def test_cost_preview_captures_nested_inputs_and_returns_exact_quote_without_legacy_client():
    entered, release = threading.Event(), threading.Event()
    quote = SimpleNamespace(cost=Decimal("1.1234567890123456789"))
    bodies = []

    class Catalog:
        def estimate(self, model_id, body):
            entered.set()
            assert release.wait(5)
            bodies.append((model_id, body))
            return quote

    context = Catalog()
    manager = JobManager(None, None)
    body = {"images": ["asset-original"]}
    manager.preview_cost(context, "quote", "fixture", body)
    try:
        assert entered.wait(5)
        body["images"].append("asset-late")
    finally:
        release.set()
        manager.join(5)
    assert bodies == [("fixture", {"images": ["asset-original"]})]
    [(name, result)] = manager.drain()
    assert name == "estimate"
    assert result.catalog is context and result.quote is quote
    assert result.cu_cost == quote.cost and result.error is None


@pytest.mark.parametrize("privacy", ["public", "private"])
@pytest.mark.parametrize("malformed", [{"capabilities": [17]}, {"tags": 17}])
def test_malformed_shared_refresh_preserves_cache_and_delivers_catalog_failures(
    monkeypatch, privacy, malformed
):
    entered, release, waiting = (threading.Event() for _ in range(3))
    calls = []
    refresh = False

    class ObservedFuture(Future):
        def result(self, timeout=None):
            waiting.set()
            return super().result(timeout)

    monkeypatch.setattr("scenario.core.api.sdk_catalog.Future", ObservedFuture)

    def respond(request):
        calls.append(request)
        if not refresh:
            return httpx.Response(200, json={"models": [{"id": "saved"}]})
        if "paginationToken" not in request.url.params:
            entered.set()
            assert release.wait(5)
            return httpx.Response(
                200, json={"models": [{"id": "partial"}], "nextPaginationToken": "next"}
            )
        return httpx.Response(200, json={"models": [{"id": "invalid", **malformed}]})

    context, _ = catalog(respond)
    manager = JobManager(None, None)
    try:
        context.fetch_list(privacy)
        refresh = True
        manager.fetch_catalog(context, privacy)
        try:
            assert entered.wait(5)
            manager.fetch_catalog(context, privacy)
            assert waiting.wait(5)
        finally:
            release.set()
            manager.join(5)
        assert not manager.has_active()
        assert [record.id for record in context.load_list_cached(privacy)] == ["saved"]
        assert manager.drain() == []
        assert (
            manager.drain_catalog()
            == [
                (
                    "catalog_failed",
                    {"catalog": context, "error": "Scenario returned an invalid model catalog"},
                )
            ]
            * 2
        )
        assert len(calls) == 3
        refresh = False
        manager.fetch_catalog(context, privacy)
        manager.join(5)
        assert not manager.has_active()
        assert [name for name, _ in manager.drain_catalog()] == ["catalog", "catalog"]
        assert len(calls) == 4
    finally:
        release.set()
        manager.join(5)
        context.close()


def test_catalog_and_completed_schema_are_published_before_slow_detail():
    entered, release = threading.Event(), threading.Event()

    class Catalog:
        def fetch_list(self, privacy):
            return ["listed-model"]

        def get(self, model_id, refresh=False):
            if model_id == "slow":
                entered.set()
                assert release.wait(5)
                raise ScenarioError(503, "fixture unavailable")
            return model_id

    context = Catalog()
    manager = JobManager(None, None)
    manager.fetch_catalog(context, model_ids=("first", "slow", "last"))
    try:
        assert entered.wait(5)
        available = manager.drain_catalog()
        assert [name for name, _ in available] == ["catalog", "models"]
        assert available[0][1]["records"] == ["listed-model"]
        assert available[0][1]["warmup"] is True
        assert available[1][1]["detailed"] == ["first"]
        assert available[1][1]["mark_dirty"] is False
        assert all(payload["catalog"] is context for _, payload in available)
        assert manager.has_active()
        manager.fetch_models(context, ["selected"])
        name, selected = manager.catalog_events.get(timeout=5)
        assert name == "models" and selected["detailed"] == ["selected"]
        assert selected["catalog"] is context
        assert selected["mark_dirty"] is True
        assert not release.is_set()
    finally:
        release.set()
        manager.join(5)
    assert not manager.has_active()
    later = manager.drain_catalog()
    assert [name for name, _ in later] == ["models", "catalog"]
    assert later[0][1]["detailed"] == ["last"]
    assert later[1][1]["detailed"] == ["first", "last"]
    assert not later[1][1].get("warmup", False)
    assert all(payload["catalog"] is context for _, payload in later)


def test_shutdown_stops_schema_warmup_after_current_request():
    entered, release = threading.Event(), threading.Event()
    requested = []

    class Catalog:
        def fetch_list(self, privacy):
            return []

        def get(self, model_id):
            requested.append(model_id)
            entered.set()
            assert release.wait(5)
            return model_id

    manager = JobManager(None, None)
    manager.fetch_catalog(Catalog(), model_ids=("first", "must-not-start"))
    try:
        assert entered.wait(5)
        manager.shutdown()
    finally:
        release.set()
        manager.join(5)
    assert requested == ["first"]
    assert not manager.has_active()


def test_background_schema_request_keeps_its_quote_intent():
    class Catalog:
        def get(self, model_id, refresh=False):
            return model_id

    manager = JobManager(None, None)
    manager.fetch_models(Catalog(), ["background"], mark_dirty=False)
    manager.join(5)
    assert not manager.has_active()
    name, payload = manager.catalog_events.get(timeout=5)
    assert name == "models"
    assert payload["detailed"] == ["background"]
    assert payload["mark_dirty"] is False


def test_description_read_returns_a_worker_that_ends_after_its_event_is_queued():
    entered, release = threading.Event(), threading.Event()

    class Catalog:
        def get(self, model_id, refresh=False):
            entered.set()
            assert release.wait(5)
            return model_id

    manager = JobManager(None, None)
    worker = manager.fetch_models(Catalog(), ["selected"])
    try:
        assert entered.wait(5)
        assert worker.is_alive()
        assert manager.drain_catalog() == []
    finally:
        release.set()
    # A caller off the main thread waits for the worker; delivery stays on the main thread.
    worker.join(5)
    assert not worker.is_alive()
    [(name, payload)] = manager.drain_catalog()
    assert name == "models" and payload["detailed"] == ["selected"]


def test_failed_schema_requests_report_sanitized_reasons_without_hiding_neighbors():
    class Catalog:
        def get(self, model_id, refresh=False):
            assert refresh
            if model_id == "unavailable":
                raise ScenarioError(0, "Scenario request failed (HTTP 503)")
            if model_id == "transport":
                raise OSError("private transport details")
            if model_id == "unexpected":
                raise RuntimeError("private parser details")
            return model_id

    context = Catalog()
    manager = JobManager(None, None)
    manager.fetch_models(context, ["unavailable", "neighbor", "transport", "unexpected"])
    manager.join(5)
    assert not manager.has_active()
    [(name, payload)] = manager.drain_catalog()
    assert name == "models" and payload["catalog"] is context
    assert payload["detailed"] == ["neighbor"]
    assert payload["failed"] == {
        "unavailable": "Scenario request failed (HTTP 503)",
        "transport": "Unexpected read failure",
        "unexpected": "Unexpected read failure",
    }
    assert manager.drain() == []


def test_retired_pins_are_skipped_quietly_and_replacements_read_in_place(caplog):
    retired = {"old": "new", "gone": None, "old-pinned-twice": "also-pinned"}
    requested = []

    class Catalog:
        def fetch_list(self, privacy):
            return ["listed-model"]

        def get(self, model_id, refresh=False):
            requested.append(model_id)
            if model_id in retired:
                replacement = retired[model_id]
                raise ModelRetiredError(model_id, replacement, "Scenario retired this model")
            return model_id

    context = Catalog()
    manager = JobManager(None, None)
    caplog.set_level(logging.INFO, logger="scenario.jobs")
    manager.fetch_catalog(
        context, model_ids=("first", "old", "gone", "old-pinned-twice", "also-pinned", "last")
    )
    manager.join(5)
    assert not manager.has_active()
    # Each replacement is read right after the model it replaces, and only once.
    assert requested == [
        "first",
        "old",
        "new",
        "gone",
        "old-pinned-twice",
        "also-pinned",
        "last",
    ]
    events = manager.drain_catalog()
    assert events[-1][0] == "catalog"
    assert events[-1][1]["detailed"] == ["first", "new", "also-pinned", "last"]
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]
    lines = [record.getMessage() for record in caplog.records]
    assert lines == [
        "model old was retired; replacement: new",
        "model gone was retired; replacement: None",
        "model old-pinned-twice was retired; replacement: also-pinned",
    ]


def edit_model(model_id, name):
    return {"id": model_id, "name": name, "type": "custom", "capabilities": ["video2video"]}


LISTED = [
    edit_model("video-a", "Alpha"),
    edit_model("video-b", "Bravo"),
    edit_model("video-c", "Charlie"),
    edit_model("video-d", "Delta"),
]


def recommendation_service(calls, ranked):
    def respond(request):
        path = request.url.path.removeprefix("/v1")
        calls.append(path)
        if path == "/models":
            return httpx.Response(200, json={"models": LISTED})
        if path == "/recommendations/models":
            if isinstance(ranked, int):
                return httpx.Response(ranked, json={"message": "fixture failure"})
            return httpx.Response(200, json={"models": [{"id": model_id} for model_id in ranked]})
        model_id = path.removeprefix("/models/")
        return httpx.Response(200, json={"model": {"id": model_id, "type": "custom", "inputs": []}})

    return respond


def test_recommended_order_reaches_the_lanes_and_its_top_models_are_warmed():
    calls = []
    # Not listed, or listed but recommended past the warm count: neither is warmed.
    ranked = ["video-unlisted", "video-d", "video-b", "video-a"]
    context, _ = catalog(recommendation_service(calls, ranked))
    manager = JobManager(None, None)
    try:
        manager.fetch_catalog(
            context, model_ids=("pinned",), recommend={"render_video": ("video2video",)}, warm=2
        )
        manager.join(5)
        assert not manager.has_active()
        events = manager.drain_catalog()
        names = [name for name, _ in events]
        # The list, then the same list once its recommended order is cached, then warm-up.
        assert names == ["catalog", "catalog", "models", "models", "models", "catalog"]
        assert events[0][1]["warmup"] and events[1][1]["warmup"]
        assert not events[-1][1].get("warmup", False)
        assert [record.id for record in events[-1][1]["detailed"]] == [
            "pinned",
            "video-d",
            "video-b",
        ]
        assert context.recommended_models() == {"render_video": ranked}
        order = catalog_lanes.models_for_lane(
            "render_video", events[-1][1]["records"], recommended=context.recommended_models()
        )
        assert [record.id for record in order] == ["video-d", "video-b", "video-a", "video-c"]
        assert calls == [
            "/models",
            "/recommendations/models",
            "/models/pinned",
            "/models/video-d",
            "/models/video-b",
        ]
    finally:
        context.close()


@pytest.mark.parametrize("failure", [503, "offline", "unexpected"])
def test_without_recommendations_the_lanes_keep_pins_then_names(failure, monkeypatch, caplog):
    calls = []
    context, _ = catalog(recommendation_service(calls, 503))
    if failure == "unexpected":
        monkeypatch.setattr(context, "recommend", lambda lanes: 1 / 0)
    manager = JobManager(None, None)
    try:
        if failure == "offline":
            context.fetch_list()  # the list is cached; then online access ends
            calls.clear()
            context.update_online(False)
            monkeypatch.setattr(context, "fetch_list", lambda privacy: context.load_list_cached())
        manager.fetch_catalog(
            context, model_ids=("pinned",), recommend={"render_video": ("video2video",)}, warm=2
        )
        manager.join(5)
        assert not manager.has_active()
        events = manager.drain_catalog()
        assert [name for name, _ in events][:1] == ["catalog"]
        assert [name for name, _ in events].count("catalog") == 2  # no reordered list event
        assert context.recommended_models() == {}
        records = events[-1][1]["records"]
        order = catalog_lanes.models_for_lane("render_video", records, recommended={})
        assert [record.id for record in order] == ["video-a", "video-b", "video-c", "video-d"]
        if failure == 503:
            # One attempt: a missing ranking is not worth the read retries.
            assert calls.count("/recommendations/models") == 1
            assert "/models/pinned" in calls
        elif failure == "offline":
            assert calls == []
        else:
            assert [record.getMessage() for record in caplog.records] == [
                "model recommendations: ZeroDivisionError"
            ]
    finally:
        context.close()
