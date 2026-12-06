from pathlib import Path

import pytest

from openclass_core.services.ridoc_v3 import (
    RidocV3Error,
    read_ridoc_v3,
    validate_ridoc_v3,
)
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore


def test_open_platform_selective_table_undo_with_retained_note(tmp_path):
    source = read_ridoc_v3(Path(__file__).parent / "fixtures/structured-history.ridoc")
    assert source.manifest["spec_version"] == "3.8"
    store = RidocWorkspaceStore(tmp_path / "courses", tmp_path / "index.sqlite")
    item = store.import_archive("reader", source)
    restored = store.load_package("reader", package_id=item.package_id)
    table, figure, note = restored.lessons[0].board_document.content_json["content"]
    assert table["content"][2]["content"][1]["content"][0]["content"][0]["text"] == "46"
    assert figure["attrs"]["blockId"] == "legacy-added-locator"
    assert (
        note["content"][0]["text"] == "Verified observation."
        and note["attrs"]["textAlign"] == "right"
    )
    source.manifest["spec_version"] = "3.7"
    with pytest.raises(RidocV3Error, match="3.8"):
        validate_ridoc_v3(source)
