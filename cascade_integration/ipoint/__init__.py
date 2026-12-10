"""Import of the iPoint extract (CSV files harvested from the FileMaker database).

The planning modules (``source``, ``clean``, ``catalog``, ``history``, ``report``) are plain
Python with no ``frappe`` import, so the mapping rules can be unit tested without a site and
``prepare`` can run on any machine. ``load`` writes the plan into a site.

See docs/ipoint-mapping.md for the field mapping, decisions and open questions.
"""

SOURCE_SYSTEM = "iPoint"
