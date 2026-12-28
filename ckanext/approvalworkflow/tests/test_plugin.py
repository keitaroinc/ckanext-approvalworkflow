"""
Tests for plugin.py.

Tests are written using the pytest library (https://docs.pytest.org), and you
should read the testing guidelines in the CKAN docs:
https://docs.ckan.org/en/2.9/contributing/testing.html

To write tests for your extension you should install the pytest-ckan package:

    pip install pytest-ckan

This will allow you to use CKAN specific fixtures on your tests.

For instance, if your test involves database access you can use `clean_db` to
reset the database:

    import pytest

    from ckan.tests import factories

    @pytest.mark.usefixtures("clean_db")
    def test_some_action():

        dataset = factories.Dataset()

        # ...

For functional tests that involve requests to the application, you can use the
`app` fixture:

    from ckan.plugins import toolkit

    def test_some_endpoint(app):

        url = toolkit.url_for('myblueprint.some_endpoint')

        response = app.get(url)

        assert response.status_code == 200


To temporary patch the CKAN configuration for the duration of a test you can use:

    import pytest

    @pytest.mark.ckan_config("ckanext.myext.some_key", "some_value")
    def test_some_action():
        pass
"""

import sys
from pathlib import Path

import pytest

import ckan.plugins as plugins
from ckan.cli.cli import ckan
from ckan.common import config, config_declaration
from ckan.tests import factories

import ckanext.approvalworkflow


@pytest.mark.usefixtures("with_plugins")
def test_plugin_is_loaded():
    assert plugins.plugin_loaded("approvalworkflow")


@pytest.mark.usefixtures("with_plugins")
def test_plugin_does_not_use_ckantoolkit():
    # CKAN does not install ckantoolkit, only the ckan-dev images do
    assert "ckantoolkit" not in sys.modules


def test_every_folder_with_code_is_a_package():
    # Without __init__.py a normal (not editable) install leaves them out
    root = Path(ckanext.approvalworkflow.__file__).parent
    folders = {path.parent for path in root.rglob("*.py")}
    assert root / "blueprints" in folders

    missing = [folder.name for folder in folders
               if not (folder / "__init__.py").exists()]

    assert not missing


@pytest.mark.usefixtures("workflow_db")
def test_settings_page_loads_its_script(app):
    sysadmin = factories.SysadminWithToken()

    response = app.get(
        "/workflow", headers={"Authorization": sysadmin["token"]})

    assert "approvalworkflow.js" in response.body


@pytest.mark.usefixtures("with_plugins", "clean_db")
def test_initdb_command(cli):
    result = cli.invoke(ckan, ["approval_workflow", "initdb"])

    assert not result.exit_code, result.output
    assert "tables created" in result.output


class TestShowStream:

    KEY = "ckanext.approvalworkflow.show_stream"

    @pytest.fixture
    def stream(self, workflow_db, app):
        org = factories.Organization()
        dataset = factories.Dataset(owner_org=org["id"])

        def status(**headers):
            url = f"/dataset/datasetapproval/activity/{dataset['id']}"
            return app.get(url, headers=headers).status_code
        return status

    @pytest.mark.usefixtures("with_plugins")
    def test_setting_is_declared(self):
        assert self.KEY in config_declaration
        assert config.get(self.KEY) is True

    def test_everyone_sees_the_stream_by_default(self, stream):
        assert stream() == 200

    @pytest.mark.ckan_config(KEY, False)
    def test_only_logged_in_users_see_the_stream_when_off(self, stream):
        assert stream() == 403
        assert stream(Authorization=factories.UserWithToken()["token"]) == 200
