"""
OKF versions (criteria v1.1.0): what a scan, an offer and the two requests carry when the engine
reports which OKF versions a folder meets. The engine's switch is forced on here, so this holds
whatever the installed engine's default is. HTTP is mocked: nothing reaches jidoseal.com.
"""
from __future__ import annotations

import io
import json
import urllib.request

import pytest

import checkout_client
import okf_manifest
import okf_trust
from conftest import call_tool

CUSTOMER = {"company": "Acme Ltd", "submitter_name": "Ada Lovelace",
            "submitter_email": "ada@example.com", "confirm": True}


@pytest.fixture
def sent(monkeypatch):
    """Every request body, with the engine reporting OKF versions."""
    if not hasattr(okf_manifest, "OKF_VERSIONS_ON"):
        pytest.fail("the installed engine has no OKF version check; jidoseal 0.3.0 is needed")
    monkeypatch.setattr(okf_manifest, "OKF_VERSIONS_ON", True)
    monkeypatch.setenv("JIDOSEAL_SITE_URL", "https://site.test")
    bodies = []

    def fake(req, timeout=None):
        bodies.append(json.loads(req.data.decode("utf-8")))
        return io.BytesIO(json.dumps({"url": "https://checkout.stripe.test/c/1", "id": "abc",
                                      "status": "pending", "message": "ok"}).encode("utf-8"))
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return bodies


def test_a_plain_note_leaves_v03_met_and_out_of_the_paid_counts(gold_root, sent):
    (gold_root / "plain.md").write_text("just a note\n", encoding="utf-8")
    _, scan = call_tool("jidoseal_scan", {"root": str(gold_root)})
    assert scan["corpus"]["criteria_version"] == "1.1.0"
    assert scan["engine_version"] == "jidoseal-mcp/okf-criteria-1.1.0"
    assert scan["okf_versions"]["meets"] == ["0.3"] and scan["okf_versions"]["suggestions"]
    assert scan["corpus"]["file_count"] == 27 and scan["qualifyingFileCount"] == 26
    assert [scan["filesBelow"][t] for t in ("bronze", "silver", "gold")] == [0, 0, 0]

    is_error, payload = call_tool("jidoseal_start_checkout", {"root": str(gold_root), **CUSTOMER})
    assert not is_error, payload
    assert sent[0]["okfVersions"] == [{"version": "0.2", "meets": False}, {"version": "0.3", "meets": True}]
    assert sent[0]["qualifyingFileCount"] == 26 and sent[0]["fileCount"] == 27
    assert "plain.md" not in json.dumps(sent[0])


def test_the_free_request_goes_by_the_versions_met_not_by_three_of_three(okf_root, sent):
    (okf_root / "plain.md").write_text("just a note\n", encoding="utf-8")
    is_error, payload = call_tool("jidoseal_request_free_certificate", {"root": str(okf_root), **CUSTOMER})
    assert not is_error, payload
    assert sent[0]["okf11Result"] == "1/3" and sent[0]["qualifyingFileCount"] == 30
    assert sent[0]["okfVersions"][1] == {"version": "0.3", "meets": True}


@pytest.mark.parametrize("tool", ["jidoseal_start_checkout", "jidoseal_request_free_certificate"])
def test_24_qualifying_files_get_no_price_and_no_request(gold_root, sent, tool):
    for name in ("page-00", "page-01"):
        (gold_root / f"{name}.md").write_text("just a note\n", encoding="utf-8")
    _, offer = call_tool("jidoseal_certification_offer", {"root": str(gold_root)})
    assert offer["price"] is None and offer["certified_eligible"] is False
    assert offer["free_certificate"]["eligible"] is False
    assert "1 more file" in offer["next_step"]
    is_error, payload = call_tool(tool, {"root": str(gold_root), **CUSTOMER})
    assert is_error and "Nothing was sent" in payload["error"]
    assert sent == []


def test_the_free_body_still_needs_three_of_three_without_a_report():
    with pytest.raises(checkout_client.CheckoutError, match="3/3"):
        checkout_client.build_free_body("A", "B", "a@b.co", 50, "a" * 64, "1/3", 30)


@pytest.mark.parametrize("text", [
    "---\ntype: note\n---\nx\n", "---\r\ntype: note\r\n---\r\nx\r\n", "\ufeff---\ntype: note\n---\n",
    "no block\n", "", "---\n---\n", "---\ntitle: No type\n---\n", "---\ntype:\n---\n",
    "---\ntype: '  '\n---\n", "---\ntype: []\n---\n", "---\ntype: 0\n---\n", "---\ntype: note\nnever closed\n",
    "---\ntype: [unclosed\n---\n", "---\n- a\n- list\n---\n", "---\ntype: note\nd: 2026-13-45\n---\n",
    "---   \ntype: note\n---  \n", " ---\ntype: note\n---\n", "----\ntype: note\n---\n",
    "---\ntype: note\ntitle: a --- b\n---\n", "---\n\ttype: note\n---\n",
    # A tagged value that does not fit its tag is text; one YAML cannot read at all breaks the block.
    "---\ntype: note\nx: !!bool maybe\n---\n", "---\ntype: note\nx: !!timestamp soon\n---\n",
    "---\ntype: note\nx: !!int\n---\n", "---\ntype: note\nx: !!float\n---\n",
    "---\ntype: note\nx: !!int x\n---\n", "---\ntype: note\nx: !!timestamp 2026-13-45\n---\n",
    "---\ntype: note\nx: " + "[" * 3000 + "]" * 3000 + "\n---\n",
])
def test_the_per_file_check_agrees_with_the_engine(text):
    """okf_trust judges one file on its own, without the engine; the engine must agree."""
    # The field list only feeds the tier grade, which the version rules don't read.
    concept = {"x.md": okf_manifest.okf_concept(text, okf_manifest.fields_present(""), {}, ".", None)}
    met = {v: not any(rules(concept, {}).values()) for v, rules in okf_manifest.OKF_RULESETS.items()}
    mine = okf_trust.okf_versions_of(text)
    assert {v: a != okf_trust.FAILS for v, a in mine.items()} == met
    is_concept = concept["x.md"]["state"] == "ok" and concept["x.md"]["has_type"]
    assert (mine["0.3"] == okf_trust.MEETS) == is_concept


def test_the_trust_tool_reports_both_versions(tmp_path):
    (tmp_path / "a.md").write_text("---\ntype: note\n---\n", encoding="utf-8")
    (tmp_path / "plain.md").write_text("just a note\n", encoding="utf-8")
    (tmp_path / "broken.md").write_text("---\ntype: note\nnever closed\n", encoding="utf-8")
    _, payload = call_tool("jidoseal_trust", {"path": str(tmp_path)})
    assert payload["summary"]["files_not_meeting"] == {"0.2": 2, "0.3": 1}
    by_path = {f["path"]: f["okf_versions"] for f in payload["files"]}
    assert by_path["plain.md"] == {"0.2": "does not meet", "0.3": "not a concept file"}
