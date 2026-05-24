# database_sync.py
import sqlite3
from contextlib import contextmanager

DB_PATH = "computer_use.db"

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS weather_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                city TEXT NOT NULL,
                weather_data TEXT NOT NULL,
                summary TEXT NOT NULL,
                screenshot TEXT,
                created_at TEXT NOT NULL
            )
        """)

def create_session(session_id: str, created_at: str):
    with get_db() as conn:
        conn.execute("INSERT INTO sessions (id, created_at) VALUES (?, ?)", (session_id, created_at))

def save_message(session_id: str, role: str, content: str, timestamp: str):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO messages (session_id, role, content, timestamp) VALUES (?, ?, ?, ?)",
            (session_id, role, content, timestamp)
        )

def get_session_messages(session_id: str):
    with get_db() as conn:
        return conn.execute(
            "SELECT role, content, timestamp FROM messages WHERE session_id = ? ORDER BY id",
            (session_id,)
        ).fetchall()

def save_weather_history(session_id: str, city: str, weather_data: str, summary: str, screenshot: str, created_at: str):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO weather_history (session_id, city, weather_data, summary, screenshot, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, city, weather_data, summary, screenshot, created_at)
        )

def get_all_sessions():
    """获取所有会话，按创建时间倒序排列"""
    with get_db() as conn:
        return conn.execute(
            "SELECT id, created_at FROM sessions ORDER BY created_at DESC"
        ).fetchall()

def get_session_info(session_id: str):
    """获取单个会话信息"""
    with get_db() as conn:
        return conn.execute(
            "SELECT id, created_at FROM sessions WHERE id = ?",
            (session_id,)
        ).fetchone()

def delete_session(session_id: str):
    """删除会话及其所有消息"""
    with get_db() as conn:
        conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM weather_history WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))