import pytest

import ckan.model as model
from ckan.tests import factories


@pytest.fixture
def org():
    """An organization with an admin and an editor, both with API tokens."""
    admin = factories.UserWithToken()
    editor = factories.UserWithToken()
    organization = factories.Organization(users=[
        {"name": admin["name"], "capacity": "admin"},
        {"name": editor["name"], "capacity": "editor"},
    ])
    return {"id": organization["id"], "name": organization["name"],
            "admin": admin, "editor": editor}


def activate(mode):
    from ckanext.approvalworkflow.db import ApprovalWorkflow

    workflow = ApprovalWorkflow()
    workflow.active = True
    workflow.approval_workflow_active = mode
    workflow.save()
    return workflow


def auth(user):
    return {"Authorization": user["token"]}


def create_public_dataset(app, user, org):
    response = app.post(
        "/api/3/action/package_create",
        json={"name": "test-dataset", "owner_org": org["id"],
              "private": False},
        headers=auth(user),
    )
    assert response.status_code == 200, response.body
    return response.json["result"]


@pytest.mark.usefixtures("workflow_db")
class TestTables:

    def test_global_settings_are_stored(self):
        from ckanext.approvalworkflow.db import ApprovalWorkflow

        workflow_id = activate("2").id
        model.Session.expire_all()

        stored = ApprovalWorkflow.get()
        assert stored.id == workflow_id
        assert stored.active is True
        assert stored.approval_workflow_active == "2"

    def test_organization_settings_point_to_global_settings(self):
        from ckanext.approvalworkflow.db import ApprovalWorkflowOrganization

        workflow = activate("3")
        org_settings = ApprovalWorkflowOrganization()
        org_settings.organization_id = "some-org"
        org_settings.approval_workflow_id = workflow
        org_settings.save()
        model.Session.expire_all()

        stored = ApprovalWorkflowOrganization.get(organization_id="some-org")
        assert stored.approvalworkflow_id == workflow.id
        assert stored.approval_workflow_id.id == workflow.id

    def test_dataset_record_is_stored(self):
        from ckanext.approvalworkflow.db import ApprovalWorkflowDataset

        record = ApprovalWorkflowDataset()
        record.package_id = "some-dataset"
        record.status = "pending"
        record.save()
        model.Session.expire_all()

        stored = model.Session.query(ApprovalWorkflowDataset).one()
        assert stored.package_id == "some-dataset"
        assert stored.status == "pending"


@pytest.mark.usefixtures("workflow_db")
class TestSettingsPages:

    def test_global_settings_page(self, app):
        response = app.get(
            "/workflow", headers=auth(factories.SysadminWithToken()))

        assert response.status_code == 200
        assert 'id="field-approval-workflow-active"' in response.body

    def test_organization_settings_page(self, app, org):
        activate("3")

        response = app.get(
            f"/organization/approval_workflow/{org['name']}",
            headers=auth(factories.SysadminWithToken()))

        assert response.status_code == 200
        assert 'id="field-org-approval-workflow-active"' in response.body


@pytest.mark.usefixtures("workflow_db")
class TestVisibility:

    def test_dataset_of_editor_is_set_to_private(self, app, org):
        activate("2")

        assert create_public_dataset(app, org["editor"], org)["private"] is True

    def test_dataset_of_organization_admin_stays_public(self, app, org):
        activate("2")

        assert create_public_dataset(app, org["admin"], org)["private"] is False

    def test_dataset_of_editor_stays_public_without_workflow(self, app, org):
        assert create_public_dataset(app, org["editor"], org)["private"] is False
