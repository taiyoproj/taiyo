from pydantic import Field, computed_field
from typing import Optional, List
from taiyo.params.mixins.base import ParamsMixin


class DenseVectorSearchParamsMixin(ParamsMixin):
    field: str = Field(
        ..., alias="f", description="DenseVectorField to search in. Required."
    )
    pre_filter: Optional[List[str]] = Field(
        default=None,
        alias="preFilter",
        description="Explicit list of pre-filter query strings.",
    )
    include_tags: Optional[List[str]] = Field(
        default=None,
        alias="includeTags",
        description="Only fq filters with these tags are considered for implicit pre-filtering.",
    )
    exclude_tags: Optional[List[str]] = Field(
        default=None,
        alias="excludeTags",
        description="fq filters with these tags are excluded from implicit pre-filtering.",
    )

    @staticmethod
    def _format_local_param_value(value: str) -> str:
        """Quote a Solr local-param value only if it contains whitespace or special delimiters."""
        if any(ch in value for ch in (" ", "\t", "\n", "'", '"', "}")):
            escaped = value.replace("\\", "\\\\").replace("'", "\\'")
            return f"'{escaped}'"
        return value

    @computed_field
    def vector_search_params(self) -> str:
        res: list[str] = [f"f={self._format_local_param_value(self.field)}"]
        if self.pre_filter:
            for pf in self.pre_filter:
                res.append(f"preFilter={self._format_local_param_value(pf)}")
        if self.include_tags:
            for tag in self.include_tags:
                res.append(f"includeTags={self._format_local_param_value(tag)}")
        if self.exclude_tags:
            for tag in self.exclude_tags:
                res.append(f"excludeTags={self._format_local_param_value(tag)}")
        return " ".join(res)

    @classmethod
    def get_mixin_keys(cls) -> List[str]:
        return list(DenseVectorSearchParamsMixin.model_computed_fields.keys()) + list(
            DenseVectorSearchParamsMixin.__annotations__.keys()
        )
