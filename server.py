#!/usr/bin/env python3
"""MCP server for a decomp.me instance — fetch, compile, and iterate on decompilation scratches.

Run with `python3 server.py` or via `uv run server.py`.

Environment:
  DECOMP_BASE_URL — instance URL (default: https://decomp.retrodecomps.nl);
                    the API is served under <base>/api
"""

import json
import os
import re
import urllib.request
import urllib.error
from typing import Any

from mcp.server.mcpserver import MCPServer

BASE_URL = os.environ.get("DECOMP_BASE_URL", "https://decomp.retrodecomps.nl").rstrip("/")
API_BASE = f"{BASE_URL}/api"

mcp = MCPServer("decomp")


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def _request(method: str, path: str, data: dict | None = None, params: dict | None = None) -> Any:
    url = f"{API_BASE}{path}"
    if params:
        qs = "&".join(f"{k}={urllib.request.quote(str(v))}" for k, v in params.items() if v is not None)
        if qs:
            url = f"{url}?{qs}"

    headers = {"Accept": "application/json"}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        error_body = e.read().decode() if e.fp else ""
        raise RuntimeError(f"HTTP {e.code} {e.reason}: {error_body[:500]}") from e


def _extract_slug(url_or_slug: str) -> str:
    """Extract slug from a scratch URL or return the slug if already provided."""
    if url_or_slug.startswith("http"):
        match = re.search(r"/scratch/([A-Za-z0-9]+)", url_or_slug)
        if match:
            return match.group(1)
    return url_or_slug


def _format_diff(diff_output: dict) -> str:
    """Format assembly diff output for display."""
    current_score = diff_output.get("current_score", 0)
    max_score = diff_output.get("max_score", 0)

    lines = [f"## Compilation Result\n"]
    lines.append(f"**Score:** {current_score} / {max_score}")

    if current_score == 0:
        lines.append("✅ **PERFECT MATCH!**")
    elif max_score > 0:
        pct = (max_score - current_score) / max_score * 100
        lines.append(f"**Match:** {pct:.1f}%")

    # asm-differ's marks for a difference: diff_change/diff_add/diff_remove for a changed, inserted
    # or deleted instruction, and register/immediate/stack for an operand that differs. "rotation"
    # only colours branch arrows and register names, so it is not a difference.
    operand_marks = {"register", "immediate", "stack"}

    def _marked(cell: dict) -> bool:
        text = cell.get("text")
        if not isinstance(text, list):
            return False
        for p in text:
            fmt = str(p.get("format", ""))
            if fmt.startswith("diff_") or fmt in operand_marks:
                return True
        return False

    def _text(cell: dict) -> str:
        text = cell.get("text")
        if isinstance(text, list):
            return "".join(p.get("text", "") for p in text)
        return str(text or "")

    def _differs(row: dict) -> bool:
        base, current = row.get("base", {}), row.get("current", {})
        if _marked(base) or _marked(current):
            return True
        # an instruction on one side only
        return bool(_text(base).strip()) != bool(_text(current).strip())

    # A row differs when the differ marked part of it; rows that only shift address (the target
    # compiled at another offset) carry no marks and are left out.
    rows = [r for r in diff_output.get("rows", []) if _differs(r)]
    lines.append(f"**Differing rows:** {len(rows)}")
    if rows:
        lines.append("\n### Assembly Diff\n```diff")
        for row in rows[:80]:
            base = row.get("base", {})
            current = row.get("current", {})

            base_text = "".join(p.get("text", "") for p in base.get("text", [])) if isinstance(base.get("text"), list) else str(base.get("text", ""))
            current_text = "".join(p.get("text", "") for p in current.get("text", [])) if isinstance(current.get("text"), list) else str(current.get("text", ""))

            if base_text and not current_text.strip():
                lines.append(f"- {base_text}")
            elif not base_text.strip() and current_text:
                lines.append(f"+ {current_text}")
            elif base_text != current_text:
                if base_text.strip():
                    lines.append(f"- {base_text}")
                if current_text.strip():
                    lines.append(f"+ {current_text}")

        if len(rows) > 80:
            lines.append(f"... ({len(rows) - 80} more rows)")
        lines.append("```")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------

