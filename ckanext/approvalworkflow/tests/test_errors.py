"""Requests that used to end in a 500 error."""
import pytest

import ckan.model as model
from ckan.lib import mailer
from ckan.tests import factories
from ckanext.approvalworkflow.plugin import ApprovalworkflowPlugin

NOT_NOTIFIED = "not every admin could be notified by email"
NO_ADMINS = "no organization admins to notify"

# CKAN 2.12 sets this to test.ckan.net for tests. The CKAN images use another
# site URL, so the test browser would lose the session with the messages.
keep_session = pytest.mark.ckan_config("SESSION_COOKIE_DOMAIN", None)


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
def sysadmin(approval_db):
    return factories.SysadminWithToken()


@pytest.fixture
def user(approval_db):
    return factories.UserWithToken()


@pytest.fixture
def org(user):
    """The user is its editor, two others are its admins."""
    return factories.Organization(users=[
        {"name": user["name"], "capacity": "editor"},
        {"name": factories.User()["name"], "capacity": "admin"},
        {"name": factories.User()["name"], "capacity": "admin"}])


@pytest.fixture
def dataset(org):
    return factories.Dataset(owner_org=org["id"])


@pytest.fixture(params=["owner_org is None", "no owner_org"])
def unowned(approval_db, monkeypatch, request):
    """A dataset without an organization, also as ckanext-scheming shows it."""
    def remove_empty(self, context, pkg_dict):
        if not pkg_dict.get("owner_org"):
            pkg_dict.pop("owner_org", None)

    if request.param == "no owner_org":
        monkeypatch.setattr(
            ApprovalworkflowPlugin, "after_dataset_show", remove_empty)
    return factories.Dataset()


def auth(user):
    return {"Authorization": user["token"]} if user else {}


def records():
    from ckanext.approvalworkflow.db import ApprovalWorkflowDataset

    return model.Session.query(ApprovalWorkflowDataset).all()


def approve_url(dataset):
    return f"/dataset/datasetapproval/{dataset['id']}"


def request_review(app, user, dataset):
    return app.post(
        f"/dataset/datasetapproval/request_review/{dataset['id']}",
        headers=auth(user))


# Every logged in user can edit a dataset without an organization
@pytest.mark.ckan_config("ckan.auth.create_unowned_dataset", True)
@pytest.mark.ckan_config("ckan.auth.create_dataset_if_not_in_organization", True)
class TestWithoutOrganization:

    @pytest.mark.parametrize("url", [
        "/dataset/{}", "/dataset/datasetapproval/activity/{}"])
    def test_pages_open(self, app, user, sysadmin, unowned, url):
        for visitor in (None, user, sysadmin):
            response = app.get(
                url.format(unowned["id"]), headers=auth(visitor))
            assert response.status_code == 200

    def test_approve_page_is_only_for_sysadmins(
            self, app, user, sysadmin, unowned):
        url = approve_url(unowned)

        assert app.get(url, headers=auth(user)).status_code == 403
        assert app.get(url, headers=auth(sysadmin)).status_code == 200

    def test_approve_form_is_refused(self, app, user, unowned):
        # An admin of some organization, but not of this dataset
        factories.Organization(
            users=[{"name": user["name"], "capacity": "admin"}])

        response = app.post(
            approve_url(unowned), headers=auth(user),
            data={"action": "approved", "approval-notes": ""})

        assert response.status_code == 403
        assert records() == []

    @keep_session
    def test_request_review(self, app, user, unowned):
        response = request_review(app, user, unowned)

        assert response.status_code == 200
        assert [record.status for record in records()] == ["pending"]
        assert NO_ADMINS in response.body


class TestApprovePage:

    def test_not_logged_in(self, app, dataset):
        assert app.get(approve_url(dataset)).status_code == 403

    def test_editor(self, app, user, dataset):
        response = app.get(approve_url(dataset), headers=auth(user))

        assert response.status_code == 403


