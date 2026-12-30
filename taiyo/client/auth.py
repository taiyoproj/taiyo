"""Authentication module for Taiyo Solr client."""

import base64
import time
from typing import Optional, Any, Union
from .base import BaseSolrClient
from pydantic import SecretStr
import httpx


class SolrAuth:
    """Base class for Solr authentication methods."""

    def apply(self, client: BaseSolrClient[Any]) -> None:
        """
        Apply authentication to the client.

        Args:
            client: The Solr client instance to apply authentication to
        """
        raise NotImplementedError


class BasicAuth(SolrAuth):
    """
    Basic HTTP authentication.
    https://solr.apache.org/guide/solr/latest/deployment-guide/basic-authentication-plugin.html

    Args:
        username: Username for authentication (str or SecretStr)
        password: Password for authentication (str or SecretStr)

    Example:
        ```python
        auth = BasicAuth("admin", "secret")
        client = SolrClient("http://localhost:8983/solr", auth=auth, collection="my_collection")
        ```
    """

    def __init__(self, username: str | SecretStr, password: str | SecretStr):
        self.username = (
            username if isinstance(username, SecretStr) else SecretStr(username)
        )
        self.password = (
            password if isinstance(password, SecretStr) else SecretStr(password)
        )

    def apply(self, client: BaseSolrClient[Any]) -> None:
        username = self.username.get_secret_value()
        password = self.password.get_secret_value()
        auth_str = base64.b64encode(f"{username}:{password}".encode()).decode()
        client.set_header("Authorization", f"Basic {auth_str}")


class BearerAuth(SolrAuth):
    """
    Bearer token authentication.
    https://solr.apache.org/guide/solr/latest/deployment-guide/jwt-authentication-plugin.html

    Args:
        token: JWT token to use (str or SecretStr)

    Example:
        ```python
        auth = BearerAuth("my-token")
        client = SolrClient("http://localhost:8983/solr", auth=auth, collection="my_collection")
        ```
    """

    def __init__(self, token: str | SecretStr):
        self.token = token if isinstance(token, SecretStr) else SecretStr(token)

    def apply(self, client: BaseSolrClient[Any]) -> None:
        client.set_header("Authorization", f"Bearer {self.token.get_secret_value()}")


class OAuth2Auth(SolrAuth):
    """
    OAuth 2.0 client credentials authentication with expiry tracking.

    For `SolrClient`, the token is fetched during initialization and automatically
    refreshed before expiration if the token endpoint returns `expires_in`.
    For `AsyncSolrClient`, token fetch is deferred until the first awaited request
    to avoid blocking the event loop in `__init__`.

    Args:
        client_id: OAuth client ID (str or SecretStr)
        client_secret: OAuth client secret (str or SecretStr)
        token_url: Token endpoint URL
        refresh_margin: Seconds before expiry to proactively refresh (default: 30.0)

    Example:
        ```python
        auth = OAuth2Auth(
            client_id="your-client-id",
            client_secret="your-client-secret",
            token_url="https://auth.example.com/token"
        )
        client = SolrClient("http://localhost:8983/solr", auth=auth)
        ```
    """

    def __init__(
        self,
        client_id: str | SecretStr,
        client_secret: str | SecretStr,
        token_url: str,
        refresh_margin: float = 30.0,
    ):
        self.client_id = (
            client_id if isinstance(client_id, SecretStr) else SecretStr(client_id)
        )
        self.client_secret = (
            client_secret
            if isinstance(client_secret, SecretStr)
            else SecretStr(client_secret)
        )
        self.token_url = token_url
        self.refresh_margin = refresh_margin
        self.access_token: Optional[SecretStr] = None
        self.expires_at: Optional[float] = None

    def _token_payload(self) -> dict[str, str]:
        return {
            "grant_type": "client_credentials",
            "client_id": self.client_id.get_secret_value(),
            "client_secret": self.client_secret.get_secret_value(),
        }

    def _store_token(self, data: dict[str, Any]) -> str:
        token: str = data["access_token"]
        self.access_token = SecretStr(token)
        expires_in = data.get("expires_in")
        if isinstance(expires_in, (int, float)):
            self.expires_at = time.monotonic() + float(expires_in)
        else:
            self.expires_at = None
        return token

    def _is_token_valid(self) -> bool:
        if self.access_token is None:
            return False
        if self.expires_at is None:
            return True
        return time.monotonic() < (self.expires_at - self.refresh_margin)

    def get_access_token(
        self,
        *,
        timeout: float = 10.0,
        verify: Union[bool, str] = True,
    ) -> str:
        """
        Fetch access token from OAuth2 server synchronously.

        Args:
            timeout: Request timeout in seconds.
            verify: SSL certificate verification option.

        Returns:
            Access token string

        Raises:
            httpx.HTTPStatusError: If token request fails
        """
        with httpx.Client(timeout=timeout, verify=verify) as http_client:
            response = http_client.post(self.token_url, data=self._token_payload())
            response.raise_for_status()
            return self._store_token(response.json())

    async def aget_access_token(
        self,
        *,
        timeout: float = 10.0,
        verify: Union[bool, str] = True,
    ) -> str:
        """
        Fetch access token from OAuth2 server asynchronously.

        Args:
            timeout: Request timeout in seconds.
            verify: SSL certificate verification option.

        Returns:
            Access token string

        Raises:
            httpx.HTTPStatusError: If token request fails
        """
        async with httpx.AsyncClient(timeout=timeout, verify=verify) as http_client:
            response = await http_client.post(
                self.token_url, data=self._token_payload()
            )
            response.raise_for_status()
            return self._store_token(response.json())

    def apply(self, client: BaseSolrClient[Any]) -> None:
        if not self._is_token_valid():
            self.get_access_token(
                timeout=getattr(client, "timeout", 10.0),
                verify=getattr(client, "verify", True),
            )
        assert self.access_token is not None
        client.set_header(
            "Authorization", f"Bearer {self.access_token.get_secret_value()}"
        )

    async def aapply(self, client: BaseSolrClient[Any]) -> None:
        if not self._is_token_valid():
            await self.aget_access_token(
                timeout=getattr(client, "timeout", 10.0),
                verify=getattr(client, "verify", True),
            )
        assert self.access_token is not None
        client.set_header(
            "Authorization", f"Bearer {self.access_token.get_secret_value()}"
        )
