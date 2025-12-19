from fastmcp import FastMCP
import os
import sqlite3
import json
from datetime import datetime, timedelta
from typing import Optional, List

DB_PATH = os.path.join(os.path.dirname(__file__), "expenses.db")
CATEGORIES_PATH = os.path.join(os.path.dirname(__file__), "categories.json")

mcp = FastMCP("ExpenseTracker")

def init_db():
    with sqlite3.connect(DB_PATH) as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS expenses(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                subcategory TEXT DEFAULT '',
                note TEXT DEFAULT '',
                payment_method TEXT DEFAULT '',
                is_recurring BOOLEAN DEFAULT 0,
                tags TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
                deleted_at TEXT DEFAULT NULL
            )
        """)
        
        c.execute("""
            CREATE TABLE IF NOT EXISTS budgets(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                category TEXT NOT NULL,
                monthly_limit REAL NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(category, start_date)
            )
        """)
        
        c.execute("""
            CREATE TABLE IF NOT EXISTS recurring_templates(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                amount REAL NOT NULL,
                category TEXT NOT NULL,
                subcategory TEXT DEFAULT '',
                note TEXT DEFAULT '',
                frequency TEXT NOT NULL,
                next_date TEXT NOT NULL,
                is_active BOOLEAN DEFAULT 1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        c.commit()

init_db()

# ============ CORE OPERATIONS ============

@mcp.tool()
def add_expense(date: str, amount: float, category: str, subcategory: str = "", 
                note: str = "", payment_method: str = "", is_recurring: bool = False, 
                tags: str = ""):
    """Add a new expense. Date format: YYYY-MM-DD"""
    if amount <= 0:
        return {"status": "error", "message": "Amount must be positive"}
    
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        return {"status": "error", "message": "Invalid date format. Use YYYY-MM-DD"}
    
    with sqlite3.connect(DB_PATH) as c:
        cur = c.execute(
            """INSERT INTO expenses(date, amount, category, subcategory, note, 
               payment_method, is_recurring, tags) VALUES (?,?,?,?,?,?,?,?)""",
            (date, amount, category, subcategory, note, payment_method, is_recurring, tags)
        )
        c.commit()
        return {"status": "success", "id": cur.lastrowid}

@mcp.tool()
def get_expense(expense_id: int):
    """Get a single expense by ID."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute("SELECT * FROM expenses WHERE id = ? AND deleted_at IS NULL", (expense_id,))
        row = cur.fetchone()
        return dict(row) if row else {"status": "error", "message": "Expense not found"}

@mcp.tool()
def update_expense(expense_id: int, date: str = None, amount: float = None, 
                   category: str = None, subcategory: str = None, note: str = None,
                   payment_method: str = None, tags: str = None):
    """Update expense fields. Only provided fields will be updated."""
    updates, params = [], []
    
    if date:
        try:
            datetime.strptime(date, "%Y-%m-%d")
            updates.append("date = ?")
            params.append(date)
        except ValueError:
            return {"status": "error", "message": "Invalid date format"}
    
    if amount:
        if amount <= 0:
            return {"status": "error", "message": "Amount must be positive"}
        updates.append("amount = ?")
        params.append(amount)
    
    for field, value in [("category", category), ("subcategory", subcategory), 
                         ("note", note), ("payment_method", payment_method), ("tags", tags)]:
        if value is not None:
            updates.append(f"{field} = ?")
            params.append(value)
    
    if not updates:
        return {"status": "error", "message": "No fields to update"}
    
    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(expense_id)
    
    with sqlite3.connect(DB_PATH) as c:
        c.execute(f"UPDATE expenses SET {', '.join(updates)} WHERE id = ? AND deleted_at IS NULL", params)
        c.commit()
        return {"status": "success"} if c.total_changes > 0 else {"status": "error", "message": "Expense not found"}

@mcp.tool()
def delete_expense(expense_id: int, permanent: bool = False):
    """Delete expense (soft delete by default, permanent=True for hard delete)."""
    with sqlite3.connect(DB_PATH) as c:
        if permanent:
            c.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        else:
            c.execute("UPDATE expenses SET deleted_at = CURRENT_TIMESTAMP WHERE id = ? AND deleted_at IS NULL", (expense_id,))
        c.commit()
        return {"status": "success"} if c.total_changes > 0 else {"status": "error", "message": "Not found"}

@mcp.tool()
def restore_expense(expense_id: int):
    """Restore a soft-deleted expense."""
    with sqlite3.connect(DB_PATH) as c:
        c.execute("UPDATE expenses SET deleted_at = NULL WHERE id = ?", (expense_id,))
        c.commit()
        return {"status": "success"} if c.total_changes > 0 else {"status": "error"}

# ============ QUERYING ============

@mcp.tool()
def list_expenses(start_date: str, end_date: str, category: str = None,
                  min_amount: float = None, max_amount: float = None,
                  payment_method: str = None, limit: int = 100):
    """List expenses with filters. Returns up to 'limit' results."""
    query = "SELECT * FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL"
    params = [start_date, end_date]
    
    if category:
        query += " AND category = ?"
        params.append(category)
    if min_amount:
        query += " AND amount >= ?"
        params.append(min_amount)
    if max_amount:
        query += " AND amount <= ?"
        params.append(max_amount)
    if payment_method:
        query += " AND payment_method = ?"
        params.append(payment_method)
    
    query += " ORDER BY date DESC LIMIT ?"
    params.append(limit)
    
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        return [dict(row) for row in c.execute(query, params).fetchall()]

@mcp.tool()
def search_expenses(keyword: str, limit: int = 50):
    """Search expenses by keyword in note, category, subcategory, or tags."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute(
            """SELECT * FROM expenses WHERE (note LIKE ? OR category LIKE ? OR subcategory LIKE ? OR tags LIKE ?)
               AND deleted_at IS NULL ORDER BY date DESC LIMIT ?""",
            tuple([f"%{keyword}%"] * 4 + [limit])
        )
        return [dict(row) for row in cur.fetchall()]

