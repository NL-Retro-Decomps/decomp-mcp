# decomp.me MCP Server

MCP server for a [decomp.me](https://github.com/decompme/decomp.me) instance — fetch, compile, and
iterate on decompilation scratches. Defaults to the self-hosted instance at
https://decomp.retrodecomps.nl.

## Tools

- `get_scratch` — Fetch scratch metadata, source, and context
- `compile_scratch` — Compile source and get assembly diff with match score
- `search` — Search scratches and presets by query
- `list_scratches` — List scratches with optional platform/search filters
- `search_context` — Search scratch context (headers) for regex patterns
- `list_compilers` — List the instance's compilers by platform
- `create_scratch` — Create a new scratch for a function (platform taken from the compiler; msdos
  targets are a complete JWasm file: `.386p`, `.model flat`, `EXTRN`s, `.code`, `PROC`/`ENDP`, `END`)

## Setup

```bash
# Install dependencies
uv venv
uv pip install -e .

# Register with pi
pi mcp add decomp -- .venv/bin/python server.py
```

## Environment

- `DECOMP_BASE_URL` — instance URL (default: `https://decomp.retrodecomps.nl`); the API is at `<base>/api`.

No cookies or browser headers are needed: the instance is not behind Cloudflare.

## Usage

Once registered with pi, use naturally:

```
Get scratch https://decomp.retrodecomps.nl/scratch/Jwtky
Compile scratch Jwtky with this modified code: ...
Search for init functions
Create a new scratch for fn_80123456 with this assembly: ...
```
