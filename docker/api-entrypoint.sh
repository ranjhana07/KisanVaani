#!/bin/sh
# API image entrypoint. On Cloud Run the vector index lives in a bucket mounted at CHROMA_SEED_DIR,
# but Chroma keeps it in SQLite, which needs a real local disk; so copy it to CHROMA_DIR first.
# In docker compose CHROMA_SEED_DIR is unset and the index volume is used directly.
set -e
if [ -n "${CHROMA_SEED_DIR:-}" ] && [ -d "${CHROMA_SEED_DIR}" ]; then
  mkdir -p "${CHROMA_DIR:?set CHROMA_DIR}"
  cp -r "${CHROMA_SEED_DIR}/." "${CHROMA_DIR}/"
fi
exec "$@"
