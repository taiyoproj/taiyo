"""Regression tests for client, parser, schema, and packaging fixes."""

import httpx
import pytest
from httpx import Response

import taiyo
from taiyo import AsyncSolrClient, SolrClient, SolrError
from taiyo.parsers import ExtendedDisMaxQueryParser
from taiyo.schema import Analyzer, CopyField, Filter, Schema, SolrField, SolrFieldType


def test_package_version_matches_metadata() -> None:
    from importlib.metadata import version

    assert taiyo.__version__ == version("taiyo")


def test_sync_client_collection_init_and_dict_add(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = SolrClient("http://localhost:8983/solr", collection="books")
    assert client.collection == "books"

    captured: dict = {}

    def mock_request(*args, **kwargs):
        captured.update(kwargs)
        req = httpx.Request("POST", kwargs["url"], json=kwargs["json"])
        resp = Response(200, json={"responseHeader": {"status": 0}})
        resp._request = req
        return resp

    monkeypatch.setattr(client._client, "request", mock_request)
    res = client.add({"id": "1", "title": "1984"})
    assert res["responseHeader"]["status"] == 0
    assert captured["url"] == "http://localhost:8983/solr/books/update/json/docs"
    assert captured["json"] == [{"id": "1", "title": "1984"}]


def test_sync_client_add_wraps_http_errors_in_solr_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = SolrClient("http://localhost:8983/solr", collection="books")

    def mock_request(*args, **kwargs):
        req = httpx.Request("POST", kwargs["url"])
        resp = Response(400, json={"error": {"msg": "bad doc"}})
        resp._request = req
        return resp

    monkeypatch.setattr(client._client, "request", mock_request)
    with pytest.raises(SolrError) as exc_info:
        client.add({"id": "bad"})
    assert exc_info.value.status_code == 400
    assert exc_info.value.response == {"error": {"msg": "bad doc"}}


def test_sync_client_add_requires_collection() -> None:
    client = SolrClient("http://localhost:8983/solr")
    with pytest.raises(ValueError, match="collection"):
        client.add({"id": "1"})


@pytest.mark.asyncio
async def test_async_client_collection_init_and_add_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with AsyncSolrClient(
        "http://localhost:8983/solr", collection="books"
    ) as client:
        assert client.collection == "books"

        async def mock_request(*args, **kwargs):
            assert kwargs["url"] == "http://localhost:8983/solr/books/update/json/docs"
            req = httpx.Request("POST", kwargs["url"])
            resp = Response(500, json={"error": {"msg": "boom"}})
            resp._request = req
            return resp

        monkeypatch.setattr(client._client, "request", mock_request)
        with pytest.raises(SolrError) as exc_info:
            await client.add({"id": "1"})
        assert exc_info.value.status_code == 500


def test_build_search_params_does_not_mutate_dict() -> None:
    original = {"q": "solr", "rows": 5}
    params = SolrClient._build_search_params(original, start=10)
    assert original == {"q": "solr", "rows": 5}
    assert params == {"q": "solr", "rows": 5, "start": 10, "wt": "json"}


def test_edismax_aliases_and_ngram_serialization() -> None:
    parser = ExtendedDisMaxQueryParser(
        query="apache solr",
        split_on_whitespace=False,
        phrase_fields_bigram={"title": 2.0, "body": 1.0},
        phrase_slop_bigram=1,
        phrase_fields_trigram={"title": 3.0},
        phrase_slop_trigram=2,
        user_fields=["title", "body"],
    )
    params = parser.build()
    assert params["sow"] is False
    assert params["pf2"] == "title^2.0 body^1.0"
    assert params["ps2"] == 1
    assert params["pf3"] == "title^3.0"
    assert params["ps3"] == 2
    assert params["uf"] == ["title", "body"]


def test_schema_xml_escaping() -> None:
    field_type = SolrFieldType(
        name="html_clean",
        solr_class="solr.TextField",
        analyzer=Analyzer(
            filters=[
                Filter(
                    name="patternReplace",
                    pattern="(<[^>]*>)",
                    replacement="&amp;",
                )
            ]
        ),
    )
    schema = Schema(
        name='my "schema" & more',
        uniqueKey="id",
        fieldTypes=[field_type],
        fields=[SolrField(name="id", type="string")],
        copyFields=[CopyField(source="a&b", dest="c")],
    )
    import xml.etree.ElementTree as ET

    xml = schema.build(format="xml")
    root = ET.fromstring(xml)
    assert root.attrib["name"] == 'my "schema" & more'
    assert 'pattern="(&lt;[^&gt;]*&gt;)"' in xml
    assert 'replacement="&amp;amp;"' in xml
    assert 'source="a&amp;b"' in xml