@keep_session
class TestMail:

    @pytest.mark.ckan_config("smtp.server", "localhost:1")
    @pytest.mark.ckan_config("smtp.mail_from", "portal@example.org")
    def test_mail_server_down(self, app, user, dataset):
        response = request_review(app, user, dataset)

        assert response.status_code == 200
        assert [record.status for record in records()] == ["pending"]
        assert NOT_NOTIFIED in response.body

    @pytest.mark.parametrize("error", [
        mailer.MailerException("no such mailbox"),
        TimeoutError("the connection was lost")])
    def test_one_failure_does_not_stop_the_others(
            self, app, user, dataset, monkeypatch, error):
        from ckanext.approvalworkflow import email

        tried = []

        def send(admin, org, pkg):
            tried.append(admin.name)
            if len(tried) == 1:
                raise error

        monkeypatch.setattr(email, "send_approval_needed", send)

        response = request_review(app, user, dataset)

        assert len(set(tried)) == len(tried) > 1
        assert NOT_NOTIFIED in response.body

    def test_no_warning_when_all_mails_are_sent(
            self, app, user, dataset, monkeypatch):
        from ckanext.approvalworkflow import email

        monkeypatch.setattr(
            email, "send_approval_needed", lambda admin, org, pkg: None)

        response = request_review(app, user, dataset)

        assert response.status_code == 200
        assert NOT_NOTIFIED not in response.body


class TestApi:

    def call(self, app, action, user, **data):
        return app.post(
            f"/api/3/action/{action}", json=data, headers=auth(user))

    def test_read_records(self, app, user, dataset):
        for status in ("pending", "rejected"):
            self.call(app, "approval_activity_create", user, **{
                "package_id": dataset["id"],
                "submitted_action": status,
                "approval-notes": "a note"})

        response = self.call(
            app, "approval_activity_read", user, package_id=dataset["id"])

        assert response.status_code == 200
        result = response.json["result"]
        assert {record["status"] for record in result} == {
            "pending", "rejected"}
        assert {record["user_id"] for record in result} == {user["id"]}
        assert {record["approval_notes"] for record in result} == {"a note"}

    def test_read_needs_a_package_id(self, app, user):
        response = self.call(app, "approval_activity_read", user)

        assert response.status_code == 409
        assert "package_id" in response.json["error"]

    def test_stream_page_shows_the_records(self, app, user, dataset):
        self.call(app, "approval_activity_create", user, **{
            "package_id": dataset["id"],
            "submitted_action": "pending",
            "approval-notes": "a note"})
        time = str(records()[0].timestamp)

        page = app.get(
            f"/dataset/datasetapproval/activity/{dataset['id']}").body

        assert "a note" in page
        assert time in page

    def test_save_options(self, app, sysadmin):
        from ckanext.approvalworkflow.db import ApprovalWorkflow

        response = self.call(app, "save_workflow_options", sysadmin,
                             approval_workflow_active="3")

        assert response.status_code == 200
        model.Session.expire_all()
        assert ApprovalWorkflow.get().approval_workflow_active == "3"

    @pytest.mark.parametrize("data", [
        {}, {"approval_workflow_active": "4"}])
    def test_wrong_options_are_refused(self, app, sysadmin, data):
        from ckanext.approvalworkflow.db import ApprovalWorkflow

        response = self.call(app, "save_workflow_options", sysadmin, **data)

        assert response.status_code == 409
        assert "approval_workflow_active" in response.json["error"]
        model.Session.expire_all()
        assert ApprovalWorkflow.get().approval_workflow_active == "2"


class TestSettingsForm:

    def submit(self, app, user, **data):
        return app.post("/workflow", data=data, headers=auth(user))

    def test_save_field_is_not_needed(self, app, sysadmin):
        response = self.submit(app, sysadmin, approval_workflow_active="3")

        assert response.status_code == 200

    @pytest.mark.parametrize("data", [
        {"save": ""}, {"save": "", "approval_workflow_active": "4"}])
    def test_wrong_option_shows_the_form_again(self, app, sysadmin, data):
        from ckanext.approvalworkflow.db import ApprovalWorkflow

        response = self.submit(app, sysadmin, **data)

        assert response.status_code == 200
        assert "The form contains invalid entries" in response.body
        assert "Activate per Organization" in response.body
        model.Session.expire_all()
        assert ApprovalWorkflow.get().approval_workflow_active == "2"
