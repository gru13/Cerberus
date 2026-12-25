"""Intent: Group the tenant identity tables that every module shares (story 8.2.4).

Why: Every tenant table has foreign keys to `orgs` and `users`, so they belong to `platform/`.
"""
