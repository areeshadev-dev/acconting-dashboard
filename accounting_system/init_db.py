"""Initialize the local SQLite accounting database and default chart of accounts."""
from app import init_db, DB_PATH
init_db()
print(f"Database ready: {DB_PATH}")
