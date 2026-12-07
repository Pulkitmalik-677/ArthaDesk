import asyncio
from fastapi.responses import Response
from starlette.requests import Request
from pattern_intelligence.api import prevent_stale_workspace


def test_workspace_responses_do_not_silently_cache_old_code_or_data():
    async def next_response(request):
        return Response('ok')
    request=Request({"type":"http","path":"/","headers":[],"method":"GET","scheme":"http","server":("localhost",8035)})
    result = asyncio.run(prevent_stale_workspace(request, next_response))
    assert result.headers['cache-control']=='no-store'
    assert result.body==b'ok'
