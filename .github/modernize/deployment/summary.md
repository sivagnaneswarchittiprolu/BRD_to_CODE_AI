# Docker Containerization Summary

## Changes

- Replaced the Dockerfile with a Python 3.13 slim runtime and a separate Node
  dependency stage for the existing esbuild JSX check.
- Added `requirements-container.txt` to omit test/evaluation-only and unused
  packages while retaining runtime integrations and the judge's Ruff check.
- Added a non-root UID 10001, health check, and writable paths for application
  output, databases, uploads, and Chroma's model cache.
- Expanded `.dockerignore` to exclude environment files, key/certificate
  files, local environments, caches, databases, outputs, tests, and docs.
- Updated Compose with optional runtime `.env` injection and persistent
  volumes. Updated the README with build/run, storage, permissions, and
  first-start guidance.
- No application source code or `requirements.txt` changes were made.

## Verification

- Docker image built successfully from a temporary local build context.
  Building directly from the OneDrive workspace failed with Docker Desktop
  `invalid file request web/app.js`; README documents making the files
  available offline or building from a non-synced copy.
- Compose configuration validated successfully.
- Python runtime imports and Node/esbuild check passed.
- Container web smoke test returned HTTP 200; container ran as UID 10001 and
  the health check became healthy.
- Image hygiene check confirmed no `.env`, tests, generated output, Chroma
  database, or runtime cache content is baked into the image.
- Offline tests: 85 passed, 2 opt-in live-LLM tests skipped.
- Final image size: approximately 1.05 GB.

## Limitations

- A cold Chroma seed began downloading its default 79 MiB embedding model but
  did not finish during the smoke-test window. The model cache is writable and
  persisted in a named volume; allow extra time and network access on the
  initial startup.
- The workspace is not a Git repository, so no branch or commit could be
  created.
