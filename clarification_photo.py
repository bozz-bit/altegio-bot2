"""Nearby group photos are evidence for the owner, never AI input or payment authority."""
import asyncio
import re


def payment_question(text):
    text = (text or '').casefold().replace('ё', 'е')
    return bool(re.search(r'способ.{0,35}оплат|как\s+оплат|оплат.{0,60}(?:налич|перевод|карт)|(?:налич|перевод).{0,60}(?:или|либо)', text))


class ClarificationPhotos:
    def __init__(self, inbox, tz):
        self.inbox, self.tz, self.client = inbox, tz, None

    async def nearest(self, case):
        if not self.client or not case.get('watch_id'):
            return None
        row = self.inbox.db.execute(
            'SELECT group_id,message_id FROM watch_reports WHERE id=? AND owner=? AND location=?',
            (case['watch_id'], case['owner'], case['location'])).fetchone()
        if not row or not self.inbox.in_scope(case['owner'], row[0], case['location']):
            return None
        active = self.inbox.db.execute('''SELECT 1 FROM watch_groups g JOIN watch_settings s ON s.owner=g.owner
            WHERE g.group_id=? AND g.owner=? AND g.location=? AND g.enabled=1 AND s.enabled=1''',
            (row[0], case['owner'], case['location'])).fetchone()
        if not active:
            return None
        async with asyncio.timeout(20):
            return await self._nearest(*row)

    async def _nearest(self, group, source_id):
        from telethon.tl.types import InputMessagesFilterPhotos
        client = self.client
        source = await client.get_messages(group, ids=source_id)
        if not source or not source.date:
            return None
        candidates = [source] if source.photo else []
        for reverse in (False, True):
            async for message in client.iter_messages(group, offset_id=source_id, reverse=reverse,
                    limit=10, filter=InputMessagesFilterPhotos()):
                if message.photo and message.date and message.date.astimezone(self.tz).date() == source.date.astimezone(self.tz).date():
                    candidates.append(message)
        if not candidates:
            return None
        album = [m for m in candidates if getattr(source, 'grouped_id', None) and getattr(m, 'grouped_id', None) == source.grouped_id]
        nearest = min(album or candidates, key=lambda m: (abs((m.date-source.date).total_seconds()), abs(m.id-source_id), m.id))
        # A distant photo may belong to a completely different client's report.
        if not album and abs((nearest.date-source.date).total_seconds()) > 300:
            return None
        selected = [m for m in candidates if getattr(nearest, 'grouped_id', None) and getattr(m, 'grouped_id', None) == nearest.grouped_id] or [nearest]
        result = []
        for photo in sorted(selected, key=lambda m: m.id)[:10]:
            if photo.file and photo.file.size and photo.file.size > 10_000_000:
                continue
            data = await client.download_media(photo, file=bytes)
            if data and len(data) <= 10_000_000:
                result.append((data, photo.date.astimezone(self.tz).strftime('%d.%m.%Y %H:%M')))
        return result or None
