"""Pilot sample for the local SonarQube integration check.

Deliberately flawed: string-built SQL, weak hash, dead store, `== None`.
This file only exists on the integration test branch; it is not shipped.
"""

import hashlib


def find_user(db, user_input):
    query = "SELECT * FROM users WHERE name = '" + user_input + "'"
    return db.execute(query)


def hash_password(password):
    return hashlib.md5(password.encode()).hexdigest()


def summarize(rows):
    total = 0
    unused = 42
    for row in rows:
        total = row
        if row == None:
            pass
    return total
