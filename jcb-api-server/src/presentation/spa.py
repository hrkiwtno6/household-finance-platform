from __future__ import annotations

import re
import stat

import anyio
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles


HASHED_ASSET = re.compile(r"(?:^|/)[^/]+-[A-Z0-9]{8}\.(?:js|css)$")
SCRIPT_OR_STYLE = re.compile(r"\.(?:js|css)$")
IMMUTABLE = "private, max-age=31536000, immutable"
REVALIDATE = "private, no-cache"


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope) -> Response:
        if "\x00" in path:


            raise HTTPException(status_code=404)
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            response = None
        if response is not None and response.status_code != 404:


            hashed = HASHED_ASSET.search(path) is not None and await self._is_file(path)
            response.headers["Cache-Control"] = IMMUTABLE if hashed else REVALIDATE
            return response
        if SCRIPT_OR_STYLE.search(path):


            raise HTTPException(status_code=404)
        response = await super().get_response("index.html", scope)
        response.headers["Cache-Control"] = REVALIDATE
        return response

    async def _is_file(self, path: str) -> bool:


        _, found = await anyio.to_thread.run_sync(self.lookup_path, path)
        return found is not None and stat.S_ISREG(found.st_mode)
