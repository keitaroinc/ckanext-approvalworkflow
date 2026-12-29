"""Request Review: a form with a CSRF token, only for users who can edit.

CKAN's test ini switches CSRF protection off, so TestButton switches it on.
"""
import pytest
from bs4 import BeautifulSoup

import ckan.model as model
import ckan.plugins.toolkit as tk
from ckan.tests import factories, helpers

PASSWORD = "correct-password-123"


@pytest.fixture
def approval_db(with_plugins, clean_db, clean_index):
    """A clean database with the extension's own tables, workflow active."""
    from ckanext.approvalworkflow.db import ApprovalWorkflow, init_db

    init_db()
    workflow = ApprovalWorkflow()
    workflow.active = True
    workflow.approval_workflow_active = "2"
    workflow.save()


@pytest.fixture
def users(approval_db):
    """One user for each role, all with API tokens."""
    return {
        "sysadmin": factories.SysadminWithToken(),
        "admin": factories.UserWithToken(),
        "editor": factories.UserWithToken(password=PASSWORD),
        "member": factories.UserWithToken(),
        "outsider": factories.UserWithToken(),
        "anonymous": None,
    }


@pytest.fixture
def dataset(users):
    org = factories.Organization(users=[
        {"name": users[role]["name"], "capacity": role}
        for role in ("admin", "editor", "member")])
    return factories.Dataset(owner_org=org["id"])


@pytest.fixture
def mails(monkeypatch):
    """The names of the users who get a mail; nothing is really sent."""
    from ckanext.approvalworkflow import email

    names = []
    monkeypatch.setattr(
        email, "send_approval_needed",
        lambda user, org, pkg: names.append(user.name))
    return names


def review_url(dataset):
    return f"/dataset/datasetapproval/request_review/{dataset['id']}"


def auth(user):
    return {"Authorization": user["token"]} if user else {}


def statuses():
    from ckanext.approvalworkflow.db import ApprovalWorkflowDataset

    return [record.status for record
            in model.Session.query(ApprovalWorkflowDataset)]


def modified(dataset):
    model.Session.expire_all()
    return model.Package.get(dataset["id"]).metadata_modified


def records():
    from ckanext.approvalworkflow.db import ApprovalWorkflowDataset

    return [(record.package_id, record.user_id, record.status) for record
            in model.Session.query(ApprovalWorkflowDataset)]


def saved(dataset):
    """The approval state and the private flag, from the database."""
    package = helpers.call_action(
        "package_show", {"use_cache": False}, id=dataset["id"])
    return package.get("approval_state"), package["private"]


class TestRights:

    @pytest.mark.parametrize("role", [
        "anonymous", "outsider", "member", "editor", "sysadmin"])
    def test_visiting_the_link_changes_nothing(
            self, app, users, dataset, mails, role):
        before = modified(dataset)

        response = app.get(review_url(dataset), headers=auth(users[role]))

        # Only POST has a route: a visit ends at the static files
        assert response.status_code == 404
        assert (statuses(), mails) == ([], [])
        assert modified(dataset) == before

    @pytest.mark.parametrize("role", ["anonymous", "outsider", "member"])
    def test_refused_without_edit_rights(
            self, app, users, dataset, mails, role):
        before = modified(dataset)

        response = app.post(review_url(dataset), headers=auth(users[role]))

        assert response.status_code == 403
        assert "Unauthorized to request a review" in response.body
        assert (statuses(), mails) == ([], [])
        assert modified(dataset) == before

    # CKAN saves the approval state only if the dataset schema has the field.
    # Any edit by an editor also makes a public dataset private.
    @pytest.mark.ckan_config("ckan.plugins", "approvalworkflow scheming_datasets")
    @pytest.mark.ckan_config(
        "scheming.dataset_schemas",
        "ckanext.approvalworkflow.tests:dataset_schema.yaml")
    @pytest.mark.parametrize("role,private", [
        ("editor", True), ("admin", False), ("sysadmin", False)])
    def test_allowed_with_edit_rights(
            self, app, users, dataset, mails, role, private):
        assert saved(dataset) == (None, False)

        response = app.post(review_url(dataset), headers=auth(users[role]))

        assert response.status_code == 200
        assert saved(dataset) == ("pending", private)
        assert records() == [(dataset["id"], users[role]["id"], "pending")]
        assert users["admin"]["name"] in mails

    def test_unknown_dataset(self, app, users, mails):
        response = app.post(
            review_url({"id": "no-such-dataset"}),
            headers=auth(users["editor"]))

        assert response.status_code == 404


@pytest.fixture
def browser(app, users, monkeypatch):
    """A client with cookies, logged in as the editor."""
    from ckan.config.middleware.flask_app import csrf

    # CKAN 2.10 and 2.11 keep the extensions they skip in a global object
    monkeypatch.setattr(csrf, "_exempt_blueprints", set())
    client = app.test_client()
    url = tk.url_for("user.login")
    page = BeautifulSoup(client.get(url).body, "html.parser")
    form = page.find("input", attrs={"name": "password"}).find_parent("form")
    client.post(url, data=dict(
        hidden_fields(form), login=users["editor"]["name"], password=PASSWORD))
    return client


def hidden_fields(form):
    return {field["name"]: field["value"]
            for field in form.find_all("input", type="hidden")}


@pytest.mark.ckan_config("WTF_CSRF_ENABLED", True)
@pytest.mark.ckan_config("ckan.csrf_protection.ignore_extensions", False)
@pytest.mark.ckan_config("SESSION_COOKIE_DOMAIN", None)
class TestButton:

    def test_button_sends_the_request(self, browser, dataset, mails):
        response = browser.get(f"/dataset/{dataset['name']}")
        page = BeautifulSoup(response.body, "html.parser")
        form = page.find("form", action=review_url(dataset))

        assert form, "no form for Request Review"
        assert form["method"] == "post"
        assert form.find("button", type="submit").text.strip() == (
            "Request Review")

        response = browser.post(form["action"], data=hidden_fields(form))

        assert response.status_code == 200
        assert statuses() == ["pending"]

    def test_refused_without_token(self, browser, dataset, mails):
        response = browser.post(review_url(dataset))

        assert response.status_code == 400
        assert (statuses(), mails) == ([], [])
