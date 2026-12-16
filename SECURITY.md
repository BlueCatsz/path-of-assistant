# Security Policy

## Supported Versions

Security fixes are applied to the latest release and the `main` branch.

| Version | Supported |
| ------- | --------- |
| `main` / `v1.1.x` | Yes |
| `< v1.1.0` | No |

## Scope & Safety Model

Path of Assistant is designed to run **locally** (`127.0.0.1`) on the user's machine:

- It does **not** hook into the Path of Exile 2 client, modify game files, or read game memory.
- It invokes the local AI CLI configured by the user (`CLI_PROVIDER`) or serves deterministic PoE 2 tools locally over MCP `stdio`.
- Do **not** expose the local FastAPI server directly to the public internet without authentication and reverse-proxy hardening.

## Reporting a Vulnerability

If you discover a security vulnerability (such as command injection in a CLI adapter, path traversal in PoB2 XML loading, unsafe deserialization, or XSS in the web UI):

1. **Please do not open a public GitHub issue.**
2. Use GitHub's private vulnerability reporting on this repository:  
   **Security tab → Advisories → Report a vulnerability** (`https://github.com/ariftahab/path-of-assistant/security/advisories/new`).
3. Include:
   - Affected file(s) or endpoint(s)
   - Steps to reproduce or proof of concept
   - Expected impact and any suggested remediation

We aim to acknowledge reports within **72 hours** and release a fix as quickly as possible.
