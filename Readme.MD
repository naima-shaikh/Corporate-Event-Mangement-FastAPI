# Acme Corp Corporate Event Management API

Backend REST API built with **FastAPI**, **PostgreSQL**, **SQLAlchemy 2.0 (Async)**, **Pydantic v2**, and **JWT**.

## Setup & Installation 

1. **Clone the repository and create a virtual environment:**
   ```bash
   git clone <your-repo-url>
   cd acme-event-management-api
   python -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables:**
   ```bash
   export DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/acme_events_db"
   export JWT_SECRET_KEY="$(openssl rand -hex 32)"
   ```

4. **Run the server:**
   ```bash
   uvicorn main:app --reload
   ```
   Open interactive Swagger docs at `http://127.0.0.1:8000/docs`.

## Running Tests

```bash
pytest -v
```