import ckan.plugins.toolkit as toolkit

from ckanext.approvalworkflow import helpers


def workflow(context, data_dict):
    # Only sysadmins: CKAN does not call auth functions for them
    return {'success': False,
            'msg': toolkit._('You are not authorized to read this page')}


def save_workflow_options(context, data_dict):
    # Only sysadmins: CKAN does not call auth functions for them
    return {'success': False,
            'msg': toolkit._('Only sysadmins can change the approval workflow')}


def _check_package(action, context, package_id):
    """Use CKAN's own check of the dataset.

    It gets a new context: CKAN would use a dataset from the old one,
    whatever the package_id is.
    """
    try:
        toolkit.check_access(
            action, {'user': context.get('user')}, {'id': package_id})
    except toolkit.NotAuthorized as e:
        return {'success': False, 'msg': e.message}
    return {'success': True}


def approval_activity_create(context, data_dict):
    package_id = toolkit.get_or_bust(data_dict, 'package_id')
    return _check_package('package_update', context, package_id)


@toolkit.auth_allow_anonymous_access
def approval_activity_read(context, data_dict):
    if not context.get('user') and not helpers.show_approval_stream():
        return {'success': False,
                'msg': toolkit._('Log in to see the approval stream')}
    package_id = toolkit.get_or_bust(data_dict, 'package_id')
    return _check_package('package_show', context, package_id)
