"""The settings forms must work with CSRF protection.

CKAN's test ini switches CSRF protection off, so it is switched on here. CKAN
2.10 and 2.11 skip extensions by default, CKAN 2.12 always checks them.
"""
import pytest
from bs4 import BeautifulSoup

import ckan.plugins.toolkit as tk
from ckan.tests import factories

PASSWORD = "correct-password-123"


def form_fields(response, form_id=None):
    """The hidden fields of a form, as a browser would send them."""
    soup = BeautifulSoup(response.body, "html.parser")
    if form_id:
        form = soup.find("form", id=form_id)
    else:
        form = soup.find("input", attrs={"name": "password"}).find_parent("form")
    return {field["name"]: field["value"]
            for field in form.find_all("input", type="hidden")}


@pytest.fixture
def no_exemptions(monkeypatch):
    """Forget the extensions that CKAN 2.10 and 2.11 skipped earlier.

    They are kept in a global object, so they outlive a change of the setting.
    """
    from ckan.config.middleware.flask_app import csrf

    monkeypatch.setattr(csrf, "_exempt_blueprints", set())


@pytest.fixture
def browser(app, no_exemptions):
    """A client with cookies, logged in as a sysadmin."""
    user = factories.Sysadmin(password=PASSWORD)
    client = app.test_client()
    url = tk.url_for("user.login")
    fields = form_fields(client.get(url))
    client.post(url, data=dict(fields, login=user["name"], password=PASSWORD))
    return client


@pytest.mark.ckan_config("WTF_CSRF_ENABLED", True)
@pytest.mark.ckan_config("ckan.csrf_protection.ignore_extensions", False)
@pytest.mark.ckan_config("SESSION_COOKIE_DOMAIN", None)
@pytest.mark.usefixtures("workflow_db")
class TestSettingsForms:

    def test_global_settings_are_saved(self, browser):
        from ckanext.approvalworkflow.db import ApprovalWorkflow

        page = browser.get("/workflow")
        assert page.status_code == 200
        fields = form_fields(page, "approval-config-form")

        response = browser.post("/workflow", data=dict(
            fields, approval_workflow_active="3", save=""))

        assert response.status_code == 200
        assert ApprovalWorkflow.get().approval_workflow_active == "3"

    def test_organization_settings_are_saved(self, browser):
        from ckanext.approvalworkflow.db import (
            ApprovalWorkflow, ApprovalWorkflowOrganization)

        workflow = ApprovalWorkflow()
        workflow.active = True
        workflow.approval_workflow_active = "3"
        workflow.save()
        org = factories.Organization()
        url = f"/organization/approval_workflow/{org['name']}"

        page = browser.get(url)
        assert page.status_code == 200
        fields = form_fields(page, "approval-config-form")

        response = browser.post(url, data=dict(
            fields, approval_workflow_active="2", save=""))

        assert response.status_code == 200
        settings = ApprovalWorkflowOrganization.get(organization_id=org["id"])
        assert settings.active is True

    def test_form_without_token_is_refused(self, browser):
        from ckanext.approvalworkflow.db import ApprovalWorkflow

        response = browser.post("/workflow", data={
            "approval_workflow_active": "3", "save": ""})

        assert response.status_code == 400
        assert ApprovalWorkflow.get() is None
