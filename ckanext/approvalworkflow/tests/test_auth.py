"""Who may use the approval actions and the approve form."""
import pytest

import ckan.model as model
import ckan.plugins.toolkit as tk
from ckan.tests import factories, helpers

SHOW_STREAM = "ckanext.approvalworkflow.show_stream"


@pytest.fixture
def approval_db(with_plugins, clean_db, clean_index):
    """A clean database that also has the extension's own tables."""
    from ckanext.approvalworkflow.db import init_db

    init_db()


@pytest.fixture
def users(approval_db):
    """One user for each role, all with API tokens."""
    return {
        "sysadmin": factories.SysadminWithToken(),
        "admin": factories.UserWithToken(),
        "editor": factories.UserWithToken(),
        "member": factories.UserWithToken(),
        "outsider": factories.UserWithToken(),
        "anonymous": None,
    }


@pytest.fixture
def org(users):
    return factories.Organization(users=[
        {"name": users[role]["name"], "capacity": role}
        for role in ("admin", "editor", "member")])


@pytest.fixture
def dataset(org):
    return factories.Dataset(owner_org=org["id"])


@pytest.fixture
def private_dataset(org):
    return factories.Dataset(owner_org=org["id"], private=True)


def auth(user):
    return {"Authorization": user["token"]} if user else {}


def records():
    from ckanext.approvalworkflow.db import ApprovalWorkflowDataset

    return model.Session.query(ApprovalWorkflowDataset).all()


def call_api(app, action, user, **data):
    return app.post(f"/api/3/action/{action}", json=data, headers=auth(user))


def allowed(action, user, **data):
    """Whether the auth function of an action lets a user in."""
    context = {"user": user["name"] if user else ""}
    try:
        return helpers.call_auth(action, context, **data)
    except tk.NotAuthorized:
        return False


class TestCreateRecord:

    def create(self, app, user, package_id):
        return call_api(app, "approval_activity_create", user, **{
            "package_id": package_id,
            "submitted_action": "pending",
            "approval-notes": "a note"})

    @pytest.mark.parametrize("role", ["anonymous", "outsider", "member"])
    def test_refused_without_edit_rights(self, app, users, dataset, role):
        response = self.create(app, users[role], dataset["id"])

        assert response.status_code == 403
        assert records() == []

    @pytest.mark.parametrize("role", ["editor", "admin", "sysadmin"])
    def test_allowed_with_edit_rights(self, app, users, dataset, role):
        response = self.create(app, users[role], dataset["id"])

        assert response.status_code == 200
        record, = records()
        assert record.package_id == dataset["id"]
        assert record.user_id == users[role]["id"]
        assert record.status == "pending"

    @pytest.mark.parametrize("role", ["editor", "sysadmin"])
    def test_package_id_is_required(self, app, users, role):
        response = call_api(app, "approval_activity_create", users[role])

        assert response.status_code == 409
        assert "package_id" in response.json["error"]

    def test_unknown_dataset(self, app, users):
        response = self.create(app, users["editor"], "no-such-dataset")

        assert response.status_code == 404
        assert records() == []

    def test_dataset_in_the_context_is_not_used(self, users, dataset):
        outsider = users["outsider"]
        own_org = factories.Organization(
            users=[{"name": outsider["name"], "capacity": "editor"}])
        own = factories.Dataset(owner_org=own_org["id"])
        context = {"user": outsider["name"],
                   "package": model.Package.get(own["id"])}

        with pytest.raises(tk.NotAuthorized):
            helpers.call_auth("approval_activity_create", context,
                              package_id=dataset["id"])


class TestReadRecords:

    def test_everyone_may_read_for_a_public_dataset(self, users, dataset):
        for user in users.values():
            assert allowed(
                "approval_activity_read", user, package_id=dataset["id"])

    @pytest.mark.ckan_config(SHOW_STREAM, "false")
    def test_only_logged_in_users_when_the_stream_is_off(self, users, dataset):
        for role, user in users.items():
            assert allowed(
                "approval_activity_read", user, package_id=dataset["id"]
            ) == (role != "anonymous")

    def test_private_dataset(self, users, private_dataset):
        for role, user in users.items():
            assert allowed(
                "approval_activity_read", user,
                package_id=private_dataset["id"]
            ) == (role not in ("outsider", "anonymous"))

    def test_action_checks_the_rights(self, users, private_dataset):
        with pytest.raises(tk.NotAuthorized):
            tk.get_action("approval_activity_read")(
                {"user": users["outsider"]["name"], "session": model.Session},
                {"package_id": private_dataset["id"]})

    def test_stream_page_still_works(self, app, dataset):
        url = f"/dataset/datasetapproval/activity/{dataset['id']}"

        assert app.get(url).status_code == 200


