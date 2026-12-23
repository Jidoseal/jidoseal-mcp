#!/usr/bin/env python3
"""
jidoseal_mcp.py — JidoSeal's inbound MCP server (JSON-RPC 2.0 over stdio).
==========================================================================
Lets a host tool (Claude Code, Cursor, an OpenKnowledge workflow, any MCP client) run
JidoSeal's free local scan and reach the paid certification from inside its own environment,
without the customer leaving the host. The scan runs on this machine; that it sends nothing is
JidoSeal's own claim about a proprietary engine, checked by the tests (see the README).

It exposes the website's model, unchanged:
  1. `jidoseal_scan`                  — the free Self-Check. Returns the corpus's tier
                                        (OKF Certified/Bronze/Silver/Gold), the per-file list of missing
                                        fields, and coverage — the same answer /app/run gives
                                        for the same corpus (scan_result.py explains how that
                                        identity is held). Runs locally; opens no socket
                                        (tests/test_network_boundary.py).
  2. `jidoseal_certification_offer`   — what certification would cost for this corpus and why,
                                        what it includes, and exactly which facts a purchase
                                        would send. Also local: it computes an offer, it
                                        does not start one.
  3. `jidoseal_start_checkout`        — (Bronze/Silver/Gold) creates a real Stripe Checkout session on jidoseal.com
                                        and returns its URL for the customer to open. One of
                                        the two tools here that touch the network, and it takes
                                        no payment: Stripe does that, on jidoseal.com, only
                                        when the customer completes the checkout themselves.
     `jidoseal_request_free_certificate` — asks jidoseal.com for the FREE OKF Certified
                                        certificate (POST /api/certify-free); the site emails
                                        the customer a confirmation link. Also network-touching,
                                        also only with `confirm: true`.
  4. `jidoseal_trust`                 — stale / unverified / ok for a document (or every
                                        document in a folder), from its OKF v0.2 trust and
                                        lifecycle frontmatter (okf_trust.py). Local, read-only.
  5. `jidoseal_changes`               — what changed in a folder's Markdown since a git commit,
                                        and which verified documents the edit left
                                        unconfirmed (git_changes.py). Local, read-only; runs
                                        the `git` program with transports disabled.

=================================================================================================
ARM'S LENGTH — WHY THIS IS A SEPARATE PROCESS SPEAKING A PUBLIC PROTOCOL
=================================================================================================
Hosts that call this server may be GPL-3.0 (OpenKnowledge is). So the boundary
between them is a process boundary and a published wire protocol: JSON-RPC 2.0 over stdio, per
the Model Context Protocol spec. This package contains no OpenKnowledge source, vendors
none, links none, and imports none — the dependency in both directions is on the PROTOCOL, and
the only data crossing is MCP's own JSON envelopes plus JidoSeal's own scan result. No host's
internal data structures enter this process and none of ours leave it. That is the FSF's own
arm's-length test for separate works, and it is why this file speaks JSON and not Python.

Nothing here is specific to any one host. The same server serves Claude Code, Cursor and an
OpenKnowledge workflow identically — see README.md.

=================================================================================================
STDOUT IS THE WIRE
=================================================================================================
On stdio transport, stdout carries the JSON-RPC stream and NOTHING else: one stray `print()`
from any imported module corrupts the session. So `main()` takes the real stdout for framing
and rebinds `sys.stdout` to stderr before a single engine module is used (the engine's own
prints live in `__main__`/CLI paths, but "lives in a branch we don't call" is not a guarantee —
this is). Diagnostics go to stderr, where MCP hosts already collect them.

=================================================================================================
ZERO NETWORK ON THE FREE PATH — A PROPERTY OF THE IMPORT GRAPH
=================================================================================================
This module imports stdlib (json/os/sys/typing) plus `scan_result` and `offer`, and neither
they nor anything they pull in (`local_runner`, `okf_manifest`, `attestation`, and the engine
modules those use) imports socket, urllib, or any HTTP client. `checkout_client` — the one
module that does — is imported INSIDE the `jidoseal_start_checkout` and `jidoseal_request_free_certificate`
handlers, so it is not even
loaded during a scan. Both halves are checked by static AST inspection
(tests/test_import_graph.py), and real scans with sockets blocked, in-process and over stdio,
prove the executed path opens no socket and resolves no hostname either
(tests/test_network_boundary.py).
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import offer as offer_mod  # noqa: E402
import okf_trust  # noqa: E402
import scan_result  # noqa: E402
from engine_path import ensure_engine_on_path  # noqa: E402

ensure_engine_on_path()

import local_runner  # noqa: E402  — VERSION

SERVER_NAME = "jidoseal"
# Tracks the engine/CLI version (local_runner.VERSION) it scans with, with this surface's own
# suffix: the scan a host gets is the CLI's scan, so a bug report naming a version can be
# resolved against one number.
SERVER_VERSION = f"{local_runner.VERSION}+mcp.3"

# The MCP revisions this server implements. `initialize` echoes the client's own when we know
# it (the spec's negotiation rule) and otherwise offers the newest we speak.
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
LATEST_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[0]

# Copy-truth, stated once (scan_result.SCAN_EGRESS_CLAIM) and reused in the scan and offer tool
# descriptions, their results and the stderr banner. It is worded as JidoSeal's own claim,
# because the engine is proprietary. The engine's own sentence (local_runner.EGRESS_DISCLOSURE,
# which engine 0.1.3 stated as a bare fact) is not shown anywhere by this server;
# tests/test_packaging.py holds that. The paid path has its own, separately stated list.
EGRESS_LINE = scan_result.SCAN_EGRESS_CLAIM

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "jidoseal_scan",
        "title": "JidoSeal Self-Check (free, local)",
        "description": (
            "Run JidoSeal's free Self-Check over a folder of Markdown documents on THIS "
            "machine and return its JidoSeal tier under the OKF Folder Criteria — OKF Certified, "
            "Bronze, Silver or Gold, tiers defined by JidoSeal — "
            "plus, for every OKF file (one with frontmatter that parses and a `type`), which fields are missing for the next tier, and the "
            "corpus's coverage against each tier. Same rubric as the Self-Check at "
            "jidoseal.com/app/run; the known differences are in section 8 of the criteria "
            "and in its change log. "
            "OKF Certified (free): the folder meets OKF v0.2, v0.3 or both, with at least 25 OKF files. "
            "Bronze: adds a title, description, date and owner on every OKF file. "
            "Silver: adds a status, a review policy and the dates of its last and next review on "
            "every OKF file. "
            "Gold: adds AI-provenance fields: sources, AI involvement and licence. "
            "Bronze and Silver fields help evidence documented-information practice described in "
            "ISO 9001 clause 7.5 and do not show conformity with ISO 9001 or ISO 30401. "
            "Gold is not ISO/IEC 42001 certification. A JidoSeal certificate is not an ISO "
            "certification. "
            "Each gap is marked AUTO "
            "(JidoSeal can propose the value) or NEEDS-CLIENT (only the owner can answer it), "
            "so the caller can close them. "
            "When the engine reports OKF versions, the result also carries `okf_versions` (which of "
            "OKF v0.2 and v0.3 the folder meets, and suggestions for the rest) and "
            "`qualifyingFileCount` (files with OKF frontmatter and a `type`; a certificate needs "
            "25). OKF is by Google; JidoSeal is not affiliated with Google. "
            "Free and unlimited. " + EGRESS_LINE + " "
            "Writes the scan's own records to <root>/.jidoseal/ (manifest.json and an "
            "appended progress.ndjson) and nowhere else. Refuses a folder that contains a "
            "symlink to a directory or to a file outside the folder, so nothing outside it is "
            "read."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {
                    "type": "string",
                    "description": "Absolute path of the folder to scan. Every *.md file under "
                                   "it is scanned, recursively.",
                },
                "include_machine": {
                    "type": "boolean",
                    "default": False,
                    "description": "Scan every Markdown file, ignoring this corpus's own "
                                   "machine/transient excludes from .jidoseal/config.yaml. "
                                   "Leave false: the certified path scans without it.",
                },
            },
            "required": ["root"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
    },
    {
        "name": "jidoseal_certification_offer",
        "title": "What JidoSeal certification would cost for this corpus",
        "description": (
            "Scan a folder locally and return the certification offer for it: the tier it "
            "qualifies for, the real price for that tier (OKF Certified is free; Bronze $349, "
            "Silver $599, Gold $999) and why that price applies, what the "
            "certificate includes (a dated certificate bound to a Merkle root of the corpus, "
            "a verifiable badge, a public verification page, a registry listing), and the "
            "exact list of facts a purchase would send to jidoseal.com. Charges nothing, "
            "starts nothing, and makes no request to jidoseal.com or Stripe — it is a local "
            "computation about a purchase "
            "the customer has not made. " + EGRESS_LINE
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Absolute path of the folder."},
                "include_machine": {
                    "type": "boolean",
                    "default": False,
                    "description": "Base the offer's local scan on every Markdown file, ignoring "
                                   "this corpus's own machine/transient excludes from "
                                   ".jidoseal/config.yaml. Leave false: the certified path "
                                   "scans without it.",
                },
            },
            "required": ["root"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
    },
    {
        "name": "jidoseal_start_checkout",
        "title": "Start the JidoSeal certification purchase (returns a Stripe Checkout link)",
        "description": (
            "Ask jidoseal.com to create a Stripe Checkout session for certifying this corpus at "
            "Bronze, Silver or Gold, and return the checkout URL for the customer to open and "
            "pay. (An OKF Certified folder is certified free: use "
            "jidoseal_request_free_certificate.) Call it only with "
            "the customer's explicit go-ahead, and set `confirm` to true only then: without "
            "`confirm: true` it sends nothing and returns an error. It does NOT take a "
            "payment — this server never sees a card, Stripe hosts the checkout, and nothing "
            "is charged or issued unless the customer completes it themselves. "
            "This tool contacts the network, and it sends only: "
            "company, name and email as typed by the customer, the tier, a 0-100 score, the "
            "corpus's Merkle root, three counts of files below each tier, the number of files, the "
            "criteria version, the local scan's id and, when the scan reports them, each OKF "
            "version met or not and the number of qualifying files. No "
            "file contents, no file names, no per-file hashes, no paths. The tier, score and "
            "Merkle root are taken from a fresh local scan run here — never from the caller. "
            + offer_mod.PURCHASE_STRIPE_HOP
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Absolute path of the folder to certify."},
                "company": {"type": "string", "description": "The customer's company name, as it should appear on the certificate."},
                "submitter_name": {"type": "string", "description": "The person submitting, as typed by them."},
                "submitter_email": {"type": "string", "description": "Where the certificate and receipt go."},
                "confirm": {
                    "type": "boolean",
                    "description": "Must be true, and set only after the customer has explicitly "
                                   "said to start the purchase. Anything else sends nothing.",
                },
                "include_machine": {
                    "type": "boolean",
                    "default": False,
                    "description": "Run the fresh local scan over every Markdown file, ignoring "
                                   "this corpus's own machine/transient excludes from "
                                   ".jidoseal/config.yaml. Leave false: the certified path "
                                   "scans without it.",
                },
            },
            "required": ["root", "company", "submitter_name", "submitter_email", "confirm"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True},
    },
    {
        "name": "jidoseal_request_free_certificate",
        "title": "Request the free OKF Certified certificate (emails a confirmation link)",
        "description": (
            "Ask jidoseal.com for the FREE OKF Certified certificate for this corpus. The folder "
            "must meet OKF v0.2 or v0.3, which includes 25 or more files that have OKF "
            "frontmatter and a `type`. Call it only with the customer's explicit go-ahead, and set `confirm` to "
            "true only then: without `confirm: true` it sends nothing and returns an error. "
            "jidoseal.com answers by emailing the customer a confirmation link (it expires in "
            "72 hours); the certificate is issued when they open it. Nothing is charged. "
            "There is one free certificate per email address, per folder and per company "
            "domain. This tool contacts the network, and it sends only: company, name and "
            "email as typed by the customer, a 0-100 score, the corpus's Merkle root, the "
            "OKF v0.2 rule count (such as 3/3), the number of files, one digest of the folder's "
            "config file (or the text absent:no-config-file) and, when the scan reports them, each "
            "OKF version met or not and the number of qualifying files. No file contents, no file names, no per-file "
            "hashes, no paths. The score, Merkle root and file count are taken from a fresh "
            "local scan run here — never from the caller."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {"type": "string", "description": "Absolute path of the folder to certify."},
                "company": {"type": "string", "description": "The customer's company name, as it should appear on the certificate."},
                "submitter_name": {"type": "string", "description": "The person submitting, as typed by them."},
                "submitter_email": {"type": "string", "description": "Where the confirmation link goes."},
                "confirm": {
                    "type": "boolean",
                    "description": "Must be true, and set only after the customer has explicitly "
                                   "said to request the free certificate. Anything else sends "
                                   "nothing.",
                },
                "include_machine": {
                    "type": "boolean",
                    "default": False,
                    "description": "Run the fresh local scan over every Markdown file, ignoring "
                                   "this corpus's own machine/transient excludes from "
                                   ".jidoseal/config.yaml. Leave false: the certified path "
                                   "scans without it.",
                },
            },
            "required": ["root", "company", "submitter_name", "submitter_email", "confirm"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True},
    },
    {
        "name": "jidoseal_trust",
        "title": "Can I rely on this document? (OKF v0.2 trust check, free, local)",
        "description": (
            "Before relying on a Markdown document, ask whether it is still trustworthy. Reads "
            "its OKF v0.2 frontmatter on THIS machine and answers \"stale\", \"unverified\" "
            "or \"ok\", with the reasons: stale when `stale_after` has passed or `status` is "
            "deprecated; unverified when there is no `verified` entry, when the content "
            "changed (`generated.at`) after its latest verification, or when `status` is "
            "draft. Also says whether each file meets OKF v0.2 conformance (parseable "
            "frontmatter with a non-empty `type`) and whether it meets OKF v0.2 and v0.3 "
            "(`okf_versions`), returns the trust tier of OKF v0.2 §5.3 (unverified / "
            "machine-confirmed / human-reviewed) and which text of OKF v0.2 the timestamps "
            "follow: OKF v0.2 changed on 2026-08-21 (bare dates became datetimes with a UTC "
            "offset) without a version bump, and both forms are accepted. Give a file for "
            "one answer, or a folder for every *.md under it. Free. Reads only; writes "
            "nothing. Makes no network connection: this tool is plain Python in this package "
            "and does not call the proprietary scan engine."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute path of a Markdown file, or of a folder to check "
                                   "every *.md under it.",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
    },
    {
        "name": "jidoseal_changes",
        "title": "What changed in these notes, and what trust did it break? (free, local)",
        "description": (
            "After an agent (or a person) edits a folder of Markdown that is in a git "
            "repository, list every *.md that differs from a commit (default HEAD, so: the "
            "edits not yet committed, plus new files), and for each one say what changed in "
            "its frontmatter and body and what that did to its OKF v0.2 trust: a verified "
            "document whose content changed while `verified` did not (its confirmation now "
            "predates the text), `verified` removed, `generated.at` not updated, `type` "
            "removed, `status` or `stale_after` changed, a document that was ok and no longer "
            "is. Free. Reads only; writes nothing. Runs the local `git` program with "
            "transports disabled (protocol.allow=never, no lazy fetch), so it makes no network "
            "connection; it does not call the proprietary scan engine."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "root": {
                    "type": "string",
                    "description": "Absolute path of the folder (inside a git working tree).",
                },
                "since": {
                    "type": "string",
                    "default": "HEAD",
                    "description": "The commit, branch or tag to compare the files on disk "
                                   "against, for example HEAD (uncommitted edits) or HEAD~5.",
                },
            },
            "required": ["root"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
    },
]


# ---------------------------------------------------------------------------------------------
# Tool handlers. Each returns a JSON-serialisable dict; raising ToolError turns into an
# `isError: true` tool result (a tool that failed), never a JSON-RPC error (a protocol that
# failed) — the distinction MCP draws so a model can see and react to the failure.
# ---------------------------------------------------------------------------------------------
class ToolError(Exception):
    pass


def _root_arg(args: Dict[str, Any]) -> str:
    root = args.get("root")
    if not isinstance(root, str) or not root.strip():
        raise ToolError("`root` is required: the absolute path of the folder to scan.")
    root = os.path.expanduser(root.strip())
    if not os.path.isdir(root):
        raise ToolError(f"scan root does not exist (or is not a directory): {root}")
    _refuse_links_out(root)
    return root


# Engine 0.1.3 found files with `glob("**/*.md", recursive=True)`, which follows symlinks: a
# symlinked directory was descended into (a link back up the tree was expanded until the OS gave
# up), and a symlinked `.md` file was read wherever it pointed. So a folder holding such a link
# had content from OUTSIDE it hashed into the scan. Engine 0.1.4, pinned here, refuses a link
# that leads outside and never descends a directory link. This server keeps its own check anyway,
# run before the engine is called, and a little stricter: it refuses any symlinked directory.
# The check mirrors what a scan can reach — names starting with "." are skipped — plus the
# `.jidoseal/` records the engine reads and writes (the same list engine 0.1.4 refuses), so
# that writes cannot be redirected out of the folder either.
_RECORD_NAMES = ("manifest.json", "progress.ndjson", "config.yaml", "consent.json",
                 "audit.jsonl", "backups")


def _inside(path: str, real_root: str) -> bool:
    return os.path.commonpath([os.path.realpath(path), real_root]) == real_root


def _refuse_links_out(root: str) -> None:
    real_root = os.path.realpath(root)
    bad: List[str] = []
    jdir = os.path.join(root, ".jidoseal")
    for p in [jdir] + [os.path.join(jdir, n) for n in _RECORD_NAMES]:
        if os.path.islink(p):
            bad.append(os.path.relpath(p, root))
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for d in dirnames:
            if os.path.islink(os.path.join(dirpath, d)):
                bad.append(os.path.relpath(os.path.join(dirpath, d), root) + os.sep)
        for f in sorted(filenames):
            p = os.path.join(dirpath, f)
            if (f.endswith(".md") and not f.startswith(".") and os.path.islink(p)
                    and not _inside(p, real_root)):
                bad.append(os.path.relpath(p, root))
    # `os.walk` lists a symlinked directory under `dirnames` but, with followlinks=False,
    # never descends into it — so the refusal above is complete for what a scan could reach.
    if bad:
        shown = ", ".join(bad[:10]) + (f" (and {len(bad) - 10} more)" if len(bad) > 10 else "")
        raise ToolError(
            "Not scanned: this folder contains symlinks that would make the scan read or write "
            f"outside it: {shown}. JidoSeal does not follow symlinks to directories, or to files "
            "outside the folder. Remove them, or scan the folder they point to directly."
        )


def _scan(args: Dict[str, Any]) -> Dict[str, Any]:
    return scan_result.build_scan_result(_root_arg(args),
                                         include_machine=bool(args.get("include_machine", False)))


def tool_jidoseal_scan(args: Dict[str, Any]) -> Dict[str, Any]:
    result = _scan(args)
    result["egress"] = EGRESS_LINE
    return result


def tool_jidoseal_certification_offer(args: Dict[str, Any]) -> Dict[str, Any]:
    root = _root_arg(args)
    result = scan_result.build_scan_result(
        root, include_machine=bool(args.get("include_machine", False)))
    return offer_mod.build_offer(result, root)


def tool_jidoseal_start_checkout(args: Dict[str, Any]) -> Dict[str, Any]:
    # The explicit go-ahead, checked before anything else: no scan, no import of the network
    # module, no request. Only the JSON literal `true` counts — not "true", not 1.
    if args.get("confirm") is not True:
        raise ToolError(
            "Nothing was sent. jidoseal_start_checkout starts a purchase, so it runs only with "
            "`confirm: true`, set after the customer has explicitly said to go ahead. A "
            "purchase would send: " + ", ".join(offer_mod.egress_fields(offer_mod.PURCHASE_EGRESS_FIELDS)) + "."
        )

    # Imported HERE, and only here: the network-capable module must not be on the scan path's
    # import graph. See this file's header.
    import checkout_client

    root = _root_arg(args)
    result = scan_result.build_scan_result(
        root, include_machine=bool(args.get("include_machine", False)))
    tier = result["corpus"]["tier"]
    not_yet = offer_mod.not_eligible_note(result)
    if not_yet:
        raise ToolError(f"{not_yet} Nothing was sent.")
    if tier == "okf-certified":
        raise ToolError(
            "This corpus is OKF Certified, which is free, so there is no checkout to start. "
            "Call jidoseal_request_free_certificate for the free certificate, or close the "
            "Bronze fields jidoseal_scan lists (free, on this machine) to reach Bronze ($349)."
        )
    if tier not in offer_mod.PAID_TIERS:
        raise ToolError(
            "This corpus is not at Bronze yet, so there is nothing to certify and no checkout "
            "to start. Run jidoseal_scan, close the missing fields it lists (free, on this "
            "machine), and try again."
        )

    try:
        body = checkout_client.build_body(
            company=args.get("company", ""),
            submitter_name=args.get("submitter_name", ""),
            submitter_email=args.get("submitter_email", ""),
            requested_tier=tier,
            score=result["score"],
            merkle_root=result["merkleRoot"],
            audit_id=result["audit_id"],
            files_below=result["filesBelow"],
            file_count=result["corpus"]["file_count"],
            criteria_version=result["corpus"]["criteria_version"],
            okf_versions=result.get("okf_versions"),
        )
        out = checkout_client.submit(offer_mod.site_url(), body)
    except checkout_client.CheckoutError as e:
        raise ToolError(str(e)) from None

    price = offer_mod.price_for(tier)
    return {
        "checkout_url": out["url"],
        "instruction": "Open this link to pay. JidoSeal never sees the card — Stripe hosts the "
                       "checkout. Nothing is charged, and no certificate is issued, unless the "
                       "customer completes it there.",
        "tier": tier,
        "price": price,
        "corpus": {
            "root": os.path.abspath(root),
            "file_count": result["corpus"]["file_count"],
            "score": result["score"],
            "merkle_root": result["merkleRoot"],
            "audit_id": result["audit_id"],
            # The corpus definition this purchase would certify under — the same digest the
            # certificate records. Returned so the caller can
            # record it alongside the checkout it just started; it is NOT part of what the
            # checkout body sends, because the certificate's copy is computed server-side from
            # the corpus itself at issuance, never taken from a caller's word.
            "config_hash": result["scan"]["config_hash"],
        },
        "sent_to_site": out["sent"],
        "passed_on_to_stripe": offer_mod.PURCHASE_STRIPE_HOP,
        "not_sent": offer_mod.PURCHASE_EGRESS_NOT_SENT,
        "endpoint": out["endpoint"],
    }


def tool_jidoseal_request_free_certificate(args: Dict[str, Any]) -> Dict[str, Any]:
    # Same gate as the paid tool: the explicit go-ahead, checked before anything else. No scan,
    # no import of the network module, no request. Only the JSON literal `true` counts.
    if args.get("confirm") is not True:
        raise ToolError(
            "Nothing was sent. jidoseal_request_free_certificate asks jidoseal.com for a "
            "certificate, so it runs only with `confirm: true`, set after the customer has "
            "explicitly said to go ahead. The request would send: "
            + ", ".join(offer_mod.egress_fields(offer_mod.FREE_EGRESS_FIELDS)) + "."
        )

    import checkout_client  # HERE, and only here (and in start_checkout): see this file's header.

    root = _root_arg(args)
    result = scan_result.build_scan_result(
        root, include_machine=bool(args.get("include_machine", False)))
    report = result.get("okf_versions")
    not_yet = offer_mod.not_eligible_note(result)
    if not_yet:
        short = report["qualifying"] < offer_mod.FREE_MIN_FILES
        raise ToolError(
            not_yet + (f" A certificate needs {offer_mod.FREE_MIN_FILES} or more files with OKF "
                       "frontmatter." if short else "") + " Nothing was sent.")
    if (report is None and result["okf11Result"] != "3/3") or result["corpus"]["tier"] == "none":
        raise ToolError(
            "This corpus is not OKF Certified yet: every file must pass the three OKF v0.2 §11 "
            "conformance rules. Run jidoseal_scan, close what it lists (free, on this machine), "
            "and try again. Nothing was sent."
        )
    if report is None and result["corpus"]["file_count"] < offer_mod.FREE_MIN_FILES:
        raise ToolError(
            f"A free certificate needs {offer_mod.FREE_MIN_FILES} or more files; this folder "
            f"has {result['corpus']['file_count']}. Nothing was sent."
        )
    try:
        body = checkout_client.build_free_body(
            company=args.get("company", ""),
            submitter_name=args.get("submitter_name", ""),
            submitter_email=args.get("submitter_email", ""),
            score=result["score"],
            merkle_root=result["merkleRoot"],
            okf11_result=result["okf11Result"],
            file_count=result["corpus"]["file_count"],
            config_sha256=result["scan"]["config_hash"],
            okf_versions=report,
        )
        out = checkout_client.submit_free(offer_mod.site_url(), body)
    except checkout_client.CheckoutError as e:
        raise ToolError(str(e)) from None

    return {
        "request_id": out["id"],
        "status": out["status"],
        "site_message": out["message"],
        "instruction": "Ask the customer to open the confirmation link jidoseal.com emailed to "
                       "them. " + offer_mod.FREE_NEXT_STEPS,
        "tier": "okf-certified",
        "price": offer_mod.price_for("okf-certified"),
        "corpus": {
            "root": os.path.abspath(root),
            "file_count": result["corpus"]["file_count"],
            "score": result["score"],
            "merkle_root": result["merkleRoot"],
        },
        "sent_to_site": out["sent"],
        "not_sent": offer_mod.PURCHASE_EGRESS_NOT_SENT,
        "endpoint": out["endpoint"],
    }


# How many files a folder answer from jidoseal_trust lists in full; the summary counts them all.
TRUST_MAX_FILES = 500


def tool_jidoseal_trust(args: Dict[str, Any]) -> Dict[str, Any]:
    path = args.get("path")
    if not isinstance(path, str) or not path.strip():
        raise ToolError("`path` is required: the absolute path of a Markdown file or a folder.")
    path = os.path.expanduser(path.strip())
    if os.path.isfile(path):
        if not path.endswith(".md"):
            raise ToolError(f"not a Markdown (.md) file: {path}")
        with open(path, "rb") as fh:
            answer = okf_trust.trust_of_text(fh.read().decode("utf-8", "replace"))
        return {"path": os.path.abspath(path), **answer}
    if not os.path.isdir(path):
        raise ToolError(f"no such file or folder: {path}")
    _refuse_links_out(path)
    rels: List[str] = []
    for dirpath, dirnames, filenames in os.walk(path, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for f in sorted(filenames):
            if f.endswith(".md") and not f.startswith(".") and f not in ("index.md", "log.md"):
                rels.append(os.path.relpath(os.path.join(dirpath, f), path))
    files = []
    for rel in rels:
        with open(os.path.join(path, rel), "rb") as fh:
            files.append({"path": rel, **okf_trust.trust_of_text(fh.read().decode("utf-8", "replace"))})
    count: Dict[str, int] = {"stale": 0, "unverified": 0, "ok": 0}
    for f in files:
        count[f["verdict"]] += 1
    return {
        "root": os.path.abspath(path),
        "summary": {"files": len(files), **count,
                    "okf_conformant": all(f["okf_conformant"] for f in files) if files else None,
                    "files_not_conformant": sum(not f["okf_conformant"] for f in files),
                    # Per version, over these files only: index.md, log.md and the 25-file floor
                    # are judged by jidoseal_scan.
                    "files_not_meeting": {
                        v: sum(f["okf_versions"][v] == okf_trust.FAILS for f in files)
                        for v in ("0.2", "0.3")},
                    "which_0_2": okf_trust.which_text(
                        s["fits"] for f in files for s in f["timestamps"])},
        "not_checked": "index.md and log.md (OKF reserved files; jidoseal_scan checks them), and "
                       "hidden files",
        "files": [f for f in files if f["verdict"] != "ok"][:TRUST_MAX_FILES]
                 + [{"path": f["path"], "verdict": "ok", "trust_tier": f["trust_tier"],
                     "okf_conformant": f["okf_conformant"], "okf_versions": f["okf_versions"]}
                    for f in files if f["verdict"] == "ok"][:TRUST_MAX_FILES],
        "spec_texts": okf_trust.SPEC_TEXTS,
    }


def tool_jidoseal_changes(args: Dict[str, Any]) -> Dict[str, Any]:
    # Imported HERE, and only here: the one module that starts a process (`git`) must not be
    # on the scan path's import graph. See git_changes.py.
    import git_changes

    root = _root_arg(args)
    since = args.get("since", "HEAD")
    try:
        return {"root": os.path.abspath(root), **git_changes.changes(root, since)}
    except git_changes.ChangesError as e:
        raise ToolError(str(e)) from None


HANDLERS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "jidoseal_scan": tool_jidoseal_scan,
    "jidoseal_certification_offer": tool_jidoseal_certification_offer,
    "jidoseal_start_checkout": tool_jidoseal_start_checkout,
    "jidoseal_request_free_certificate": tool_jidoseal_request_free_certificate,
    "jidoseal_trust": tool_jidoseal_trust,
    "jidoseal_changes": tool_jidoseal_changes,
}


# ---------------------------------------------------------------------------------------------
# JSON-RPC 2.0 / MCP plumbing.
# ---------------------------------------------------------------------------------------------
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
PARSE_ERROR = -32700


def _result(msg_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _tool_result(payload: Dict[str, Any], is_error: bool = False) -> Dict[str, Any]:
    """MCP tool result. The payload travels as pretty-printed JSON in a single text block —
    readable by a model, parseable by a program. `structuredContent` carries the same object
    for clients that prefer it; no `outputSchema` is declared, so no client is obliged to
    validate it against a shape this server would then have to keep in two places."""
    out: Dict[str, Any] = {
        "content": [{"type": "text", "text": json.dumps(payload, indent=2, sort_keys=False)}],
        "isError": is_error,
    }
    if not is_error:
        out["structuredContent"] = payload
    return out


def handle_message(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One JSON-RPC message in, at most one response out. Returns None for notifications
    (no `id`), which per the spec are never answered."""
    method = msg.get("method")
    msg_id = msg.get("id")
    is_notification = "id" not in msg
    params = msg.get("params") or {}

    if is_notification:
        return None

    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in SUPPORTED_PROTOCOL_VERSIONS else LATEST_PROTOCOL_VERSION
        return _result(msg_id, {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "title": "JidoSeal", "version": SERVER_VERSION},
            "instructions": (
                "JidoSeal checks a Markdown knowledge base against OKF and the OKF Folder "
                "Criteria tiers: OKF Certified (free), Bronze, Silver and Gold. Bronze and "
                "Silver fields help evidence documented-information practice described in ISO "
                "9001 clause 7.5 and do not show conformity with ISO 9001 or ISO 30401; Gold is "
                "not ISO/IEC 42001 certification; a JidoSeal certificate is not an ISO "
                "certification. Start with jidoseal_scan on the folder: it runs on "
                "this machine, costs nothing, and returns the tier plus the missing fields "
                "per file so they can be fixed for free. " + EGRESS_LINE + " "
                "jidoseal_certification_offer then "
                "prices the optional certificate. For an OKF Certified folder the certificate is free: "
                "jidoseal_request_free_certificate asks jidoseal.com to email the customer a "
                "confirmation link. For Bronze, Silver or Gold, jidoseal_start_checkout returns a "
                "Stripe link for the customer to pay. Both only ever with the customer's explicit "
                "go-ahead, passed as confirm: true. Two more free, local, read-only tools: call jidoseal_trust on a "
                "document before relying on it (stale / unverified / ok, from its OKF v0.2 "
                "trust and lifecycle fields), and jidoseal_changes after editing notes in a git "
                "repository, to list what changed and which verified documents the edit left "
                "unconfirmed."
            ),
        })

    if method == "ping":
        return _result(msg_id, {})

    if method == "tools/list":
        return _result(msg_id, {"tools": TOOLS})

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        handler = HANDLERS.get(name)
        if handler is None:
            return _error(msg_id, INVALID_PARAMS, f"unknown tool: {name!r}")
        if not isinstance(args, dict):
            return _error(msg_id, INVALID_PARAMS, "`arguments` must be an object")
        try:
            return _result(msg_id, _tool_result(handler(args)))
        except ToolError as e:
            return _result(msg_id, _tool_result({"error": str(e)}, is_error=True))
        except Exception as e:  # a real defect: report it AS a tool failure, never silently
            return _result(msg_id, _tool_result(
                {"error": f"{type(e).__name__}: {e}"}, is_error=True))

    return _error(msg_id, METHOD_NOT_FOUND, f"method not found: {method!r}")


