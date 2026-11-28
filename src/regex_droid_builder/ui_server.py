"""
Regex Droid Studio UI & REST API Server (design influenced by Material 3 tokens).
Zero third-party runtime dependencies.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

from regex_droid_builder.ast_engine import RegexASTParser, explain_regex, generate_test_samples
from regex_droid_builder.automaton_engine import (
    AutomatonBuilder,
    AutomatonGasMeter,
    to_mermaid_state_diagram,
)
from regex_droid_builder.catalog import PRESETS, get_preset, list_presets
from regex_droid_builder.codegen import generate_code_snippets
from regex_droid_builder.redos_detector import ReDoSAnalyzer

SERVER_START_TIME = time.time()

EMBEDDED_STUDIO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Regex Droid Studio | Visual AST Builder & ReDoS Analyzer</title>
  <style>
    :root {
      --g-blue: #1a73e8;
      --g-blue-dark: #1557b0;
      --g-blue-light: #e8f0fe;
      --g-green: #1e8e3e;
      --g-green-light: #e6f4ea;
      --g-red: #d93025;
      --g-red-light: #fce8e6;
      --surface: #ffffff;
      --surface-variant: #f8f9fa;
      --border: #dadce0;
      --text: #202124;
      --text-secondary: #5f6368;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: -apple-system, BlinkMacSystemFont, "Google Sans", "Segoe UI", Roboto, sans-serif; background: var(--surface-variant); color: var(--text); height: 100vh; display: flex; flex-direction: column; }
    header { background: var(--surface); border-bottom: 1px solid var(--border); padding: 0.75rem 1.5rem; display: flex; justify-content: space-between; align-items: center; }
    .brand { font-size: 1.15rem; font-weight: 600; color: var(--g-blue); display: flex; align-items: center; gap: 0.5rem; }
    .container { display: grid; grid-template-columns: 320px 1fr; flex: 1; overflow: hidden; }
    aside { background: var(--surface); border-right: 1px solid var(--border); padding: 1.25rem; overflow-y: auto; display: flex; flex-direction: column; gap: 1rem; }
    main { padding: 1.5rem; overflow-y: auto; display: flex; flex-direction: column; gap: 1.25rem; }
    .card { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 1.25rem; }
    .btn { background: var(--g-blue); color: white; border: none; padding: 0.5rem 1rem; border-radius: 6px; font-weight: 600; cursor: pointer; }
    input, textarea { width: 100%; padding: 0.5rem 0.75rem; border: 1px solid var(--border); border-radius: 6px; font-family: monospace; font-size: 0.95rem; }
  </style>
</head>
<body>
  <header>
    <div class="brand"><span>🤖</span> Regex Droid Studio</div>
  </header>
  <div class="container">
    <aside>
      <h3>Presets</h3>
      <select id="preset-sel" onchange="loadPreset(this.value)">
        <option value="email">Email Address</option>
        <option value="url">HTTP/HTTPS URL</option>
        <option value="ipv4">IPv4 Address</option>
        <option value="uuid_v4">UUID v4</option>
        <option value="semver">Semantic Version</option>
        <option value="hex_color">Hex Color Code</option>
      </select>
    </aside>
    <main>
      <div class="card">
        <h3>Regex Pattern</h3>
        <input type="text" id="pattern-input" value="^[\\w.+-]+@[\\w-]+\\.[a-zA-Z]{2,}$" oninput="runAnalysis()">
      </div>
      <div class="card" id="redos-box">
        <h3>Security Audit (ReDoS)</h3>
        <p id="redos-status">Loading...</p>
      </div>
      <div class="card">
        <h3>Test Strings (One per line)</h3>
        <textarea id="test-input" rows="4" oninput="runTest()">test@example.com
invalid-address</textarea>
        <div id="test-results" style="margin-top:0.75rem;"></div>
      </div>
    </main>
  </div>
  <script>
    async function runAnalysis() {
      const pattern = document.getElementById('pattern-input').value;
      const resp = await fetch('/api/redos', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pattern})
      });
      const data = await resp.json();
      document.getElementById('redos-status').innerText = `${data.severity}: ${data.description}`;
      runTest();
    }
    async function runTest() {
      const pattern = document.getElementById('pattern-input').value;
      const strings = document.getElementById('test-input').value.split('\\n').filter(Boolean);
      const resp = await fetch('/api/test', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pattern, test_strings: strings})
      });
      const data = await resp.json();
      const div = document.getElementById('test-results');
      div.innerHTML = data.results.map(r => `<div style="color:${r.is_match ? '#1e8e3e' : '#d93025'}; font-family:monospace; margin-bottom:4px;">${r.is_match ? '✓' : '✗'} ${r.input}</div>`).join('');
    }
    function loadPreset(key) {
      fetch('/api/presets').then(r => r.json()).then(data => {
        const p = data.presets.find(x => x.id === key);
        if (p) {
          document.getElementById('pattern-input').value = p.pattern;
          runAnalysis();
        }
      });
    }
    runAnalysis();
  </script>
</body>
</html>"""


