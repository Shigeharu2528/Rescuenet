"""
Phase 9 DB Migration — adds the `language` column to incidents table.
Run once: python migrate_phase9.py
"""
import sqlite3

conn = sqlite3.connect('rescuenet.db')
cur = conn.cursor()

cols = [c[1] for c in cur.execute('PRAGMA table_info(incidents)').fetchall()]

if 'language' not in cols:
    cur.execute('ALTER TABLE incidents ADD COLUMN language TEXT')
    print('[Migration] ✅ Added `language` column to incidents table.')
else:
    print('[Migration] ℹ️  `language` column already exists — nothing to do.')

conn.commit()
conn.close()
