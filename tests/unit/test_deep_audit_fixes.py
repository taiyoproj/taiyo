"""Regression tests for deep-audit bugs and performance fixes."""

import httpx
import pytest
from httpx import Response
from pydantic import Field, SecretStr

import taiyo
from taiyo import (
    AsyncSolrClient,
    BBoxQueryParser,
    Formatter,
    GeoFilterQueryParser,
    KNNQueryParser,
    KNNTextToVectorQueryParser,
    OAuth2Auth,
    RangeInclude,
    RangeMethod,
    RangeOther,
    SolrClient,
    SolrDocument,
    SolrFacetResult,
    StandardParser,
    VectorSimilarityQueryParser,
)
from taiyo.client.base import BaseSolrClient
from taiyo.schema import Filter


def test_top_level_exports_include_bbox_and_enums() -> None:
    assert BBoxQueryParser is taiyo.BBoxQueryParser
    assert RangeInclude.LOWER.value == "lower"
    assert RangeOther.BEFORE.value == "before"
    assert RangeMethod.DV.value == "dv"
    assert Formatter.SIMPLE.value == "simple"


def test_enum_serialization_in_query_params() -> None:
    params = (
        StandardParser(query="*:*")
        .facet(
            fields=["cat"],
            sort="count",
            method="enum",
            range_field=["price"],
            range_start={"price": "0"},
            range_end={"price": "100"},
            range_gap={"price": "10"},
            range_include=["lower"],
            range_other=["before"],
            range_method="dv",
        )
        .highlight(
            fields=["title"],
            method="unified",
            encoder="html",
            bs_type="SENTENCE",
            formatter="simple",
            fragmenter="gap",
            frag_list_builder="simple",
            fragments_builder="default",
        )
        .build()
    )
    encoded = dict(httpx.QueryParams(params).multi_items())
    assert encoded["facet.sort"] == "count"
    assert encoded["facet.method"] == "enum"
    assert encoded["f.price.facet.range.start"] == "0"
    assert encoded["f.price.facet.range.end"] == "100"
    assert encoded["f.price.facet.range.gap"] == "10"
    assert encoded["facet.range.include"] == "lower"
    assert encoded["facet.range.other"] == "before"
    assert encoded["facet.range.method"] == "dv"
    assert encoded["hl.method"] == "unified"
    assert encoded["hl.encoder"] == "html"
    assert encoded["hl.bs.type"] == "SENTENCE"
    assert encoded["hl.formatter"] == "simple"
    assert encoded["hl.fragmenter"] == "gap"
    assert encoded["hl.fragListBuilder"] == "simple"
    assert encoded["hl.fragmentsBuilder"] == "default"


def test_duplicate_config_calls_merge_lists() -> None:
    params = (
        StandardParser(query="*:*")
        .facet(fields=["a"], mincount=1)
        .facet(fields=["b"], limit=5)
        .build()
    )
    assert params["facet.field"] == ["a", "b"]
    assert params["facet.mincount"] == 1
    assert params["facet.limit"] == 5


def test_bbox_parser_does_not_leak_raw_fields() -> None:
    params = BBoxQueryParser(
        bbox_field="loc",
        predicate="Contains",
        envelope=[-10, 20, 15, 10],
        score="overlapRatio",
    ).build()
    assert list(params.keys()) == ["q"]


def test_geofilt_parser_excludes_filter_type_and_preserves_filters() -> None:
    params = GeoFilterQueryParser(
        spatial_field="loc",
        center_point=[1.0, 2.0],
        radial_distance=5.0,
        filter_type="bbox",
        filters=["inStock:true"],
    ).build()
    assert "filter_type" not in params
    assert params["fq"] == ["inStock:true", "{!bbox sfield=loc pt=1.0,2.0 d=5.0}"]


def test_dense_parsers_omit_none_and_quote_prefilter() -> None:
    t2v = KNNTextToVectorQueryParser(field="vec", text="hello").build()
    assert "model=" not in t2v["q"]
    assert t2v["q"] == "{!knn_text_to_vector topK=10 f=vec}hello"

    vs = VectorSimilarityQueryParser(field="vec", vector=[0.1, 0.2]).build()
    assert "minTraverse=" not in vs["q"]
    assert "minReturn=" not in vs["q"]
    assert vs["q"] == "{!vectorSimilarity f=vec}[0.1,0.2]"

    knn = KNNQueryParser(
        field="vec",
        vector=[0.1, 0.2],
        pre_filter=["price:[0 TO 100]", "cat:books"],
    ).build()
    assert "preFilter='price:[0 TO 100]'" in knn["q"]
    assert "preFilter=cat:books" in knn["q"]


def test_range_facet_preserves_none_bounds() -> None:
    res = SolrFacetResult.from_response(
        {
            "facet_counts": {
                "facet_ranges": {
                    "price": {
                        "counts": ["0", 2],
                        "gap": 10,
                        "start": 0,
                        "end": 100,
                        "before": None,
                        "after": None,
                        "between": 2,
                    }
                }
            }
        }
    )
    assert res is not None
    assert res.ranges["price"].before is None
    assert res.ranges["price"].after is None
    assert res.ranges["price"].between == 2


