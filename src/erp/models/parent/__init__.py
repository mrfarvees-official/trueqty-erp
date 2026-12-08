"""Models installed only in the owner (parent) company's isolated database.

They use ``ParentBase`` metadata, which is separate from ``IsolatedBase`` (the
schema every client tenant gets). Their SQL lives in ``migrations/parent`` and is
never applied to client tenant databases.
"""