@mcp.tool()
def get_scratch(url_or_slug: str) -> str:
    """Fetch a scratch by URL or slug.

    Args:
        url_or_slug: Scratch URL (e.g. https://decomp.retrodecomps.nl/scratch/Jwtky) or slug (Jwtky)

    Returns:
        Scratch metadata, source code, compiler settings, and context.
    """
    slug = _extract_slug(url_or_slug)
    scratch = _request("GET", f"/scratch/{slug}")

    lines = [
        f"# {scratch.get('name', 'Unnamed')} ({slug})",
        f"**Platform:** {scratch.get('platform', '?')}",
        f"**Compiler:** {scratch.get('compiler', '?')}",
        f"**Score:** {scratch.get('score', 0)} / {scratch.get('max_score', 0)}",
    ]
    if scratch.get("description"):
        lines.append(f"**Description:** {scratch['description']}")

    lines.append(f"\n**Compiler flags:**\n```\n{scratch.get('compiler_flags', '')}\n```")
    lines.append(f"\n**Source:**\n```c\n{scratch.get('source_code', '')}\n```")

    return "\n".join(lines)


@mcp.tool()
def compile_scratch(url_or_slug: str, source_code: str | None = None) -> str:
    """Compile source code for a scratch and get assembly diff with match score.

    Args:
        url_or_slug: Scratch URL or slug
        source_code: Optional modified source to compile. If not provided, compiles the scratch's current source.

    Returns:
        Match score and assembly diff.
    """
    slug = _extract_slug(url_or_slug)
    scratch = _request("GET", f"/scratch/{slug}")

    payload: dict[str, Any] = {
        "compiler": scratch["compiler"],
        "compiler_flags": scratch.get("compiler_flags", ""),
        "diff_flags": scratch.get("diff_flags", []),
        "diff_label": scratch.get("diff_label", ""),
        "libraries": scratch.get("libraries", []),
        "source_code": source_code if source_code is not None else scratch.get("source_code", ""),
        "include_objects": False,
    }

    result = _request("POST", f"/scratch/{slug}/compile", payload)

    if not result.get("success", True):
        output = result.get("compiler_output", "Unknown compilation error")
        return f"❌ **Compilation failed**\n\n```\n{output}\n```"

    return _format_diff(result.get("diff_output", {}))


@mcp.tool()
def search(query: str, limit: int = 10) -> str:
    """Search for scratches and presets.

    Args:
        query: Search query (min 3 chars)
        limit: Max results (default 10)

    Returns:
        List of matching scratches and presets.
    """
    results = _request("GET", "/search", params={"search": query, "page_size": min(limit * 3, 50)})

    scratches = [r["item"] for r in results if r.get("type") == "scratch"]
    presets = [r["item"] for r in results if r.get("type") == "preset"]

    lines = []
    if presets:
        lines.append(f"## Presets ({len(presets)})")
        for p in presets[:limit]:
            lines.append(f"- **{p.get('name', '?')}** (id: {p.get('id', '?')}) — platform: {p.get('platform', '?')}")

    if scratches:
        lines.append(f"\n## Scratches ({len(scratches)})")
        for s in scratches[:limit]:
            slug = s.get("slug", "?")
            score = s.get("score", 0)
            max_score = s.get("max_score", 1)
            pct = (max_score - score) / max_score * 100 if max_score > 0 else 0
            lines.append(f"- **{s.get('name', '?')}** ({slug}) — {pct:.0f}% match, {s.get('platform', '?')}")

    return "\n".join(lines) if lines else "No results found."


@mcp.tool()
def list_scratches(platform: str | None = None, search: str | None = None, limit: int = 20) -> str:
    """List scratches with optional filtering.

    Args:
        platform: Filter by platform (e.g., gc_wii, n64, ps2)
        search: Filter by name/diff_label
        limit: Max results (default 20)

    Returns:
        List of scratches.
    """
    params: dict[str, Any] = {"page_size": limit}
    if platform:
        params["platform"] = platform
    if search:
        params["search"] = search

    results = _request("GET", "/scratch", params=params)

    scratches = results.get("results", results) if isinstance(results, dict) else results

    lines = [f"## Scratches ({len(scratches)})"]
    for s in scratches[:limit]:
        slug = s.get("slug", "?")
        score = s.get("score", 0)
        max_score = s.get("max_score", 1)
        pct = (max_score - score) / max_score * 100 if max_score > 0 else 0
        lines.append(f"- **{s.get('name', '?')}** ({slug}) — {pct:.0f}% match, {s.get('platform', '?')}, {s.get('compiler', '?')}")

    return "\n".join(lines) if len(scratches) > 0 else "No scratches found."


