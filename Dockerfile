# Stage 1: Build the React (Vite) frontend into static HTML/CSS/JS
FROM node:22-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Build the Python FastAPI + Google ADK runtime serving both API and built React UI
FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

# Install Python package and dependencies defined in pyproject.toml
COPY pyproject.toml README.md* ./
COPY src/ ./src/
COPY data/ ./data/
COPY runbooks/ ./runbooks/
RUN pip install --no-cache-dir .

# Copy compiled React production bundle from Stage 1 so FastAPI serves "/" directly
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

EXPOSE 8000

# Run FastAPI via uvicorn on Cloud Run / Docker $PORT (default 8000)
CMD ["sh", "-c", "uvicorn tracepilot.api:app --host 0.0.0.0 --port ${PORT:-8000}"]
