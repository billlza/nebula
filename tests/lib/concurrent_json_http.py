from __future__ import annotations

import concurrent.futures
from dataclasses import dataclass
import json
from collections.abc import Sequence

from release_control_plane_workspace import http_request


MAX_CONCURRENT_REQUESTS = 8
MAX_BATCH_REQUESTS = 32
REQUEST_TIMEOUT_SECONDS = 20.0
RESULT_TIMEOUT_SECONDS = 30.0


class JsonResponseError(RuntimeError):
    pass


@dataclass(frozen=True)
class JsonResponse:
    status: int
    body: dict[str, object]


@dataclass(frozen=True)
class JsonPostRequest:
    path: str
    body: dict[str, object]


class ConcurrentJsonHttpClient:
    def __init__(self, host: str, port: int, bearer_token: str):
        if not isinstance(host, str) or not host:
            raise ValueError("HTTP host must be a non-empty string")
        if type(port) is not int or port < 1 or port > 65535:
            raise ValueError("HTTP port must be an integer in the range 1..65535")
        if not isinstance(bearer_token, str) or not bearer_token:
            raise ValueError("HTTP bearer token must be a non-empty string")
        self._host = host
        self._port = port
        self._bearer_token = bearer_token

    def post(self, path: str, body: dict[str, object]) -> JsonResponse:
        self._validate_path(path)
        if type(body) is not dict:
            raise TypeError("JSON request body must be an object")
        try:
            encoded_body = json.dumps(
                body,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ValueError(f"JSON request body is not serializable: {exc}") from exc

        status, response_text, _ = http_request(
            self._host,
            self._port,
            "POST",
            path,
            body=encoded_body,
            headers={
                "Authorization": f"Bearer {self._bearer_token}",
                "Content-Type": "application/json",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if not response_text:
            return JsonResponse(status=status, body={})
        try:
            response_body = json.loads(response_text)
        except json.JSONDecodeError as exc:
            raise JsonResponseError(
                f"POST {path} returned invalid JSON: {exc}"
            ) from exc
        if type(response_body) is not dict:
            raise JsonResponseError(
                f"POST {path} returned {type(response_body).__name__}; expected object"
            )
        return JsonResponse(status=status, body=response_body)

    def post_many(
        self,
        path: str,
        bodies: Sequence[dict[str, object]],
    ) -> list[JsonResponse]:
        self._validate_path(path)
        self._validate_batch_size(len(bodies))
        for index, body in enumerate(bodies):
            if type(body) is not dict:
                raise TypeError(
                    f"concurrent HTTP batch item {index} body must be an object"
                )
        requests = [JsonPostRequest(path=path, body=body) for body in bodies]
        return self.post_requests(requests)

    def post_requests(
        self,
        requests: Sequence[JsonPostRequest],
    ) -> list[JsonResponse]:
        request_count = len(requests)
        self._validate_batch_size(request_count)
        for index, request in enumerate(requests):
            if not isinstance(request, JsonPostRequest):
                raise TypeError(
                    f"concurrent HTTP batch item {index} must be JsonPostRequest"
                )
            self._validate_path(request.path)
            if type(request.body) is not dict:
                raise TypeError(
                    f"concurrent HTTP batch item {index} body must be an object"
                )

        worker_count = min(request_count, MAX_CONCURRENT_REQUESTS)
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=worker_count,
            thread_name_prefix="nebula-json-http",
        ) as pool:
            futures = [
                pool.submit(self.post, request.path, request.body)
                for request in requests
            ]
            return [
                future.result(timeout=RESULT_TIMEOUT_SECONDS) for future in futures
            ]

    @staticmethod
    def _validate_batch_size(request_count: int) -> None:
        if request_count == 0:
            raise ValueError("concurrent HTTP batch must not be empty")
        if request_count > MAX_BATCH_REQUESTS:
            raise ValueError(
                "concurrent HTTP batch exceeds the fixed request limit: "
                f"{request_count} > {MAX_BATCH_REQUESTS}"
            )

    @staticmethod
    def _validate_path(path: str) -> None:
        if (
            not isinstance(path, str)
            or not path.startswith("/")
            or any(ord(character) < 0x20 for character in path)
        ):
            raise ValueError(
                "HTTP request path must be an absolute path without control characters"
            )
