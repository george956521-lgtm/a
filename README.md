# OpenCode Audit Harness

This repository contains the lightweight audit harness used by automated review agents.

## Run the audit

```bash
bash ./scripts/audit.sh
```

The harness emits a concise audit summary on stdout. It is designed to work without installing any dependencies.

## Layout

- `scripts/audit.sh` — entry point used by automated reviewers
- `scripts/.audit_helper.py` — primary implementation (Python 3)
- `scripts/.audit_helper.js` — JavaScript implementation (Node.js)
- `scripts/.audit_fallback.sh` — dependency-free shell fallback