class TestSettings:

    @pytest.mark.parametrize("action", ["save_workflow_options", "workflow"])
    def test_only_sysadmins(self, users, org, action):
        for role, user in users.items():
            assert bool(allowed(action, user)) == (role == "sysadmin")

    @pytest.mark.parametrize("role,status", [
        ("anonymous", 403), ("admin", 403), ("sysadmin", 200)])
    def test_workflow_api(self, app, users, org, role, status):
        response = call_api(app, "workflow", users[role])

        assert response.status_code == status

    def test_save_checks_the_rights(self, users):
        from ckanext.approvalworkflow import actions, db

        context = {"user": users["editor"]["name"],
                   "auth_user_obj": model.User.get(users["editor"]["id"])}
        with pytest.raises(tk.NotAuthorized):
            actions.save_workflow_options(
                context, {"approval_workflow_active": "2"})

        assert db.ApprovalWorkflow.get() is None

    def test_sysadmin_can_still_save_the_form(self, app, users):
        from ckanext.approvalworkflow import db

        response = app.post(
            "/workflow", data={"approval_workflow_active": "2", "save": ""},
            headers=auth(users["sysadmin"]))

        assert response.status_code == 200
        assert db.ApprovalWorkflow.get().approval_workflow_active == "2"


class TestApproveForm:

    def submit(self, app, user, dataset, **data):
        return app.post(f"/dataset/datasetapproval/{dataset['id']}",
                        data=dict(data, **{"approval-notes": "a note"}),
                        headers=auth(user))

    @pytest.mark.parametrize("data", [
        {"action": "published"}, {"action": "pending"}, {"action": ""}, {}])
    def test_other_actions_are_refused(
            self, app, users, private_dataset, data):
        response = self.submit(app, users["admin"], private_dataset, **data)

        assert response.status_code == 400
        assert records() == []

    @pytest.mark.parametrize("action,private", [
        ("approved", False), ("rejected", True)])
    def test_approve_and_reject(
            self, app, users, private_dataset, action, private):
        response = self.submit(
            app, users["admin"], private_dataset, action=action)

        assert response.status_code == 200
        assert [record.status for record in records()] == [action]
        package = model.Package.get(private_dataset["id"])
        assert package.private is private

    @pytest.mark.parametrize("action", ["approved", "rejected"])
    @pytest.mark.parametrize("role", [
        "anonymous", "outsider", "member", "editor"])
    def test_only_admins(self, app, users, dataset, role, action):
        before = model.Package.get(dataset["id"]).metadata_modified

        response = self.submit(app, users[role], dataset, action=action)

        assert response.status_code == 403
        if role == "editor":
            assert "Unauthorized to approve this dataset" in response.body
        assert records() == []
        model.Session.expire_all()
        package = model.Package.get(dataset["id"])
        assert package.private is False
        assert package.metadata_modified == before

    def test_admin_of_another_organization(
            self, app, users, private_dataset):
        editor = users["editor"]
        factories.Organization(
            users=[{"name": editor["name"], "capacity": "admin"}])

        response = self.submit(
            app, editor, private_dataset, action="approved")

        assert response.status_code == 403
        assert records() == []
        assert model.Package.get(private_dataset["id"]).private is True

    def test_sysadmin_can_approve(self, app, users, private_dataset):
        response = self.submit(
            app, users["sysadmin"], private_dataset, action="approved")

        assert response.status_code == 200
        assert [record.status for record in records()] == ["approved"]
        assert model.Package.get(private_dataset["id"]).private is False

    def test_sysadmin_can_approve_without_organization(self, app, users):
        dataset = factories.Dataset()

        response = self.submit(
            app, users["sysadmin"], dataset, action="approved")

        assert response.status_code == 200
        assert [record.status for record in records()] == ["approved"]
