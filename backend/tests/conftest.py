"""Test settings.

The tests never touch a real database or Supabase project: these environment
variables are set before ``app`` is imported (they take priority over .env),
and every test that needs data uses small in-memory fakes. Creating the
SQLAlchemy engine does not connect, so importing the app is safe offline.
"""

import os

TEST_ENV = {
    "ENVIRONMENT": "test",
    "DATABASE_URL": "postgresql+psycopg://careflow:careflow@127.0.0.1:9/careflow_test",
    "SUPABASE_URL": "https://example.supabase.co",
    "SUPABASE_PUBLISHABLE_KEY": "test-publishable-key",
    "SUPABASE_SECRET_KEY": "test-secret-key",
    "SUPER_ADMIN_BOOTSTRAP_KEY": "",
    "SCRIBE_INGEST_TOKEN": "",
    "LOG_LEVEL": "WARNING",
    "LOG_FILE": "",
}
for name, value in TEST_ENV.items():
    os.environ[name] = value
