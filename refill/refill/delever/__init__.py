"""Delever (mcp.delever.uz) on real data: read-only client, sync, patterns and budgeted personal offers.

Rules (owner's, strict):
  * read-only: only the exact tool names in guard.READ_ALLOW can be called; every write/delete tool is refused
    in code, with no approval path;
  * no personal data at rest: names, phones, addresses and comments are dropped in memory during sync;
    guests are stored as salted hashes (guest_ref).
"""