def serve(stdin, stdout) -> None:
    """Newline-delimited JSON-RPC over the given binary streams — MCP's stdio framing."""
    for raw in stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            _write(stdout, _error(None, PARSE_ERROR, "invalid JSON"))
            continue
        messages = msg if isinstance(msg, list) else [msg]
        for one in messages:
            if not isinstance(one, dict):
                _write(stdout, _error(None, INVALID_PARAMS, "message must be an object"))
                continue
            try:
                response = handle_message(one)
            except Exception as e:  # never let one bad message end the session
                response = _error(one.get("id"), INTERNAL_ERROR, f"{type(e).__name__}: {e}")
            if response is not None:
                _write(stdout, response)


def _write(stdout, payload: Dict[str, Any]) -> None:
    stdout.write((json.dumps(payload) + "\n").encode("utf-8"))
    stdout.flush()


def main() -> None:
    # Take the real stdout for the wire, then point sys.stdout at stderr so that nothing —
    # not this module, not the engine, not a stray debug print — can write to the JSON-RPC
    # stream by accident. See this file's header.
    wire_out = sys.stdout.buffer
    sys.stdout = sys.stderr
    print(f"{SERVER_NAME} MCP server {SERVER_VERSION} — stdio. {EGRESS_LINE}", file=sys.stderr)
    serve(sys.stdin.buffer, wire_out)


if __name__ == "__main__":
    main()
