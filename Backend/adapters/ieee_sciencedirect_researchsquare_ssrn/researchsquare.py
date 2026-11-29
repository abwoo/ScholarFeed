"""NEEDS_AUTH — see README.md in this package.

researchsquare has no public unauthenticated interface usable by ScholarFeed. This module exists
only to document that fact; it registers no adapter and performs no fetching.
Do NOT implement by scraping or by bypassing a paywall.
"""
NEEDS_AUTH = True
STATUS = "not_connected"
REQUIRES = "institutional / personal API key — see README.md"
