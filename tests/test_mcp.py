"""MCP stdio server (newline-delimited JSON-RPC 2.0)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from virasta import mcp
from virasta.version import __version__


def test_handshake_and_tools_list():
    init = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2024-11-05"}})
    assert init["result"]["serverInfo"] == {"name": "virasta", "version": __version__}
    assert init["result"]["capabilities"]["tools"]
    assert mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"] == {}
    listed = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    names = {t["name"] for t in listed["result"]["tools"]}
    assert {"guide", "build", "read_docx", "docx_outline", "docx_edit", "pdf_info",
            "pdf_extract", "pdf_search", "doctor", "fonts", "verify",
            "new_project", "docx_comments", "docx_accept", "docx_reject",
            "docx_compare", "pdf_forms", "pdf_fill"} <= names
    for tool in listed["result"]["tools"]:
        assert tool["inputSchema"]["type"] == "object"
    missing = mcp.handle({"jsonrpc": "2.0", "id": 4, "method": "nope"})
    assert missing["error"]["code"] == -32601


def test_guide_and_validation_tools(tmp_path):
    brief = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": "guide", "arguments": {"brief": True}}})
    assert "## Rules" in brief["result"]["content"][0]["text"]
    assert brief["result"]["isError"] is False

    bad = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                      "params": {"name": "build", "arguments": {"content": "# x"}}})
    assert bad["result"]["isError"] is True
    assert "'out' is required" in bad["result"]["content"][0]["text"]

    unknown = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                          "params": {"name": "nope", "arguments": {}}})
    assert unknown["result"]["isError"] is True


def test_build_outline_and_search_through_mcp(tmp_path):
    out_docx = tmp_path / "mcp.docx"
    out_pdf = tmp_path / "mcp.pdf"
    content = "# گزارش\n\nمتن آزمایشی English needle.\n"
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "build", "arguments": {
                "content": content, "format": "md",
                "out": [str(out_docx), str(out_pdf)], "engine": "lite"}}}
    response = mcp.handle(call, cwd=tmp_path)
    result = json.loads(response["result"]["content"][0]["text"])
    assert response["result"]["isError"] is False
    assert result["ok"] and result["engine"] == "lite"
    assert out_docx.exists() and out_pdf.exists()
    assert not list(tmp_path.glob(".virasta-mcp-*")), "temp files were not cleaned"

    outline = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": "docx_outline",
                                     "arguments": {"input": str(out_docx)}}},
                         cwd=tmp_path)
    data = json.loads(outline["result"]["content"][0]["text"])
    assert data["ok"] and data["items"][0]["text"] == "گزارش"

    search = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                         "params": {"name": "pdf_search",
                                    "arguments": {"input": str(out_pdf),
                                                  "text": "needle"}}},
                        cwd=tmp_path)
    data = json.loads(search["result"]["content"][0]["text"])
    assert data["ok"] and data["count"] == 1


def test_new_project_and_verify_through_mcp(tmp_path):
    created = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": "new_project", "arguments": {
                              "template": "letter",
                              "out": str(tmp_path / "letter")}}}, cwd=tmp_path)
    data = json.loads(created["result"]["content"][0]["text"])
    assert created["result"]["isError"] is False
    assert data["ok"] and (tmp_path / "letter" / "letter.md").exists()

    verified = mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                           "params": {"name": "verify", "arguments": {
                               "input": str(tmp_path / "letter" / "letter.md"),
                               "engine": "lite"}}}, cwd=tmp_path)
    check = json.loads(verified["result"]["content"][0]["text"])
    assert verified["result"]["isError"] is False
    assert check["ok"] and check["errors"] == 0


def test_stdio_transport():
    root = Path(__file__).resolve().parent.parent
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05"}}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        "",
    ]
    proc = subprocess.run([sys.executable, "-m", "virasta", "mcp"],
                          cwd=root, input="\n".join(lines), capture_output=True,
                          text=True, encoding="utf-8", timeout=60)
    assert proc.returncode == 0
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(responses) == 2
    assert responses[0]["result"]["serverInfo"]["name"] == "virasta"
    assert any(t["name"] == "build" for t in responses[1]["result"]["tools"])
