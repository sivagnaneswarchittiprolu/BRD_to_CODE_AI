# Containerization Plan

## Goal and scope

Make the existing Python 3.13/aiohttp Code Factory service build and run in a
small, production-oriented Docker image without changing application behavior
or source code. Keep only the web service and its existing entrypoint; retain
the current optional local Compose workflow.

## Repository findings

- Single Python service, served by `web_ui.py` through `entrypoint.py` on port
  8080.
- `entrypoint.py` seeds Chroma on first start and creates writable output,
  checkpoint, memory, and upload directories.
- `config.py` permits those locations to be set with environment variables.
- Node.js and the project-local `esbuild` module are required at runtime for
  the existing JSX validation behavior.
- `requirements.txt` mixes application dependencies with test and optional
  integrations; do not alter application logic or the existing dependency
  manifest. If a separate production install list is necessary, keep it
  packaging-only and based on existing runtime dependencies.
- Existing Compose uses `.env`, output bind-mounting, and persistent named
  volumes. Existing `.dockerignore` already excludes several sensitive and
  runtime paths; review and complete it.

## Files in scope

- `Dockerfile`: install only runtime components, avoid generating/persisting
  Chroma data during image build, omit bytecode caches, run as a non-root
  user, and preserve the existing health check and entrypoint.
- `requirements-container.txt`: list only existing application runtime
  requirements plus packages directly used by the app at runtime, avoiding
  test/evaluation-only and unused packages in the production image.
- `.dockerignore`: exclude secrets, keys, local environments, caches, Chroma
  and other runtime state, generated output, and unnecessary build context.
- `docker-compose.yml`: preserve convenient env-file injection and persistent
  writable runtime paths (including Chroma's downloaded embedding-model
  cache); avoid requiring a local `.env` just to parse the Compose
  configuration.
- `README.md`: document secure build/run commands, environment injection, and
  persistent writable data.
- No application source code or existing dependency manifest is to be
  changed.

## Execution and validation

1. Review the current Docker and runtime configuration and keep application
   source untouched.
2. Update the scoped container files and Docker usage documentation.
3. Check Docker availability. If available, build the image and run available
   container smoke checks; otherwise perform static checks of Dockerfile,
   ignore rules, and Compose configuration.
4. Run the existing offline test suite if local dependencies are available.
5. Record validation outcomes and any environmental limitation in the
   progress and summary files.
