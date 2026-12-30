"""Structural checks for live chat costs, independent of CPU speed."""

import pytest
from PySide6.QtTest import QSignalSpy

from kira.ui.models import TranscriptModel


def test_tail_insert_avoids_reading_historical_replies(qapp):
    model = TranscriptModel(max_rows=3000)
    model.begin_batch()
    for i in range(2000):
        model.append(kind="assistant", runId=str(i), body="Reply")
    model.end_batch()

    class HistoricalRow(dict):
        reads = 0

        def get(self, key, default=None):
            if key in {"kind", "runId", "stepHeading"}:
                HistoricalRow.reads += 1
            return super().get(key, default)

    # Count reads of old replies rather than asserting a machine-dependent time.
    rows = [HistoricalRow(row) for row in model.rows]
    model.rows[:] = rows
    model._view_rows[:] = rows
    first = QSignalSpy(model.replyRowsChanged)
    latest = QSignalSpy(model.latestAssistantChanged)
    model.append(kind="user", runId="new", body="Question")
    model.append(kind="assistant", runId="new", body="Answer")
    model.append(kind="assistant", runId="new", body="Continuation")
    assert HistoricalRow.reads == 0
    assert (first.count(), latest.count()) == (1, 2)
    assert model.firstReplyRows["new"] == 2001 and model.latestAssistantRow == 2002


def test_indices_track_group_visibility_and_middle_removal(qapp):
    model = TranscriptModel()
    model.append(kind="assistant", runId="a", body="Opening a file")
    model.append(kind="tool", runId="a", toolId="one", status="completed")
    model.append(kind="assistant", runId="a", body="Result")
    model.append(kind="assistant", runId="b", body="Follow-up")
    assert model.firstReplyRows == {"a": 1, "b": 2}
    assert model.latestAssistantRow == 2
    model.setToolGroupExpanded(0, True)
    assert model.firstReplyRows == {"a": 2, "b": 3}
    assert model.latestAssistantRow == 3
    model.remove(2)
    assert model.firstReplyRows == {"b": 2}
    model.setToolGroupExpanded(0, False)
    assert model.firstReplyRows == {"b": 1}
    model.clear()
    assert model.latestAssistantRow == -1 and not model.firstReplyRows
    assert not model._latest_headers


@pytest.mark.parametrize("batch", [True, False])
def test_eviction_drops_lookup_keys_but_preserves_newer_duplicate(qapp, batch):
    model = TranscriptModel(max_rows=40, chunked_eviction=True)
    if batch:
        model.begin_batch()
    for i in range(400):
        model.append(kind="assistant", runId=str(i))
    if batch:
        model.end_batch()
    assert len(model._find_index) == 40
    assert model.find("0", "assistant") is None
    model.append(kind="assistant", runId="362")
    model.append(kind="assistant", runId="400")
    model.append(kind="user", runId="401")
    assert model.omitted == 364
    assert model.find("362", "assistant") == 36
    assert model.firstReplyRows["362"] == 36
    assert model.latestAssistantRow == 37


@pytest.mark.parametrize("body", ["a\n" * 65000, "a" * 1599 + "\r\nmore", "a\r\n" * 20, "x\u2028" * 22],
                         ids=["large-log", "split-crlf", "crlf", "unicode-lines"])
def test_tool_preview_preserves_line_and_character_limits(body):
    expected = "".join(body.splitlines(keepends=True)[:12])[:1600]
    if expected.endswith("\r") and body[len(expected)] == "\n":
        expected = expected[:-1]
    result = TranscriptModel._preview_fields({"kind": "tool", "body": body})
    assert result == {"previewBody": expected, "previewTruncated": True}
