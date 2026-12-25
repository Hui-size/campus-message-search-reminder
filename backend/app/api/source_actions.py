"""Shared message-source endpoints for memory and persistent workspaces."""
import asyncio
from uuid import UUID


def register_source_actions(router, auth, body, ok, *, persistent=False):
    async def call(fn, *args):
        if persistent:
            return ok(await asyncio.to_thread(fn, *args))
        return ok(fn(*args))

    @router.patch("/message-sources/{source_id}")
    async def rename_source(source_id: UUID, kb_id: UUID, data=body("RenameSource"), w=auth):
        return await call(w.rename_source, str(kb_id), str(source_id), data["name"].strip())

    @router.delete("/message-sources/{source_id}/messages")
    async def clear_source(source_id: UUID, kb_id: UUID, w=auth):
        return await call(w.purge_source, str(kb_id), str(source_id), False)

    @router.delete("/message-sources/{source_id}")
    async def delete_source(source_id: UUID, kb_id: UUID, w=auth):
        return await call(w.purge_source, str(kb_id), str(source_id), True)
