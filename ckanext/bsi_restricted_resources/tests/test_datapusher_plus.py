import json

import pytest
from ckan.tests import helpers
from ckanext.bsi_restricted_resources.tests.access_scenario_helpers import (
    ACCESS_PARAMETERS,
    create_url_with_headers,
)
from ckanext.bsi_restricted_resources.types import ResourceAccessLevel, UserType


pytestmark = [
    pytest.mark.ckan_config(
        "ckan.plugins",
        "mwlr_datastore bsi_restricted_resources tracking scheming_datasets activity datastore datapusher_plus",
    ),
    pytest.mark.ckan_config(
        "scheming.dataset_schemas",
        "ckanext.mwlr_datastore:scheming/dataset_with_restricted_resources.yaml",
    ),
    pytest.mark.ckan_config("SSL_VERIFY", True),
    pytest.mark.ckan_config("ckanext.datapusher_plus.qsv_bin", "/usr/bin/qsvdp"),
    pytest.mark.ckan_config("ckanext.datapusher_plus.file_bin", "/usr/bin/file"),
]


@pytest.fixture(autouse=True)
def datapusher_test_setup(activity_db_test_setup, migrate_db_for, monkeypatch):
    from ckanext.datapusher_plus.plugin import (
        DatapusherPlusPlugin,
    )  # Have to do the import after the pytest ckan_config has been applied

    migrate_db_for("datapusher_plus")

    # Prevent test resource creation from starting a real background job.
    monkeypatch.setattr(
        DatapusherPlusPlugin,
        "_submit_to_datapusher",
        lambda self, resource: None,
    )


@pytest.fixture
def imported_resource(access_scenario):
    resource_id = access_scenario["resource"]["id"]
    actor = {"user": access_scenario["dataset_creator_user_id"]}

    helpers.call_action(
        "datastore_create",
        context=actor.copy(),
        resource_id=resource_id,
        force=True,
        fields=[{"id": "test_value", "type": "text", "info": {"label": "restricted-field-label"}}],
        records=[{"test_value": "restricted-row"}],
        calculate_record_count=False,
    )

    yield resource_id

    # Remove the resource view, as this isn't handled by clean_db.
    # Datapusher+ content is stored in the 'datastore_default' db, rather than the ckan one.
    helpers.call_action(
        "datastore_delete",
        context=actor.copy(),
        resource_id=resource_id,
        force=True,
    )


@pytest.mark.parametrize(
    ACCESS_PARAMETERS,
    [
        pytest.param(
            UserType.MEMBER,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="member-cannot-see-restricted-job",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="creator-can-see-restricted-job",
        ),
    ],
)
def test_datapusher_status_protects_job_details(app, access_scenario, monkeypatch):
    from ckanext.datapusher_plus.logic import (
        action as dp_action,
    )  # Have to do the import after the pytest ckan_config has been applied

    resource_id = access_scenario["resource"]["id"]
    job_id = "test-job"
    log_message = "synthetic job log"

    helpers.call_action(
        "task_status_update",
        context={"user": access_scenario["dataset_creator_user_id"]},
        entity_id=resource_id,
        entity_type="resource",
        task_type="datapusher_plus",
        key="datapusher_plus",
        state="complete",
        value=json.dumps({"job_id": job_id}),
        error="{}",
    )

    monkeypatch.setattr(
        dp_action,
        "get_job_details",
        lambda requested_id: {
            "job_id": requested_id,
            "logs": [{"message": log_message}],
        },
    )

    action_url, headers = create_url_with_headers(access_scenario["user"], "datapusher_status", resource_id=resource_id)
    response = app.get(
        action_url,
        headers=headers,
    )

    if access_scenario["user_has_resource_access"]:
        assert response.status_code == 200
        assert response.json["success"] is True
        assert log_message in response.text
    else:
        assert response.status_code == 403
        assert log_message not in response.text


@pytest.mark.parametrize(
    ACCESS_PARAMETERS,
    [
        pytest.param(
            UserType.ANONYMOUS,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="anonymous-user-restricted-to-editors-resource-denied",
        ),
        pytest.param(
            UserType.MEMBER,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="member-restricted-to-collection-members-resource-denied",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="dataset-creator-restricted-to-editors-resource-allowed",
        ),
    ],
)
@pytest.mark.parametrize("endpoint", ["datastore_search", "datastore_info"])
def test_imported_resource_access_in_datastore_search(app, access_scenario, imported_resource, endpoint):

    action_url, headers = create_url_with_headers(access_scenario["user"], endpoint, resource_id=imported_resource)
    response = app.get(
        action_url,
        headers=headers,
    )

    if access_scenario["user_has_resource_access"]:
        assert response.status_code == 200
        if endpoint == "datastore_info":
            assert "restricted-field-label" in response.text
        if endpoint == "datastore_search":
            assert response.json["result"]["records"][0]["test_value"] == ("restricted-row")
    else:
        assert response.status_code == 403
        assert "restricted-field-label" not in response.text
        assert "restricted-row" not in response.text


@pytest.mark.parametrize(
    ACCESS_PARAMETERS,
    [
        pytest.param(
            UserType.MEMBER,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="member-denied",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="creator-allowed",
        ),
    ],
)
def test_datapusher_task_status_show_masks_error(app, access_scenario):
    resource_id = access_scenario["resource"]["id"]
    sensitive_error = "synthetic-restricted-url"

    # Create a datapusher_plus task in an error state containing a sensitive error message.
    helpers.call_action(
        "task_status_update",
        context={"user": access_scenario["dataset_creator_user_id"]},
        entity_id=resource_id,
        entity_type="resource",
        task_type="datapusher_plus",
        key="datapusher_plus",
        state="error",
        value="{}",
        error=json.dumps({"message": sensitive_error}),
    )

    # Test lookup by entity ID with task type and key.
    # There's also a lookup just by the Datapusher task ID, but I think just testing the entity_id one is fine.
    params = {
        "entity_id": resource_id,
        "task_type": "datapusher_plus",
        "key": "datapusher_plus",
    }

    url, headers = create_url_with_headers(access_scenario["user"], "task_status_show", **params)
    response = app.get(url, headers=headers)

    assert response.status_code == 200

    if access_scenario["user_has_resource_access"]:
        assert sensitive_error in response.text
    else:
        assert sensitive_error not in response.text


# datastore_search_sql is disabled by default.
# I added this test so if datastore_search_SQL is enabled, we can check the resource access restrictions.
@pytest.mark.ckan_config("ckan.datastore.sqlsearch.enabled", True)
@pytest.mark.parametrize(
    ACCESS_PARAMETERS,
    [
        pytest.param(
            UserType.MEMBER,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="user-member-restrict-to-editors-denied",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="user-dataset-creator-restrict-to-editors-allowed",
        ),
    ],
)
def test_datastore_sql_conforms_to_expected_resource_access(app, access_scenario, imported_resource):
    sql = f'SELECT "test_value" FROM "{imported_resource}"'
    url, headers = create_url_with_headers(access_scenario["user"], "datastore_search_sql", sql=sql)
    response = app.get(url, headers=headers)

    if access_scenario["user_has_resource_access"]:
        assert response.status_code == 200
        assert response.json["result"]["records"][0]["test_value"] == "restricted-row"
    else:
        assert response.status_code == 403
        assert "restricted-row" not in response.text