def _safe_rel(raw: str) -> str:
    """Request path -> safe relative path inside a static dir; '' (index) if it
    tries to climb out with '..' or is absolute. Raw request paths are not normalised."""
    from urllib.parse import unquote
    rel = unquote(str(raw or "")).replace("\\", "/").lstrip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts) or ":" in (parts[0] if parts else ""):
        return ""
    return "/".join(parts)


def _is_local_origin(origin) -> bool:
    """True for no Origin (CLI/curl/same-origin GET) or a localhost origin."""
    if not origin:
        return True
    from urllib.parse import urlparse
    try:
        u = urlparse(origin)
    except Exception:
        return False
    return u.scheme in ("http", "https") and (u.hostname or "") in ("localhost", "127.0.0.1", "::1")


def _cors_origin(handler) -> str:
    """Echo the Origin only when it is local; never '*'."""
    origin = handler.headers.get("Origin", "")
    return origin if origin and _is_local_origin(origin) else "http://127.0.0.1"


_TRUSTED_HOSTS = ("127.0.0.1", "localhost", "::1")
_MAX_BODY_BYTES = 1_048_576  # 1 MiB cap on JSON request bodies.


class _BadRequest(Exception):
    """Malformed request (bad Content-Length or JSON body) → HTTP 400."""


class _BodyTooLarge(Exception):
    """Oversized request body → HTTP 413."""


def _is_trusted_host(value) -> bool:
    """True only for loopback Host headers (DNS-rebinding guard)."""
    if not value:
        return False
    host = str(value).split("@")[-1].split(",")[0].strip()
    if host.startswith("["):
        hostname = host[1:].split("]")[0]
    else:
        try:
            import ipaddress as _ip
            if _ip.ip_address(host).is_loopback:
                return True
        except ValueError:
            hostname = host.split(":")[0].strip().lower()
    return hostname in _TRUSTED_HOSTS


