"""
LRMS financial calculation engine.

This package is deliberately framework-free (standard library only) so that
every calculation can be unit-tested, reproduced and audited independently of
the web application, the database and the UI.

All monetary arithmetic uses ``decimal.Decimal``. Binary floating point is never
used for money or rates.
"""

ENGINE_VERSION = "1.0.0"