@mcp.tool()
def get_recent_expenses(days: int = 7, limit: int = 20):
    """Get expenses from last N days."""
    end_date = datetime.now().strftime("%Y-%m-%d")
    start_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute(
            """SELECT * FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL
               ORDER BY date DESC LIMIT ?""",
            (start_date, end_date, limit)
        )
        return [dict(row) for row in cur.fetchall()]

@mcp.tool()
def get_top_expenses(start_date: str, end_date: str, limit: int = 10, category: str = None):
    """Get largest expenses in date range."""
    query = "SELECT * FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL"
    params = [start_date, end_date]
    
    if category:
        query += " AND category = ?"
        params.append(category)
    
    query += " ORDER BY amount DESC LIMIT ?"
    params.append(limit)
    
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        return [dict(row) for row in c.execute(query, params).fetchall()]

# ============ ANALYTICS ============

@mcp.tool()
def summarize_by_category(start_date: str, end_date: str):
    """Get spending summary by category."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute(
            """SELECT category, COUNT(*) as count, SUM(amount) as total, 
               AVG(amount) as average, MIN(amount) as min, MAX(amount) as max
               FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL
               GROUP BY category ORDER BY total DESC""",
            (start_date, end_date)
        )
        return [dict(row) for row in cur.fetchall()]

@mcp.tool()
def summarize_by_subcategory(start_date: str, end_date: str, category: str = None):
    """Get spending summary by subcategory."""
    query = """SELECT category, subcategory, COUNT(*) as count, SUM(amount) as total, AVG(amount) as average
               FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL AND subcategory != ''"""
    params = [start_date, end_date]
    
    if category:
        query += " AND category = ?"
        params.append(category)
    
    query += " GROUP BY category, subcategory ORDER BY total DESC"
    
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        return [dict(row) for row in c.execute(query, params).fetchall()]

@mcp.tool()
def summarize_by_payment_method(start_date: str, end_date: str):
    """Get spending by payment method."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute(
            """SELECT payment_method, COUNT(*) as count, SUM(amount) as total
               FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL AND payment_method != ''
               GROUP BY payment_method ORDER BY total DESC""",
            (start_date, end_date)
        )
        return [dict(row) for row in cur.fetchall()]

