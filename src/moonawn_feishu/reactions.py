"""Ordered cosmetic hooks, isolated from agent admission and final delivery."""
import asyncio
import logging

logger = logging.getLogger(__name__)


class ProcessingReactions:
    def __init__(self, *, limit=64):
        self.limit = limit
        self.pending = {}
        self.completing = set()
        self.skipped = 0

    async def _call(self, callback):
        try:
            await callback()
        except Exception:
            # No exception payload: SDK errors may include private identifiers.
            logger.warning('Cosmetic processing indicator unavailable')

    def start(self, key, callback):
        if not key or key in self.pending:
            return
        if len(self.pending) >= self.limit:
            self.skipped += 1
            return
        self.pending[key] = asyncio.create_task(self._call(callback))

    def complete(self, key, callback):
        if not key or key in self.completing:
            return
        previous = self.pending.get(key)
        if previous is None and len(self.pending) >= self.limit:
            self.skipped += 1
            return
        self.completing.add(key)

        async def finish():
            try:
                # A late start ACK must be removed before a failure badge is
                # added. Never cancel an in-flight SDK write on task completion.
                if previous is not None:
                    await previous
                await self._call(callback)
            finally:
                self.pending.pop(key, None)
                self.completing.discard(key)

        self.pending[key] = asyncio.create_task(finish())

    async def close(self):
        if self.pending:
            await asyncio.gather(*tuple(self.pending.values()), return_exceptions=True)
        self.pending.clear()
        self.completing.clear()
