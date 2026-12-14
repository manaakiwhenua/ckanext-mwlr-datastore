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


RESOURCE_UPDATE_PERMISSION_CASES = [
    pytest.param(
        UserType.MEMBER,
        False,
        ResourceAccessLevel.RESTRICT_TO_EDITORS,
        False,
        id="member-cannot-read-or-update",
    ),
    pytest.param(
        UserType.MEMBER,
        False,
        ResourceAccessLevel.RESTRICT_TO_COLLECTION_MEMBERS,
        False,
        id="member-can-read-but-not-update",
    ),
    pytest.param(
        UserType.DATASET_CREATOR,
        False,
        ResourceAccessLevel.RESTRICT_TO_EDITORS,
        True,
        id="creator-can-read-and-update",
    ),
]

RESOURCE_UPDATE_PERMISSION_PARAMETERS = "user_type, dataset_is_private, resource_access_level, can_update_resource"


@pytest.mark.parametrize(RESOURCE_UPDATE_PERMISSION_PARAMETERS, RESOURCE_UPDATE_PERMISSION_CASES)
def test_datapusher_status_requires_update_permission(app, access_scenario, can_update_resource, monkeypatch):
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

    # Confirm the read permission separately from the datapusher_status permission - datapusher_status requires resource_update permission.
    read_url, headers = create_url_with_headers(access_scenario["user"], "resource_show", id=resource_id)
    read_response = app.get(read_url, headers=headers)
    assert read_response.status_code == (200 if access_scenario["user_has_resource_access"] else 403)

    datapusher_status_url, headers = create_url_with_headers(
        access_scenario["user"], "datapusher_status", resource_id=resource_id
    )
    response = app.get(
        datapusher_status_url,
        headers=headers,
    )

    if can_update_resource:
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
            id="anonymous-user-restricted-to-editors-access-denied",
        ),
        pytest.param(
            UserType.MEMBER,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="member-restricted-to-collection-members-access-denied",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="dataset-creator-restricted-to-editors-access-allowed",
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
            UserType.ANONYMOUS,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="anonymous-user-restrict-to-editors-access-denied",
        ),
        pytest.param(
            UserType.MEMBER,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="member-user-restrict-to-editors-access-denied",
        ),
        pytest.param(
            UserType.MEMBER,
            False,
            ResourceAccessLevel.RESTRICT_TO_COLLECTION_MEMBERS,
            id="member-user-restrict-to-collection-members-access-allowed",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="creator-user-restrict-to-editors-access-allowed",
        ),
    ],
)
def test_datapusher_task_status_protects_error_and_value(app, access_scenario):

    resource_id = access_scenario["resource"]["id"]
    task = helpers.call_action(
        "task_status_update",
        context={"user": access_scenario["dataset_creator_user_id"]},
        entity_id=resource_id,
        entity_type="resource",
        task_type="datapusher_plus",
        key="datapusher_plus",
        state="error",
        value=json.dumps({"detail": "sensitive-value"}),
        error=json.dumps({"message": "sensitive-error"}),
    )
    params = {"id": task["id"]}

    url, headers = create_url_with_headers(access_scenario["user"], "task_status_show", **params)
    response = app.get(url, headers=headers)

    assert response.status_code == 200
    assert response.json["success"] is True

    result = response.json["result"]

    if access_scenario["user_has_resource_access"]:
        assert json.loads(result["error"])["message"] == "sensitive-error"
        assert json.loads(result["value"])["detail"] == "sensitive-value"
    else:
        assert json.loads(result["error"]) == {"message": "Potentially sensitive error has been masked."}
        assert json.loads(result["value"]) == {"message": "Potentially sensitive value has been masked"}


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
            id="user-member-restrict-to-editors-access-denied",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="user-dataset-creator-restrict-to-editors-access-allowed",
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


@pytest.mark.parametrize(
    ACCESS_PARAMETERS,
    [
        pytest.param(
            UserType.ANONYMOUS,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="anonymous-user-restrict-to-editors-access-denied",
        ),
        pytest.param(
            UserType.MEMBER,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="member-user-restrict-to-editors-access-denied",
        ),
        pytest.param(
            UserType.MEMBER,
            False,
            ResourceAccessLevel.RESTRICT_TO_COLLECTION_MEMBERS,
            id="member-user-restrict-to-collection-members-access-allowed",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="creator-user-restrict-to-editors-access-allowed",
        ),
    ],
)
def test_datastore_dump_respects_resource_access(app, access_scenario, imported_resource):
    user = access_scenario["user"]
    headers = {"Authorization": user["token"]} if user else {}

    response = app.get(
        f"/datastore/dump/{imported_resource}?format=json",
        headers=headers,
    )

    if access_scenario["user_has_resource_access"]:
        assert response.status_code == 200
        assert "restricted-row" in response.text
    else:
        assert response.status_code == 404
        assert "restricted-row" not in response.text