@mcp.tool()
def get_monthly_summary(year: int, month: int):
    """Comprehensive monthly summary."""
    start_date = f"{year}-{month:02d}-01"
    end_date = f"{year if month < 12 else year + 1}-{(month % 12) + 1:02d}-01"
    
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        
        total = dict(c.execute(
            """SELECT COUNT(*) as count, SUM(amount) as total, AVG(amount) as average
               FROM expenses WHERE date >= ? AND date < ? AND deleted_at IS NULL""",
            (start_date, end_date)
        ).fetchone())
        
        by_category = [dict(row) for row in c.execute(
            """SELECT category, SUM(amount) as total FROM expenses 
               WHERE date >= ? AND date < ? AND deleted_at IS NULL
               GROUP BY category ORDER BY total DESC""",
            (start_date, end_date)
        ).fetchall()]
        
        daily = [dict(row) for row in c.execute(
            """SELECT date, SUM(amount) as daily_total FROM expenses 
               WHERE date >= ? AND date < ? AND deleted_at IS NULL
               GROUP BY date ORDER BY date""",
            (start_date, end_date)
        ).fetchall()]
        
        return {"month": f"{year}-{month:02d}", "total": total, "by_category": by_category, "daily_totals": daily}

@mcp.tool()
def compare_periods(start1: str, end1: str, start2: str, end2: str):
    """Compare two time periods."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        
        p1 = dict(c.execute(
            "SELECT COUNT(*) as count, SUM(amount) as total FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL",
            (start1, end1)
        ).fetchone() or {})
        
        p2 = dict(c.execute(
            "SELECT COUNT(*) as count, SUM(amount) as total FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL",
            (start2, end2)
        ).fetchone() or {})
        
        return {
            "period1": {"dates": f"{start1} to {end1}", **p1},
            "period2": {"dates": f"{start2} to {end2}", **p2},
            "difference": {
                "total": (p2.get('total') or 0) - (p1.get('total') or 0),
                "count": (p2.get('count') or 0) - (p1.get('count') or 0)
            }
        }

@mcp.tool()
def get_spending_trends(months: int = 6):
    """Monthly spending trends."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute(
            """SELECT strftime('%Y-%m', date) as month, COUNT(*) as count, 
               SUM(amount) as total, AVG(amount) as average
               FROM expenses WHERE deleted_at IS NULL
               GROUP BY month ORDER BY month DESC LIMIT ?""",
            (months,)
        )
        return [dict(row) for row in cur.fetchall()]

# ============ BUDGETS ============

@mcp.tool()
def set_budget(category: str, monthly_limit: float, start_date: str, end_date: str = None):
    """Set budget for a category."""
    if monthly_limit <= 0:
        return {"status": "error", "message": "Budget must be positive"}
    
    with sqlite3.connect(DB_PATH) as c:
        c.execute(
            """INSERT INTO budgets(category, monthly_limit, start_date, end_date)
               VALUES (?, ?, ?, ?) ON CONFLICT(category, start_date) 
               DO UPDATE SET monthly_limit = ?, end_date = ?""",
            (category, monthly_limit, start_date, end_date, monthly_limit, end_date)
        )
        c.commit()
        return {"status": "success"}

