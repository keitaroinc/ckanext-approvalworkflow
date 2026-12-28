import pytest


@pytest.fixture
def workflow_db(with_plugins, clean_db, clean_index):
    """A clean database that also has the extension's own tables."""
    from ckanext.approvalworkflow.db import init_db

    init_db()
