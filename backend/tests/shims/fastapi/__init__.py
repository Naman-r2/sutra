"""Test-only stand-in for FastAPI, built on Starlette, for machines where
FastAPI is not installed. The real app uses the real FastAPI."""
import inspect
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class FastAPI(Starlette):
    def __init__(self, title=""):
        super().__init__()
        self.add_exception_handler(HTTPException, lambda r, e: JSONResponse({"detail": e.detail}, status_code=e.status_code))

    def _add(self, method, path):
        def deco(fn):
            wants_request = bool(inspect.signature(fn).parameters)

            async def endpoint(request):
                out = await (fn(request) if wants_request else fn())
                return out if isinstance(out, Response) else JSONResponse(out)
            self.add_route(path, endpoint, methods=[method])
            return fn
        return deco

    def get(self, path): return self._add("GET", path)
    def post(self, path): return self._add("POST", path)
    def put(self, path): return self._add("PUT", path)
    def delete(self, path): return self._add("DELETE", path)
