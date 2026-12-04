import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from openai import RateLimitError, AuthenticationError, APIConnectionError, InternalServerError

from ai_fallback import AIUnavailable, ParserRouter, cooldown, seconds
import report_parser
from schemas import Report
from parser_wire import compact_report
from test_rules import SYMBAT


def api_error(kind=RateLimitError, status=429, code='rate_limit_exceeded', headers=None):
    response = httpx.Response(status, request=httpx.Request('POST', 'https://api.openai.com/v1/responses'), headers=headers)
    return kind('private provider message must not be forwarded', response=response, body={'code': code})


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_quota_switches_immediately_skips_primary_and_returns_after_cooldown(self):
        now = [100.0]
        router = ParserRouter(clock=lambda: now[0])
        first = AsyncMock(side_effect=[api_error(code='insufficient_quota'), {'source': 'primary'}])
        second = AsyncMock(return_value={'source': 'reserve'})
        providers = [('openai', first), ('openai_backup', second)]
        self.assertEqual(await router.parse(providers), {'source': 'reserve'})
        self.assertEqual(await router.parse(providers), {'source': 'reserve'})
        self.assertEqual(first.await_count, 1)
        now[0] += 1801
        self.assertEqual(await router.parse(providers), {'source': 'primary'})
        self.assertEqual(second.await_count, 2)

    async def test_outage_and_connection_error_use_reserve(self):
        for exc in (api_error(InternalServerError, 503), APIConnectionError(request=httpx.Request('POST', 'https://api.openai.com'))):
            router = ParserRouter()
            reserve = AsyncMock(return_value=SYMBAT)
            result = await router.parse([('openai', AsyncMock(side_effect=exc)), ('openai_backup', reserve)])
            self.assertEqual(result, SYMBAT)
            reserve.assert_awaited_once()

    async def test_invalid_json_refusal_and_bad_credentials_are_not_bypassed(self):
        for exc in (ValueError('invalid schema/refusal'), api_error(AuthenticationError, 401)):
            backup = AsyncMock()
            with self.subTest(error=type(exc).__name__), self.assertRaises(type(exc)):
                await ParserRouter().parse([('openai', AsyncMock(side_effect=exc)), ('openai_backup', backup)])
            backup.assert_not_awaited()

    async def test_both_limited_stop_without_repeated_calls_or_raw_error(self):
        primary, backup = AsyncMock(side_effect=api_error()), AsyncMock(side_effect=api_error())
        router = ParserRouter()
        for _ in range(2):
            with self.assertRaises(AIUnavailable) as error:
                await router.parse([('openai', primary), ('openai_backup', backup)])
            self.assertNotIn('private', str(error.exception))
        self.assertEqual(primary.await_count, 1)
        self.assertEqual(backup.await_count, 1)

    async def test_unconfigured_reserve_reports_missing_connection(self):
        with self.assertRaisesRegex(AIUnavailable, 'ещё не подключён'):
            await ParserRouter().parse([('openai', AsyncMock(side_effect=api_error()))])

    def test_retry_after_and_reset_times_are_respected(self):
        self.assertEqual(cooldown(api_error(headers={'retry-after': '120'})), 120)
        self.assertEqual(cooldown(api_error(headers={'retry-after-ms': '2500'})), 2.5)
        self.assertEqual(cooldown(api_error(headers={'x-ratelimit-reset-requests': '28m48s'})), 1728)
        self.assertEqual(cooldown(api_error(code='insufficient_quota')), 1800)
        self.assertIsNone(seconds('nan'))
        self.assertEqual(seconds('1h2m3.5s'), 3723.5)

    def test_only_exhausted_dimensions_extend_pause_and_server_retry_wins(self):
        headers={'x-ratelimit-remaining-requests':'0','x-ratelimit-reset-requests':'10s',
                 'x-ratelimit-remaining-tokens':'97000','x-ratelimit-reset-tokens':'20h'}
        self.assertEqual(cooldown(api_error(headers=headers)),10)
        self.assertEqual(cooldown(api_error(headers=dict(headers,**{'x-ratelimit-remaining-requests':'48'}))),60)
        self.assertEqual(cooldown(api_error(headers=dict(headers,**{'x-ratelimit-remaining-tokens':'0'}))),72000)
        self.assertEqual(cooldown(api_error(headers=dict(headers,**{'retry-after':'120'}))),120)

    def test_positive_small_token_balance_still_honors_server_retry(self):
        exc=api_error(headers={'x-ratelimit-remaining-tokens':'716','x-ratelimit-reset-tokens':'714h'})
        exc.body={'code':'rate_limit_exceeded','type':'tokens','message':'Requested 3486. Please try again in 19h56m38.4s.'}
        self.assertAlmostEqual(cooldown(exc),71798.4)


class SharedContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_receives_same_rules_memories_and_followup_history(self):
        history = [{'role': 'user', 'content': 'Отчёт клиента'}, {'role': 'assistant', 'content': 'Что означает обозначение?'}]
        memories = [{'trigger': 'в наличии', 'rule': 'Наличные за абонемент.', 'kind': 'terminology'}]
        primary, backup = AsyncMock(side_effect=api_error()), AsyncMock(return_value=SYMBAT)
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test', 'OPENAI_BACKUP_API_KEY': 'test-reserve'}), \
             patch.object(report_parser, '_router', ParserRouter()), \
             patch.object(report_parser, 'parse_openai', new=primary), patch.object(report_parser, 'parse_backup', new=backup):
            result = await report_parser.parse_report('Ответ пользователя', history=history, memories=memories, context={'time': '09:00'})
        self.assertEqual(result, SYMBAT)
        self.assertEqual(primary.await_args.args, backup.await_args.args)
        sent = backup.await_args.args[0]
        self.assertIn('Наличные за абонемент', sent[0]['content'])
        self.assertEqual(sent[-3:-1], history)
        self.assertEqual(sent[-1]['content'], 'Ответ пользователя')

    async def test_questions_are_not_a_reason_to_switch_models(self):
        parsed = dict(SYMBAT, questions=['Уточните смысл суммы.'])
        primary, backup = AsyncMock(return_value=parsed), AsyncMock()
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test', 'OPENAI_BACKUP_API_KEY': 'test-reserve'}), \
             patch.object(report_parser, '_router', ParserRouter()), \
             patch.object(report_parser, 'parse_openai', new=primary), patch.object(report_parser, 'parse_backup', new=backup):
            result = await report_parser.parse_report('Отчёт')
        self.assertEqual(result['questions'], parsed['questions'])
        backup.assert_not_awaited()


