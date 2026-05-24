import sqlite3

conn = sqlite3.connect("computer_use.db")
cursor = conn.execute("SELECT session_id, role, content, timestamp FROM messages")
for row in cursor:
    print(f"会话: {row[0]}")
    print(f"角色: {row[1]}")
    print(f"内容: {row[2]}")
    print(f"时间: {row[3]}")
    print("-" * 50)
conn.close()