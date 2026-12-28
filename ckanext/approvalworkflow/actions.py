from ckan.common import g
import ckan.plugins.toolkit as toolkit
import ckanext.approvalworkflow.db as db
import ckan.logic as logic
import ckan.model as model
import datetime
import logging
from ckan.common import _ # noqa
from ckan.model.types import make_uuid
from ckanext.approvalworkflow.db import ApprovalWorkflowDataset

ValidationError = toolkit.ValidationError
asbool = toolkit.asbool
NotFound = logic.NotFound
log = logging.getLogger(__name__)
get_action = logic.get_action


def workflow(context, data_dict):
    toolkit.check_access('workflow', context, data_dict)


def save_workflow_options(context, data_dict):
    toolkit.check_access('save_workflow_options', context, data_dict)
    aw_active = toolkit.get_or_bust(data_dict, 'approval_workflow_active')
    if aw_active not in ('1', '2', '3'):
        raise ValidationError(
            {'approval_workflow_active': [toolkit._('Must be 1, 2 or 3')]})

    # session = context.get('session')
    userobj = context.get("auth_user_obj", None)
    # model = context.get("model")

    if not userobj:
        raise NotFound(toolkit._('User not found'))

    db_model = db.ApprovalWorkflow().get()

    if not db_model:
        db_model = db.ApprovalWorkflow()

    if aw_active != '1':
        db_model.active = True
        db_model.approval_workflow_active = aw_active
        db_model.deactivate_edit = bool(data_dict.get("ckan.edit-button"))

        if aw_active == '3':
            db_model.active_per_organization = True
        else:
            db_model.active_per_organization = False
    else:
        db_model.active = False
        db_model.approval_workflow_active = aw_active
        db_model.active_per_organization = False
        db_model.deactivate_edit = False

        # find Organizations
        aw_org_model = (
            db.ApprovalWorkflowOrganization.approval_workflow_organization(
                approvalworkflow_id=db_model.id
                )
        )

        if aw_org_model:
            for org in aw_org_model:
                org.active = False
                org.deactivate_edit = False
                org.org_approval_workflow_active = aw_active
                org.save()

    db_model.save()
    return


def save_org_workflow_options(self, context, data_dict):
    userobj = context.get("auth_user_obj", None)
    organization = data_dict['organization']

    if not userobj:
        raise NotFound(toolkit._('User not found'))

    approval_workflow = db.ApprovalWorkflow().get()

    if approval_workflow:

        db_model = db.ApprovalWorkflowOrganization.get(organization_id=organization)

        if not db_model:
            db_model = db.ApprovalWorkflowOrganization()

        aw_active = data_dict.get("approval_workflow_active")

        if aw_active == '2':
            db_model.active = True
            db_model.approval_workflow_id = approval_workflow
            db_model.organization_id = organization
            db_model.org_approval_workflow_active = aw_active
            db_model.deactivate_edit = bool(data_dict.get("ckan.edit-button"))
        else:
            db_model.active = False
            db_model.approval_workflow_id = approval_workflow
            db_model.org_approval_workflow_active = aw_active
            db_model.organization_id = organization
            db_model.deactivate_edit = False

        db_model.save()
    return


def _get_package_id(id_or_name):
    # CKAN does not call the auth functions, and their check, for sysadmins
    package = model.Package.get(id_or_name)
    if not package:
        raise NotFound(toolkit._('Dataset not found'))
    return package.id


def approval_activity_create(context, data_dict):
    toolkit.check_access('approval_activity_create', context, data_dict)
    package_id, status = toolkit.get_or_bust(
        data_dict, ['package_id', 'submitted_action'])
    if status not in ('pending', 'approved', 'rejected'):
        raise ValidationError({'submitted_action': [
            toolkit._('Must be pending, approved or rejected')]})
    package_id = _get_package_id(package_id)

    session = context.get('session')
    if g.userobj:
        user_id = g.userobj.id
    else:
        user_id = 'not logged in'

    try:
        activity_workflow_dataset = ApprovalWorkflowDataset()
        activity_workflow_dataset.id = make_uuid()
        activity_workflow_dataset.package_id = package_id
        activity_workflow_dataset.user_id = user_id
        activity_workflow_dataset.timestamp = (
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            )
        activity_workflow_dataset.status = status
        activity_workflow_dataset.approval_notes = (
            data_dict.get('approval-notes') or '')
        session.add(activity_workflow_dataset)
        session.commit()

    except Exception as e:
        log.error(f"Error saving approval workflow dataset: {e}")
        session.rollback()
        raise

    return


def approval_activity_read(context, data_dict):
    toolkit.check_access('approval_activity_read', context, data_dict)
    package_id = _get_package_id(
        toolkit.get_or_bust(data_dict, 'package_id'))

    session = context.get("session")

    approval_stream = (
        session.query(ApprovalWorkflowDataset)
        .filter_by(package_id=package_id)
        .order_by(ApprovalWorkflowDataset.timestamp.desc())
        .all()
    )

    return [db.table_dictize(record, context) for record in approval_stream]
