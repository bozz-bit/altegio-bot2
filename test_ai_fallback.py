import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from openai import RateLimitError, AuthenticationError, APIConnectionError, InternalServerError

from ai_fallback import AIUnavailable, ParserRouter, cooldown, seconds
import report_parser
from schemas import Report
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
        providers = [('openai', first), ('claude', second)]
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
            result = await router.parse([('openai', AsyncMock(side_effect=exc)), ('claude', reserve)])
            self.assertEqual(result, SYMBAT)
            reserve.assert_awaited_once()

    async def test_invalid_json_refusal_and_bad_credentials_are_not_bypassed(self):
        for exc in (ValueError('invalid schema/refusal'), api_error(AuthenticationError, 401)):
            backup = AsyncMock()
            with self.subTest(error=type(exc).__name__), self.assertRaises(type(exc)):
                await ParserRouter().parse([('openai', AsyncMock(side_effect=exc)), ('claude', backup)])
            backup.assert_not_awaited()

    async def test_both_limited_stop_without_repeated_calls_or_raw_error(self):
        primary, backup = AsyncMock(side_effect=api_error()), AsyncMock(side_effect=api_error())
        router = ParserRouter()
        for _ in range(2):
            with self.assertRaises(AIUnavailable) as error:
                await router.parse([('openai', primary), ('claude', backup)])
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


class SharedContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_receives_same_rules_memories_and_followup_history(self):
        history = [{'role': 'user', 'content': 'Отчёт клиента'}, {'role': 'assistant', 'content': 'Что означает обозначение?'}]
        memories = [{'trigger': 'в наличии', 'rule': 'Наличные за абонемент.', 'kind': 'terminology'}]
        primary, backup = AsyncMock(side_effect=api_error()), AsyncMock(return_value=SYMBAT)
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test', 'ANTHROPIC_API_KEY': 'test-reserve'}), \
             patch.object(report_parser, '_router', ParserRouter()), \
             patch.object(report_parser, 'parse_openai', new=primary), patch.object(report_parser, 'parse_claude', new=backup):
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
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'test', 'ANTHROPIC_API_KEY': 'test-reserve'}), \
             patch.object(report_parser, '_router', ParserRouter()), \
             patch.object(report_parser, 'parse_openai', new=primary), patch.object(report_parser, 'parse_claude', new=backup):
            result = await report_parser.parse_report('Отчёт')
        self.assertEqual(result['questions'], parsed['questions'])
        backup.assert_not_awaited()


class ClaudeSDKTests(unittest.IsolatedAsyncioTestCase):
    async def parse_fake(self, raw, reason='end_turn'):
        import httpx2
        from anthropic import AsyncAnthropic
        captured = []
        def handler(request):
            self.assertEqual(request.url.path, '/v1/messages')
            captured.append(json.loads(request.content))
            return httpx2.Response(200, json={'id': 'msg_test', 'type': 'message', 'role': 'assistant',
                'model': report_parser.CLAUDE_MODEL, 'content': [{'type': 'text', 'text': raw}],
                'stop_reason': reason, 'stop_sequence': None, 'usage': {'input_tokens': 100, 'output_tokens': 100}})
        async with AsyncAnthropic(api_key='test-only', max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))) as client:
            with patch.object(report_parser, 'claude_client', return_value=client):
                result = await report_parser.parse_claude([{'role': 'user', 'content': 'Отчёт как данные'}])
        return result, captured[0]

    async def test_real_sdk_uses_exact_shared_prompt_and_strict_report(self):
        result, sent = await self.parse_fake(json.dumps(SYMBAT, ensure_ascii=False))
        self.assertEqual(result, Report.model_validate(SYMBAT).model_dump())
        self.assertEqual(sent['system'], report_parser.SYSTEM)
        self.assertEqual(sent['messages'], [{'role': 'user', 'content': 'Отчёт как данные'}])
        self.assertEqual(sent['output_config']['format']['type'], 'json_schema')
        self.assertFalse(sent['output_config']['format']['schema']['additionalProperties'])
        self.assertNotIn('tools', sent)

    async def test_incomplete_refused_and_wrong_types_never_reach_plan(self):
        for raw, reason in ((json.dumps(SYMBAT), 'max_tokens'), (json.dumps(SYMBAT), 'refusal'),
                            (json.dumps(dict(SYMBAT, deposit_used='123')), 'end_turn')):
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                await self.parse_fake(raw, reason)

    async def test_end_to_end_sdk_failover_preserves_schema_and_history(self):
        import httpx2
        from openai import AsyncOpenAI
        from anthropic import AsyncAnthropic
        sent = {}
        def primary(request):
            sent['openai'] = json.loads(request.content)
            return httpx.Response(429, json={'error': {'message': 'Quota exhausted', 'type': 'insufficient_quota', 'code': 'insufficient_quota'}})
        def reserve(request):
            sent['claude'] = json.loads(request.content)
            return httpx2.Response(200, json={'id': 'msg_test', 'type': 'message', 'role': 'assistant',
                'model': report_parser.CLAUDE_MODEL, 'content': [{'type': 'text', 'text': json.dumps(SYMBAT)}],
                'stop_reason': 'end_turn', 'stop_sequence': None, 'usage': {'input_tokens': 100, 'output_tokens': 100}})
        async with AsyncOpenAI(api_key='test-primary', max_retries=0, http_client=httpx.AsyncClient(transport=httpx.MockTransport(primary))) as first, \
                   AsyncAnthropic(api_key='test-reserve', max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(reserve))) as second:
            with patch.dict(os.environ, {'OPENAI_API_KEY': 'test', 'ANTHROPIC_API_KEY': 'reserve'}), \
                 patch.object(report_parser, '_router', ParserRouter()), patch.object(report_parser, 'client', return_value=first), \
                 patch.object(report_parser, 'claude_client', return_value=second):
                parsed = await report_parser.parse_report('Ответ', history=[{'role': 'user', 'content': 'Отчёт'}, {'role': 'assistant', 'content': 'Уточнение?'}],
                                                          memories=[{'trigger': 'термин', 'rule': 'Пояснение абонемента', 'kind': 'terminology'}])
        self.assertEqual(parsed, Report.model_validate(SYMBAT).model_dump())
        self.assertEqual(sent['openai']['instructions'], sent['claude']['system'])
        self.assertEqual(sent['openai']['input'], sent['claude']['messages'])

    async def test_real_claude_rate_limit_is_handled_by_router(self):
        import httpx2
        from anthropic import AsyncAnthropic
        def handler(request):
            return httpx2.Response(429, headers={'retry-after': '90'}, json={'type': 'error', 'error': {'type': 'rate_limit_error', 'message': 'limited'}})
        async with AsyncAnthropic(api_key='test', max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))) as client:
            with patch.object(report_parser, 'claude_client', return_value=client):
                router = ParserRouter(clock=lambda: 100)
                with self.assertRaises(AIUnavailable):
                    await router.parse([('claude', lambda: report_parser.parse_claude([{'role': 'user', 'content': 'Отчёт'}]))])
                self.assertEqual(router.blocked_until['claude'], 190)
