import pytest
from ckanext.bsi_restricted_resources.types import ResourceAccessLevel, UserType
from ckanext.bsi_restricted_resources.tests.access_scenario_helpers import ACCESS_PARAMETERS, create_url_with_headers

pytestmark = [
    pytest.mark.ckan_config(
        "ckan.plugins",
        "mwlr_datastore bsi_restricted_resources tracking scheming_datasets activity",
    ),
    pytest.mark.ckan_config(
        "scheming.dataset_schemas",
        "ckanext.mwlr_datastore:scheming/dataset_with_restricted_resources.yaml",
    ),
]


@pytest.mark.parametrize(
    ACCESS_PARAMETERS,
    [
        pytest.param(
            UserType.ANONYMOUS,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="anonymous-cannot-search-restricted-description",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="creator-can-search-restricted-description",
        ),
    ],
)
@pytest.mark.parametrize("search_field", ["res_description", None])
def test_package_search_respects_restricted_description(app, access_scenario, search_field):
    resource = access_scenario["resource"]
    dataset_id = access_scenario["dataset"]["id"]

    # Test both a field-specific search and the normal full-text search.
    phrase = f'"{resource["description"]}"'
    query = f"{search_field}:{phrase}" if search_field else phrase

    url, headers = create_url_with_headers(access_scenario["user"], "package_search")
    response = app.post(
        url,
        headers=headers,
        json={"q": query, "fq": f'id:"{dataset_id}"'},
    )

    assert response.status_code == 200
    assert response.json["success"] is True

    result = response.json["result"]

    if access_scenario["user_has_resource_access"]:
        assert result["count"] == 1
        assert result["results"][0]["id"] == dataset_id
    else:
        assert result["count"] == 0
        assert result["results"] == []


@pytest.mark.parametrize(
    ACCESS_PARAMETERS,
    [
        pytest.param(
            UserType.ANONYMOUS,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="anonymous-user-cannot-see-restricted-url-facet",
        ),
        pytest.param(
            UserType.DATASET_CREATOR,
            False,
            ResourceAccessLevel.RESTRICT_TO_EDITORS,
            id="creator-cannot-see-restricted-url-facet",
        ),
    ],
)
def test_package_search_suppresses_resource_facets(app, access_scenario):
    dataset = access_scenario["dataset"]
    resource_url = access_scenario["resource"]["url"]

    url, headers = create_url_with_headers(access_scenario["user"], "package_search")
    response = app.post(
        url,
        headers=headers,
        json={
            "q": f'id:"{dataset["id"]}"',
            "rows": 0,
            "facet.field": ["res_url", "organization"],
        },
    )

    assert response.status_code == 200
    assert response.json["success"] is True

    result = response.json["result"]
    assert result["count"] == 1
    assert resource_url not in response.text

    assert "res_url" not in result["facets"]
    assert "res_url" not in result["search_facets"]
    assert "res_url" in result["masked_facet_fields"]

    assert result["search_facets"]["organization"]["items"]