@mcp.tool()
def get_budget_status(year: int, month: int, category: str = None):
    """Check budget status for a month."""
    start_date = f"{year}-{month:02d}-01"
    end_date = f"{year if month < 12 else year + 1}-{(month % 12) + 1:02d}-01"
    
    query = """
        SELECT b.category, b.monthly_limit, COALESCE(SUM(e.amount), 0) as spent,
               b.monthly_limit - COALESCE(SUM(e.amount), 0) as remaining,
               ROUND(COALESCE(SUM(e.amount), 0) * 100.0 / b.monthly_limit, 2) as percent_used
        FROM budgets b
        LEFT JOIN expenses e ON b.category = e.category AND e.date >= ? AND e.date < ? AND e.deleted_at IS NULL
        WHERE b.start_date <= ? AND (b.end_date IS NULL OR b.end_date >= ?)
    """
    params = [start_date, end_date, start_date, start_date]
    
    if category:
        query += " AND b.category = ?"
        params.append(category)
    
    query += " GROUP BY b.category, b.monthly_limit"
    
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        results = [dict(row) for row in c.execute(query, params).fetchall()]
        
        for r in results:
            r['status'] = 'over_budget' if r['percent_used'] >= 100 else ('warning' if r['percent_used'] >= 80 else 'healthy')
        
        return results

@mcp.tool()
def list_budgets():
    """List all active budgets."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute("SELECT * FROM budgets WHERE end_date IS NULL OR end_date >= date('now') ORDER BY category")
        return [dict(row) for row in cur.fetchall()]

# ============ RECURRING ============

@mcp.tool()
def add_recurring_template(name: str, amount: float, category: str, frequency: str, 
                          next_date: str, subcategory: str = "", note: str = ""):
    """Add recurring expense template. Frequency: daily, weekly, monthly, yearly"""
    if frequency not in ['daily', 'weekly', 'monthly', 'yearly']:
        return {"status": "error", "message": "Invalid frequency"}
    
    with sqlite3.connect(DB_PATH) as c:
        cur = c.execute(
            """INSERT INTO recurring_templates(name, amount, category, subcategory, note, frequency, next_date)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (name, amount, category, subcategory, note, frequency, next_date)
        )
        c.commit()
        return {"status": "success", "id": cur.lastrowid}

@mcp.tool()
def list_recurring_templates():
    """List active recurring templates."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        return [dict(row) for row in c.execute("SELECT * FROM recurring_templates WHERE is_active = 1").fetchall()]

@mcp.tool()
def process_recurring_expenses():
    """Process due recurring expenses."""
    today = datetime.now().strftime("%Y-%m-%d")
    processed = []
    
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        templates = c.execute(
            "SELECT * FROM recurring_templates WHERE is_active = 1 AND next_date <= ?",
            (today,)
        ).fetchall()
        
        for t in templates:
            cur = c.execute(
                """INSERT INTO expenses(date, amount, category, subcategory, note, is_recurring)
                   VALUES (?, ?, ?, ?, ?, 1)""",
                (today, t['amount'], t['category'], t['subcategory'], f"[Recurring] {t['note']}")
            )
            
            current = datetime.strptime(t['next_date'], "%Y-%m-%d")
            delta = {'daily': timedelta(days=1), 'weekly': timedelta(weeks=1), 
                    'monthly': timedelta(days=30), 'yearly': timedelta(days=365)}
            next_date = (current + delta[t['frequency']]).strftime("%Y-%m-%d")
            
            c.execute("UPDATE recurring_templates SET next_date = ? WHERE id = ?", (next_date, t['id']))
            processed.append({"template_id": t['id'], "expense_id": cur.lastrowid, "name": t['name'], "amount": t['amount']})
        
        c.commit()
    
    return {"status": "success", "processed": processed, "count": len(processed)}

# ============ STATISTICS ============

@mcp.tool()
def get_statistics():
    """Overall database statistics."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        
        total = dict(c.execute("SELECT COUNT(*) as count, SUM(amount) as total FROM expenses WHERE deleted_at IS NULL").fetchone() or {})
        date_range = dict(c.execute("SELECT MIN(date) as first, MAX(date) as last FROM expenses WHERE deleted_at IS NULL").fetchone() or {})
        categories = c.execute("SELECT COUNT(DISTINCT category) as count FROM expenses WHERE deleted_at IS NULL").fetchone()
        deleted = c.execute("SELECT COUNT(*) as count FROM expenses WHERE deleted_at IS NOT NULL").fetchone()
        
        return {
            "total_expenses": total,
            "date_range": date_range,
            "unique_categories": dict(categories)['count'] if categories else 0,
            "deleted_count": dict(deleted)['count'] if deleted else 0
        }