class RegexHTTPHandler(BaseHTTPRequestHandler):
    """HTTP Request Handler for Studio Web UI and REST API."""

    server_version = "RegexDroid"
    sys_version = ""

    def _deny_non_loopback_host(self) -> bool:
        """Reject DNS-rebinding style Host headers with 403. True when denied."""
        if not _is_trusted_host(self.headers.get("Host", "")):
            body = b'{"error": "Forbidden: non-loopback Host header"}'
            self.send_response(403)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return True
        return False

    def _send_security_headers(self) -> None:
        """Loopback-hardened security headers on every response.

        No X-Frame-Options on purpose: it cannot express an allowlist and
        SAMEORIGIN would break the first-party Studio embed on :3000. The
        CSP frame-ancestors allowlist below is the enforced policy.
        NOTE: script/style 'unsafe-inline' covers this page's own first-party
        preset catalog + init scripts + presentational attributes (audited: no
        eval, no remote code, no external fetches — all scripts same-origin).
        Google Fonts allowlisted for the Google Sans / Roboto Mono / Roboto
        webfonts.
        """
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "img-src 'self' data: blob:; "
            "font-src 'self' data: https://fonts.gstatic.com; "
            "connect-src 'self' http://127.0.0.1:* http://localhost:*; "
            "frame-ancestors 'self' http://127.0.0.1:3000 http://localhost:3000 http://127.0.0.1:* http://localhost:*; "
            "base-uri 'self'; "
            "object-src 'none'"
        )

    def end_headers(self) -> None:
        self._send_security_headers()
        super().end_headers()

    def _read_json_body(self) -> Dict[str, Any]:
        """Read and parse incoming JSON request body (1 MiB cap; errors raise)."""
        raw_len = (self.headers.get("Content-Length", "0") or "0").split(",")[0].strip()
        try:
            content_len = int(raw_len) if raw_len else 0
        except ValueError:
            raise _BadRequest("Invalid Content-Length")
        if content_len < 0:
            raise _BadRequest("Invalid Content-Length")
        if content_len > _MAX_BODY_BYTES:
            raise _BodyTooLarge("Payload Too Large")
        if content_len == 0:
            return {}
        raw = self.rfile.read(content_len).decode("utf-8", errors="replace")
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as e:
            raise _BadRequest(f"Invalid JSON payload: {e}")
        return data if isinstance(data, dict) else {}

    def _set_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", _cors_origin(self))
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._set_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        if self._deny_non_loopback_host():
            return
        self.send_response(204)
        self._set_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        if self._deny_non_loopback_host():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path in ("/health", "/api/health"):
            self._send_json({
                "status": "ok",
                "service": "regex-droid-builder",
                "uptime_seconds": round(time.time() - SERVER_START_TIME, 2),
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            })
            return

        elif path == "/api/presets":
            self._send_json({"presets": list_presets()})
            return

        elif path == "/api/diagnostics":
            self._send_json({
                "service": "regex-droid-builder",
                "presets_catalog_size": len(PRESETS),
                "status": "HEALTHY"
            })
            return

        # Serve UI & Static Assets from public/
        public_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "public"))
        rel_path = _safe_rel(path)
        if not rel_path or rel_path in ("index.html", "studio"):
            rel_path = "index.html"
        target_file = os.path.abspath(os.path.join(public_dir, rel_path))

        if target_file.startswith(public_dir) and os.path.isfile(target_file):
            content_type = "text/html; charset=utf-8"
            if rel_path.endswith(".css"):
                content_type = "text/css; charset=utf-8"
            elif rel_path.endswith(".js"):
                content_type = "application/javascript; charset=utf-8"
            elif rel_path.endswith(".png"):
                content_type = "image/png"
            elif rel_path.endswith(".svg"):
                content_type = "image/svg+xml"
            elif rel_path.endswith(".json"):
                content_type = "application/json"

            with open(target_file, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self._set_cors_headers()
            self.end_headers()
            self.wfile.write(content)
            return

        # Embedded UI fallback
        body = EMBEDDED_STUDIO_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._set_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if self._deny_non_loopback_host():
            return
        if not _is_local_origin(self.headers.get("Origin")):

            self.send_error(403, "Cross-origin request blocked")

            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()
        except _BodyTooLarge as e:
            self._send_json({"error": str(e)}, status=413)
            return
        except _BadRequest as e:
            self._send_json({"error": str(e)}, status=400)
            return

        pattern = body.get("pattern", "")
        flags = body.get("flags", "")

        if path == "/api/explain":
            parser = RegexASTParser(pattern, flags)
            ast = parser.parse()
            breakdown = explain_regex(pattern, flags)
            self._send_json({
                "pattern": pattern,
                "ast": ast.to_dict(),
                "explanation_steps": breakdown
            })
            return

        elif path == "/api/redos":
            analyzer = ReDoSAnalyzer()
            report = analyzer.analyze(pattern, flags)
            self._send_json(report.to_dict())
            return

        elif path == "/api/test":
            test_strings = body.get("test_strings", [])
            re_flags = 0
            if "i" in flags:
                re_flags |= re.IGNORECASE
            if "m" in flags:
                re_flags |= re.MULTILINE
            if "s" in flags:
                re_flags |= re.DOTALL

            try:
                compiled = re.compile(pattern, re_flags)
            except re.error as e:
                self._send_json({"error": f"Invalid regex: {str(e)}"}, status=400)
                return

            results = []
            for s in test_strings:
                m = compiled.search(s)
                if m:
                    results.append({
                        "input": s,
                        "is_match": True,
                        "span": m.span(),
                        "matched_text": m.group(0),
                        "groups": m.groups()
                    })
                else:
                    results.append({
                        "input": s,
                        "is_match": False,
                        "span": None,
                        "matched_text": None,
                        "groups": []
                    })

            self._send_json({
                "pattern": pattern,
                "total_tested": len(test_strings),
                "matches_count": sum(1 for r in results if r["is_match"]),
                "results": results
            })
            return

        elif path == "/api/samples":
            count = int(body.get("count", 4))
            samples = generate_test_samples(pattern, flags, count=count)
            self._send_json({
                "pattern": pattern,
                "flags": flags,
                "matching": samples.get("matching", []),
                "non_matching": samples.get("non_matching", [])
            })
            return

        elif path == "/api/codegen":
            snippets = generate_code_snippets(pattern, flags)
            self._send_json({
                "pattern": pattern,
                "flags": flags,
                "snippets": snippets
            })
            return

        elif path == "/api/automaton":
            builder = AutomatonBuilder()
            nfa = builder.build_nfa(pattern)
            dfa = builder.convert_to_dfa(nfa)
            mermaid_nfa = to_mermaid_state_diagram(nfa)
            mermaid_dfa = to_mermaid_state_diagram(dfa)
            self._send_json({
                "pattern": pattern,
                "nfa_states_count": nfa.total_states,
                "dfa_states_count": dfa.total_states,
                "state_explosion_ratio": dfa.state_explosion_ratio,
                "is_state_explosion": dfa.is_state_explosion,
                "mermaid_nfa": mermaid_nfa,
                "mermaid_dfa": mermaid_dfa,
            })
            return

        elif path == "/api/gas-meter":
            input_text = body.get("input_text", "")
            max_gas = int(body.get("max_gas", 50000))
            meter = AutomatonGasMeter(max_gas=max_gas)
            res = meter.trace_execution(pattern, input_text)
            self._send_json(res.to_dict())
            return

        elif path == "/api/compare":
            from regex_droid_builder.formal_verifier import compare_regex_patterns
            pattern_a = body.get("pattern_a", "")
            pattern_b = body.get("pattern_b", "")
            max_depth = int(body.get("max_depth", 25))
            comp_res = compare_regex_patterns(pattern_a, pattern_b, max_depth=max_depth)
            self._send_json(comp_res.to_dict())
            return

        elif path == "/api/transpile":
            from regex_droid_builder.dialect_transpiler import transpile_regex
            src_dialect = body.get("source_dialect", "python")
            tgt_dialect = body.get("target_dialect", "javascript")
            trans_res = transpile_regex(pattern, source_dialect=src_dialect, target_dialect=tgt_dialect)
            self._send_json(trans_res.to_dict())
            return

        elif path == "/api/minimize":
            from regex_droid_builder.formal_verifier import minimize_dfa
            builder = AutomatonBuilder()
            nfa = builder.build_nfa(pattern)
            dfa_raw = builder.convert_to_dfa(nfa)
            dfa_min = minimize_dfa(dfa_raw)
            self._send_json({
                "pattern": pattern,
                "original_dfa_states": dfa_raw.total_states,
                "minimized_dfa_states": dfa_min.total_states,
                "states_saved": dfa_raw.total_states - dfa_min.total_states,
                "mermaid_minimized_dfa": to_mermaid_state_diagram(dfa_min),
            })
            return

        self._send_json({"error": f"Endpoint not found: {path}"}, status=404)

    def log_message(self, format: str, *args: Any) -> None:
        pass


def run_ui_server(host: str = "127.0.0.1", port: int = 8101) -> ThreadingHTTPServer:
    """Launch UI HTTP Server."""
    server = ThreadingHTTPServer((host, port), RegexHTTPHandler)
    return server
