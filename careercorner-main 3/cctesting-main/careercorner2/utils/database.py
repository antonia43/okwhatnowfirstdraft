import json
from utils.db import connect, IntegrityError


class DatabaseReadError(RuntimeError):
    """Saved data could not be read. It is raised, not turned into "nothing saved": an empty answer would be
    wrong for the student, and saving on top of it would wipe what is stored."""

    def __init__(self, what, cause):
        print(f"Error loading {what}: {cause}")
        super().__init__(f"Could not read the saved {what} just now. Please try again in a moment.")


def init_database():
    conn = connect()
    c = conn.cursor()

    # users table
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            remember_token TEXT
        )
    """)

    # saved_universities table
    c.execute("""
        CREATE TABLE IF NOT EXISTS saved_universities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            institution_name TEXT NOT NULL,
            program_name TEXT NOT NULL,
            location TEXT,
            type TEXT,
            grade_required TEXT,
            duration TEXT,
            acceptance_rate TEXT,
            data TEXT NOT NULL,
            saved_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, institution_name, program_name)
        )
    """)

    # user_quizzes table
    c.execute("""
        CREATE TABLE IF NOT EXISTS user_quizzes (
            user_id TEXT PRIMARY KEY,
            quiz_data TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # user_cvs table
    c.execute("""
        CREATE TABLE IF NOT EXISTS user_cvs (
            user_id TEXT PRIMARY KEY,
            parsed_data TEXT,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # professional_reports table
    c.execute("""
        CREATE TABLE IF NOT EXISTS professional_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            report_type TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            cv_json TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # conversations table (one row per chat)
    c.execute("""
    CREATE TABLE IF NOT EXISTS conversations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        title TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # messages table (every chat message, in order)
    c.execute("""
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        conversation_id INTEGER NOT NULL,
        user_id TEXT NOT NULL,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # student_profile table (what the assistant knows about the student)
    c.execute("""
    CREATE TABLE IF NOT EXISTS student_profile (
        user_id TEXT PRIMARY KEY,
        data TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    conn.commit()
    conn.close()


# university functions
def save_university(user_id: str, uni_data: dict) -> bool:
    """True when saved, False when it was already in the list. Any other problem is raised."""
    try:
        conn = connect()
        c = conn.cursor()
        c.execute('''
            INSERT INTO saved_universities 
            (user_id, institution_name, program_name, location, type, 
             grade_required, duration, acceptance_rate, data)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            user_id, uni_data.get('name', ''), uni_data.get('program_name', ''),
            uni_data.get('location', ''), uni_data.get('type', ''),
            uni_data.get('average_grade_required', 'N/A'), uni_data.get('duration', ''),
            uni_data.get('acceptance_rate', 'N/A'), json.dumps(uni_data)
        ))
        conn.commit()
        conn.close()
        return True
    except IntegrityError:
        conn.close()
        return False
    except Exception as e:
        print(f"Error saving university: {e}")
        raise RuntimeError("Could not save the university. Please try again in a moment.") from e

def get_saved_universities(user_id: str) -> list:
    try:
        conn = connect()
        c = conn.cursor()
        c.execute('SELECT data, saved_at FROM saved_universities WHERE user_id = ? ORDER BY saved_at DESC', (user_id,))
        results = c.fetchall()
        conn.close()
        universities = []
        for row in results:
            uni_data = json.loads(row[0])
            uni_data['saved_at'] = str(row[1])
            universities.append(uni_data)
        return universities
    except Exception as e:
        raise DatabaseReadError("universities", e) from e

def remove_saved_university(user_id: str, institution_name: str, program_name: str) -> bool:
    try:
        conn = connect()
        c = conn.cursor()
        
        # deleting from saved_universities table
        c.execute('DELETE FROM saved_universities WHERE user_id = ? AND institution_name = ? AND program_name = ?', 
                 (user_id, institution_name, program_name))
        uni_deleted = c.rowcount > 0
        
        # deleting matching university report from professional_reports
        c.execute("""
            DELETE FROM professional_reports 
            WHERE user_id = ? AND report_type = 'university' 
            AND title LIKE ? AND title LIKE ?
        """, (user_id, f'%{program_name}%', f'%{institution_name}%'))
        report_deleted = c.rowcount > 0
        
        conn.commit()
        conn.close()
        return uni_deleted or report_deleted
    except Exception as e:
        print(f"Error removing university: {e}")
        raise RuntimeError("Could not remove the university. Please try again in a moment.") from e

# reports functions
def save_report(user_id: str, report_type: str, title: str, content: str, cv_data: dict = None):
    try:
        conn = connect()
        c = conn.cursor()
        cv_json = json.dumps(cv_data) if cv_data else None
        c.execute("""
            INSERT INTO professional_reports (user_id, report_type, title, content, cv_json)
            VALUES (?, ?, ?, ?, ?)
        RETURNING id
        """, (user_id, report_type, title, content, cv_json))
        report_id = c.fetchone()[0]
        conn.commit()
        conn.close()
        return report_id
    except Exception as e:
        print(f"Error saving report: {e}")
        return None

def load_reports(user_id: str, report_type: str):
    """Saved quiz results of one kind, newest first."""
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("""
            SELECT id, title, content, cv_json
            FROM professional_reports
            WHERE user_id = ? AND report_type = ?
            ORDER BY id DESC
        """, (user_id, report_type))
        rows = c.fetchall()
        conn.close()
    except Exception as e:
        raise DatabaseReadError("quiz results", e) from e
    reports = []
    for row in rows:
        try:
            cv_data = json.loads(row[3]) if row[3] else None
        except ValueError:
            cv_data = None
        reports.append({"id": row[0], "title": row[1], "content": row[2], "cv_data": cv_data})
    return reports

def delete_report(report_id: int, user_id: str):
    """Delete one saved result, only when it belongs to this student."""
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("DELETE FROM professional_reports WHERE id = ? AND user_id = ?", (report_id, user_id))
        result = c.rowcount > 0
        conn.commit()
        conn.close()
        return result
    except Exception as e:
        print(f"Error deleting report: {e}")
        return False

# chat history + student profile
def create_conversation(user_id: str, title: str = "New chat"):
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("INSERT INTO conversations (user_id, title) VALUES (?, ?) RETURNING id", (user_id, title))
        conv_id = c.fetchone()[0]
        conn.commit()
        conn.close()
        return conv_id
    except Exception as e:
        print(f"Error creating conversation: {e}")
        return None

def add_message(conversation_id: int, user_id: str, role: str, content: str) -> bool:
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("INSERT INTO messages (conversation_id, user_id, role, content) VALUES (?, ?, ?, ?)",
                  (conversation_id, user_id, role, content))
        c.execute("UPDATE conversations SET updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
                  (conversation_id, user_id))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error adding message: {e}")
        return False

def get_conversations(user_id: str) -> list:
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("SELECT id, title, updated_at FROM conversations WHERE user_id = ? ORDER BY updated_at DESC, id DESC", (user_id,))
        rows = c.fetchall()
        conn.close()
        return [{"id": r[0], "title": r[1], "updated_at": str(r[2])} for r in rows]
    except Exception as e:
        raise DatabaseReadError("chats", e) from e

def get_messages(conversation_id: int, user_id: str) -> list:
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("SELECT role, content FROM messages WHERE conversation_id = ? AND user_id = ? ORDER BY id", (conversation_id, user_id))
        rows = c.fetchall()
        conn.close()
        return [{"role": r[0], "content": r[1]} for r in rows]
    except Exception as e:
        raise DatabaseReadError("messages", e) from e

def rename_conversation(conversation_id: int, user_id: str, title: str) -> bool:
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("UPDATE conversations SET title = ? WHERE id = ? AND user_id = ?", (title, conversation_id, user_id))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error renaming conversation: {e}")
        return False

def delete_conversation(conversation_id: int, user_id: str) -> bool:
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("DELETE FROM messages WHERE conversation_id = ? AND user_id = ?", (conversation_id, user_id))
        c.execute("DELETE FROM conversations WHERE id = ? AND user_id = ?", (conversation_id, user_id))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error deleting conversation: {e}")
        return False

def save_student_profile(user_id: str, data: dict) -> bool:
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("""
        INSERT INTO student_profile (user_id, data)
        VALUES (?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            data = excluded.data,
            updated_at = CURRENT_TIMESTAMP
        """, (user_id, json.dumps(data)))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"Error saving student profile: {e}")
        return False

def load_student_profile(user_id: str) -> dict:
    try:
        conn = connect()
        c = conn.cursor()
        c.execute("SELECT data FROM student_profile WHERE user_id = ?", (user_id,))
        row = c.fetchone()
        conn.close()
        if row and row[0]:
            return json.loads(row[0])
        return {}
    except Exception as e:
        raise DatabaseReadError("profile", e) from e


if __name__ == "__main__":
    init_database()
