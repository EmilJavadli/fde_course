# 1. Start from a small official Python image (Linux, not Windows)
FROM python:3.15-slim

# 2. Copy the uv binary from its official image (pin a version in real projects)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# 3. All following commands run inside /app in the image
WORKDIR /app

# 4. Faster startup, reliable copying, logs printed immediately
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# 5. Dependencies FIRST (cached layer) - only re-runs if these files change
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 6. Your code SECOND - changes often, so it comes after the slow step
COPY README.md ./README.md
COPY src ./src
RUN uv sync --frozen --no-dev

# 7. Don't run as root (security basics; cloud platforms may require it)
RUN useradd --create-home appuser
USER appuser

# 8. Use the venv's Python and tools without "activate"
ENV PATH="/app/.venv/bin:$PATH"

# 9. Document the port, then start the server
EXPOSE 8000
CMD ["uvicorn", "mje_patterns.api:app", "--host", "0.0.0.0", "--port", "8000"]