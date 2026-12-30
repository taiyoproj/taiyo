<p align="center">
  <img src="docs/assets/logo.png" alt="Taiyo logo" width="100" />
</p>

<h1 align="center">Taiyo</h1>

<p align="center">
  Modern Python client for Apache Solr with type safety and async support, built with httpx and Pydantic.
</p>
<p align="center">
<a href="https://pypi.org/project/taiyo/">
    <img src="https://badge.fury.io/py/taiyo.svg" >
</a>
<a href="https://github.com/taiyoproj/taiyo/actions">
    <img src="https://github.com/taiyoproj/taiyo/actions/workflows/unit-tests.yaml/badge.svg">
</a>
<a href="https://github.com/taiyoproj/taiyo/actions">
    <img src="https://github.com/taiyoproj/taiyo/actions/workflows/integration-tests.yml/badge.svg">
</a>
</p>

---

- Shared sync and async client APIs for consistent developer experience
- Query parsers for standard, dismax, edismax, spatial, and dense vector search with full IDE support. Serializes into standard HTTP query parameters for compatibility with other clients.
- Supports grouping, faceting, highlighting, and more-like-this features defined with a Pythonic syntax either as config objects or in pandas-like method chains
- Schema utilities for defining fields, types, and copy-field rules for indexing
- Authentication support for Basic, Bearer, and OAuth2

## Installation

```bash
pip install taiyo
# or with uv
uv add taiyo
```

## Quick Start

```python
from taiyo import SolrClient, SolrDocument
from taiyo.parsers import ExtendedDisMaxQueryParser


class Book(SolrDocument):
    title: str
    author: str
    year: int | None = None


with SolrClient("http://localhost:8983/solr", collection="books") as client:
    client.add(Book(title="1984", author="George Orwell", year=1949))

    query = ExtendedDisMaxQueryParser(
        query="orwell",
        query_fields={"title": 3.0, "author": 2.0},
        filters=["year:[1900 TO 2000]"],
    ).facet(fields=["author"], mincount=1)

    results = client.search(query, document_model=Book)
    for book in results.docs:
        print(f"{book.title} by {book.author}")
```

---
<div align="center">
    Read the documentation at <a href="https://taiyoproj.github.io">taiyoproj.github.io</a>
</div>