@mcp.tool()
def search_context(url_or_slug: str, pattern: str, context_lines: int = 3) -> str:
    """Search scratch context (headers) for a regex pattern.

    Args:
        url_or_slug: Scratch URL or slug
        pattern: Regex pattern to search for
        context_lines: Lines of context around matches (default 3)

    Returns:
        Matching lines with context.
    """
    slug = _extract_slug(url_or_slug)
    scratch = _request("GET", f"/scratch/{slug}")
    context = scratch.get("context", "")

    if not context:
        return "No context available for this scratch."

    lines = context.splitlines()
    try:
        regex = re.compile(pattern, re.IGNORECASE)
    except re.error as e:
        return f"Invalid regex: {e}"

    matches = []
    for i, line in enumerate(lines):
        if regex.search(line):
            start = max(0, i - context_lines)
            end = min(len(lines), i + context_lines + 1)
            matches.append((i + 1, lines[start:end]))
            if len(matches) >= 15:
                break

    if not matches:
        return f"No matches for pattern: `{pattern}`"

    out = [f"## Context matches for `{pattern}`\n"]
    for line_num, block in matches:
        out.append(f"### Line {line_num}")
        for j, bline in enumerate(block):
            prefix = ">>>" if line_num - 1 - context_lines + j == line_num - 1 else "   "
            out.append(f"{prefix} {bline}")
        out.append("")

    return "\n".join(out)


def _compilers() -> dict[str, dict]:
    return _request("GET", "/compiler").get("compilers", {})


@mcp.tool()
def list_compilers() -> str:
    """List the compilers this instance offers, with their platforms.

    Returns:
        Compiler IDs grouped by platform.
    """
    by_platform: dict[str, list[str]] = {}
    for cid, info in _compilers().items():
        by_platform.setdefault(info.get("platform", "?"), []).append(cid)
    lines = []
    for platform, ids in sorted(by_platform.items()):
        lines.append(f"- **{platform}**: {', '.join(sorted(ids))}")
    return "\n".join(lines) if lines else "No compilers available."


@mcp.tool()
def create_scratch(name: str, target_asm: str, compiler: str, compiler_flags: str = "", context: str = "", source_code: str | None = None, diff_label: str | None = None, platform: str | None = None) -> str:
    """Create a new scratch.

    Args:
        name: Function name (e.g., music_jingle)
        target_asm: Target assembly, as a complete file for the platform's assembler. msdos uses
            JWasm (MASM syntax) with no prelude: give `.386p`, `.model flat`, `EXTRN` lines for every
            symbol referenced, `.code`, and the function as `name PROC NEAR` ... `name ENDP`, then `END`.
            win32 uses GNU as in Intel syntax.
        compiler: Compiler ID (see list_compilers), e.g. wcc9.5b or msvc6.4
        compiler_flags: Compiler flags, e.g. "-s -3r -oneatx" for Watcom
        context: Context/headers for compilation
        source_code: Initial source code
        diff_label: Symbol to diff (default: name). Watcom register-convention functions are `name_`.
        platform: Platform ID (default: the compiler's platform)

    Returns:
        New scratch slug, URL, initial score, and a claim link: the scratch has no owner until
        someone logged in to the instance opens that link. Always pass the claim link on to the user.
    """
    if platform is None:
        info = _compilers().get(compiler)
        if info is None:
            return f"❌ Unknown compiler `{compiler}`. Available:\n{list_compilers()}"
        platform = info["platform"]

    payload = {
        "name": name,
        "platform": platform,
        "target_asm": target_asm,
        "compiler": compiler,
        "compiler_flags": compiler_flags,
        "context": context,
        "diff_label": diff_label or name,
    }
    if source_code:
        payload["source_code"] = source_code

    try:
        result = _request("POST", "/scratch", payload)
    except RuntimeError as e:
        return f"❌ **Scratch not created**\n\n```\n{e}\n```"
    slug = result.get("slug", "?")
    score = result.get("score")
    max_score = result.get("max_score")

    lines = [f"✅ Created scratch **{name}**", f"Slug: `{slug}`", f"URL: {BASE_URL}/scratch/{slug}"]
    if score is not None and max_score:
        lines.append(f"Score: {score} / {max_score}")
    # The API call has no login session, so the scratch is created without an owner. Opening this
    # link in a browser that is logged in to the instance makes that account the owner.
    token = result.get("claim_token")
    if token:
        lines.append(f"Claim (open while logged in): {BASE_URL}/scratch/{slug}/claim?token={token}")
    return "\n".join(lines)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()