class BackupSDKTests(unittest.IsolatedAsyncioTestCase):
    async def parse_fake(self, raw, status='completed', refusal=False):
        from openai import AsyncOpenAI
        captured = []
        def handler(request):
            self.assertEqual(request.url.path, '/v1/responses')
            captured.append(json.loads(request.content))
            content = {'type': 'refusal', 'refusal': 'Отказ'} if refusal else {'type': 'output_text', 'text': raw, 'annotations': []}
            return httpx.Response(200, json={'id': 'resp_backup', 'object': 'response', 'created_at': 1,
                'status': status, 'model': report_parser.BACKUP_MODEL, 'error': None,
                'output': [{'id': 'msg_backup', 'type': 'message', 'role': 'assistant', 'status': 'completed', 'content': [content]}]})
        async with AsyncOpenAI(api_key='test-backup', max_retries=0, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))) as sdk:
            with patch.object(report_parser, 'backup_client', return_value=sdk):
                result = await report_parser.parse_backup([{'role': 'user', 'content': 'Отчёт как данные'}])
        return result, captured[0]

    async def test_backup_sdk_uses_same_prompt_schema_and_no_tools(self):
        result, sent = await self.parse_fake(json.dumps(compact_report(SYMBAT)))
        self.assertEqual(result, Report.model_validate(SYMBAT).model_dump())
        self.assertEqual(sent['instructions'], report_parser.SYSTEM)
        self.assertEqual(sent['input'], [{'role': 'user', 'content': 'Отчёт как данные'}])
        self.assertTrue(sent['text']['format']['strict'])
        self.assertFalse(sent['store'])
        self.assertNotIn('tools', sent)

    async def test_incomplete_refused_and_wrong_types_never_reach_plan(self):
        bad=compact_report(SYMBAT)
        bad['pay']=[{'m':'cash','a':'123'}]
        for raw, status, refusal in ((json.dumps(compact_report(SYMBAT)), 'incomplete', False), ('', 'completed', True),
                                     (json.dumps(bad), 'completed', False)):
            with self.subTest(status=status, refusal=refusal), self.assertRaises(ValueError):
                await self.parse_fake(raw, status, refusal)

    async def test_two_real_sdk_clients_failover_with_same_memory_and_history(self):
        from openai import AsyncOpenAI
        sent = {}
        def primary(request):
            self.assertEqual(request.headers['authorization'], 'Bearer test-primary')
            sent['primary'] = json.loads(request.content)
            return httpx.Response(429, json={'error': {'message': 'Quota exhausted', 'type': 'insufficient_quota', 'code': 'insufficient_quota'}})
        def backup(request):
            self.assertEqual(request.headers['authorization'], 'Bearer test-backup')
            sent['backup'] = json.loads(request.content)
            return httpx.Response(200, json={'id': 'resp_backup', 'object': 'response', 'created_at': 1,
                'status': 'completed', 'model': report_parser.BACKUP_MODEL, 'error': None,
                'output': [{'id': 'msg_backup', 'type': 'message', 'role': 'assistant', 'status': 'completed',
                            'content': [{'type': 'output_text', 'text': json.dumps(compact_report(SYMBAT)), 'annotations': []}]}]})
        async with AsyncOpenAI(api_key='test-primary', max_retries=0, http_client=httpx.AsyncClient(transport=httpx.MockTransport(primary))) as first, \
                   AsyncOpenAI(api_key='test-backup', max_retries=0, http_client=httpx.AsyncClient(transport=httpx.MockTransport(backup))) as second:
            with patch.dict(os.environ, {'OPENAI_API_KEY': 'test-primary', 'OPENAI_BACKUP_API_KEY': 'test-backup'}), \
                 patch.object(report_parser, '_router', ParserRouter()), patch.object(report_parser, 'client', return_value=first), \
                 patch.object(report_parser, 'backup_client', return_value=second):
                parsed = await report_parser.parse_report('Ответ', history=[{'role': 'user', 'content': 'Отчёт'}, {'role': 'assistant', 'content': 'Уточнение?'}],
                                                          memories=[{'trigger': 'термин', 'rule': 'Пояснение абонемента', 'kind': 'terminology'}])
        self.assertEqual(parsed, Report.model_validate(SYMBAT).model_dump())
        self.assertEqual(sent['primary'], sent['backup'])

    async def test_same_key_is_not_used_as_its_own_reserve(self):
        first, second = AsyncMock(side_effect=api_error()), AsyncMock()
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'same-key', 'OPENAI_BACKUP_API_KEY': 'same-key'}), \
             patch.object(report_parser, '_router', ParserRouter()), patch.object(report_parser, 'parse_openai', new=first), \
             patch.object(report_parser, 'parse_backup', new=second):
            with self.assertRaises(AIUnavailable):
                await report_parser.parse_report('Отчёт')
        first.assert_awaited_once()
        second.assert_not_awaited()

    async def test_backup_does_not_inherit_primary_organization_headers(self):
        from openai import AsyncOpenAI
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'main', 'OPENAI_BACKUP_API_KEY': 'backup',
                                     'OPENAI_ORG_ID': 'main-org', 'OPENAI_PROJECT_ID': 'main-project',
                                     'OPENAI_BASE_URL': 'https://unused.invalid/v1'}), \
             patch.object(report_parser, '_backup_client', None):
            sdk = report_parser.backup_client()
            self.assertEqual(sdk.api_key, 'backup')
            self.assertIsNone(sdk.organization)
            self.assertIsNone(sdk.project)
            self.assertEqual(sdk.max_retries, 0)
            self.assertEqual(str(sdk.base_url), 'https://api.openai.com/v1/')
            await sdk.close()