@mcp.tool()
def detect_duplicates(days: int = 1, amount_tolerance: float = 0.01):
    """Detect potential duplicate expenses."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        cur = c.execute(
            """SELECT e1.id as id1, e2.id as id2, e1.date, e1.amount, e1.category, e1.note
               FROM expenses e1 JOIN expenses e2 ON e1.id < e2.id
               AND e1.category = e2.category
               AND ABS(e1.amount - e2.amount) <= ?
               AND ABS(julianday(e1.date) - julianday(e2.date)) <= ?
               AND e1.deleted_at IS NULL AND e2.deleted_at IS NULL
               ORDER BY e1.date DESC""",
            (amount_tolerance, days)
        )
        return [dict(row) for row in cur.fetchall()]

@mcp.tool()
def get_expense_distribution(start_date: str, end_date: str):
    """Expense distribution by category and payment method."""
    with sqlite3.connect(DB_PATH) as c:
        c.row_factory = sqlite3.Row
        
        by_cat = [dict(row) for row in c.execute(
            """SELECT category, COUNT(*) as count, SUM(amount) as total,
               ROUND(SUM(amount) * 100.0 / (SELECT SUM(amount) FROM expenses 
               WHERE date BETWEEN ? AND ? AND deleted_at IS NULL), 2) as percentage
               FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL
               GROUP BY category ORDER BY total DESC""",
            (start_date, end_date, start_date, end_date)
        ).fetchall()]
        
        by_pay = [dict(row) for row in c.execute(
            """SELECT payment_method, COUNT(*) as count, SUM(amount) as total
               FROM expenses WHERE date BETWEEN ? AND ? AND deleted_at IS NULL AND payment_method != ''
               GROUP BY payment_method""",
            (start_date, end_date)
        ).fetchall()]
        
        return {"by_category": by_cat, "by_payment_method": by_pay}

# ============ BULK OPERATIONS ============

@mcp.tool()
def bulk_delete(expense_ids: List[int], permanent: bool = False):
    """Delete multiple expenses."""
    if not expense_ids:
        return {"status": "error", "message": "No IDs provided"}
    
    placeholders = ','.join('?' * len(expense_ids))
    
    with sqlite3.connect(DB_PATH) as c:
        if permanent:
            c.execute(f"DELETE FROM expenses WHERE id IN ({placeholders})", expense_ids)
        else:
            c.execute(f"UPDATE expenses SET deleted_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders})", expense_ids)
        c.commit()
        return {"status": "success", "count": c.total_changes}

@mcp.tool()
def bulk_categorize(expense_ids: List[int], category: str, subcategory: str = None):
    """Update category for multiple expenses."""
    if not expense_ids:
        return {"status": "error"}
    
    placeholders = ','.join('?' * len(expense_ids))
    params = [category]
    query = f"UPDATE expenses SET category = ?"
    
    if subcategory:
        query += ", subcategory = ?"
        params.append(subcategory)
    
    query += f", updated_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders})"
    params.extend(expense_ids)
    
    with sqlite3.connect(DB_PATH) as c:
        c.execute(query, params)
        c.commit()
        return {"status": "success", "count": c.total_changes}

@mcp.resource("expense://categories", mime_type="application/json")
def categories():
    """Get expense categories."""
    with open(CATEGORIES_PATH, "r", encoding="utf-8") as f:
        return f.read()

if __name__ == "__main__":
    mcp.run()