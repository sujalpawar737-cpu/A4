"""
AdaptTwin backend — application state and the twin's domain engine.

The whole system is deliberately dependency-light: SQLite (stdlib) + scikit-learn +
FastAPI. Nothing here needs a cloud account to run, so the project can be demonstrated
offline and then pointed at PostgreSQL/Supabase later by swapping `db.py`.
"""