def test_multi_field_grouping_does_not_duplicate_docs_or_double_count() -> None:
    class Doc(SolrDocument):
        doc_id: str = Field(alias="id")

    raw = {
        "responseHeader": {"status": 0, "QTime": 1},
        "grouped": {
            "author": {
                "matches": 2,
                "groups": [
                    {
                        "groupValue": "a",
                        "doclist": {"numFound": 1, "start": 0, "docs": [{"id": "1"}]},
                    },
                    {
                        "groupValue": "b",
                        "doclist": {"numFound": 1, "start": 0, "docs": [{"id": "2"}]},
                    },
                ],
            },
            "genre": {
                "matches": 2,
                "groups": [
                    {
                        "groupValue": "x",
                        "doclist": {
                            "numFound": 2,
                            "start": 0,
                            "docs": [{"id": "1"}, {"id": "2"}],
                        },
                    },
                ],
            },
        },
    }
    res = BaseSolrClient._build_search_response(raw, Doc)
    assert res.num_found == 2
    assert [d.doc_id for d in res.docs] == ["1", "2"]


def test_v2_api_url_preserves_proxy_subpath() -> None:
    client = SolrClient("https://proxy.example.com/custom/solr")
    assert (
        client._build_url("/api/collections")
        == "https://proxy.example.com/custom/api/collections"
    )
    assert (
        client._build_url("/api/collections/books")
        == "https://proxy.example.com/custom/api/collections/books"
    )


def test_search_auto_switches_to_post_for_large_knn_vector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = SolrClient("http://localhost:8983/solr", collection="vecs")
    captured: dict = {}

    def mock_request(*args, **kwargs):
        captured.update(kwargs)
        req = httpx.Request(kwargs["method"], kwargs["url"], data=kwargs.get("data"))
        resp = Response(
            200,
            json={
                "responseHeader": {"status": 0, "QTime": 1},
                "response": {"numFound": 0, "start": 0, "docs": []},
            },
        )
        resp._request = req
        return resp

    monkeypatch.setattr(client._client, "request", mock_request)
    client.search(KNNQueryParser(field="emb", vector=[0.123456] * 768, top_k=10))
    assert captured["method"] == "POST"
    assert "data" in captured and captured["data"] is not None
    assert captured["params"] is None


def test_add_batch_size_chunks_and_commits_last_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = SolrClient("http://localhost:8983/solr", collection="books")
    calls: list[dict] = []

    def mock_request(*args, **kwargs):
        calls.append(kwargs)
        req = httpx.Request("POST", kwargs["url"], json=kwargs["json"])
        resp = Response(200, json={"responseHeader": {"status": 0}})
        resp._request = req
        return resp

    monkeypatch.setattr(client._client, "request", mock_request)
    docs = [{"id": str(i)} for i in range(5)]
    client.add(docs, commit=True, batch_size=2)
    assert len(calls) == 3
    assert [len(c["json"]) for c in calls] == [2, 2, 1]
    assert calls[0]["params"] == {}
    assert calls[1]["params"] == {}
    assert calls[2]["params"] == {"commit": "true"}


def test_delete_combined_multi_ids_and_query_sends_two_valid_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = SolrClient("http://localhost:8983/solr", collection="books")
    calls: list[dict] = []

    def mock_request(*args, **kwargs):
        calls.append(kwargs)
        req = httpx.Request("POST", kwargs["url"], json=kwargs["json"])
        resp = Response(200, json={"responseHeader": {"status": 0}})
        resp._request = req
        return resp

    monkeypatch.setattr(client._client, "request", mock_request)
    client.delete(ids=["a", "b"], query="status:archived", commit=True)
    assert len(calls) == 2
    assert calls[0]["json"] == {"delete": ["a", "b"]}
    assert calls[0]["params"] == {}
    assert calls[1]["json"] == {"delete": {"query": "status:archived"}}
    assert calls[1]["params"] == {"commit": "true"}


def test_delete_combined_single_item_list_unwraps_id() -> None:
    cmd = BaseSolrClient._build_delete_command(query="status:archived", ids=["a"])
    assert cmd == {"query": "status:archived", "id": "a"}


def test_oauth2_auth_uses_secret_str_and_expires() -> None:
    auth = OAuth2Auth(
        "cid", "csecret", "https://auth.example.com/token", refresh_margin=30
    )
    auth._store_token({"access_token": "tok-1", "expires_in": 3600})
    assert isinstance(auth.access_token, SecretStr)
    assert auth._is_token_valid() is True
    auth._store_token({"access_token": "tok-2", "expires_in": 10})
    assert auth._is_token_valid() is False


@pytest.mark.asyncio
async def test_async_client_defers_oauth2_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth = OAuth2Auth("cid", "csecret", "https://auth.example.com/token")
    called = {"count": 0}

    async def fake_aget_token(*, timeout=10.0, verify=True):
        called["count"] += 1
        return auth._store_token({"access_token": "async-tok", "expires_in": 3600})

    monkeypatch.setattr(auth, "aget_access_token", fake_aget_token)
    async with AsyncSolrClient(
        "http://localhost:8983/solr", auth=auth, collection="books"
    ) as client:
        assert called["count"] == 0

        async def mock_request(*args, **kwargs):
            req = httpx.Request("GET", kwargs["url"])
            resp = Response(
                200,
                json={
                    "responseHeader": {"status": 0, "QTime": 1},
                    "response": {"numFound": 0, "start": 0, "docs": []},
                },
            )
            resp._request = req
            return resp

        monkeypatch.setattr(client._client, "request", mock_request)
        await client.search("*:*")
        assert called["count"] == 1
        assert client._client.headers["Authorization"] == "Bearer async-tok"


def test_filter_to_dict_omits_none_extra() -> None:
    f = Filter(name="stop", words="stopwords.txt", unused=None)
    assert f.build("json") == {"name": "stop", "words": "stopwords.txt"}
