import json
import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from openai import (RateLimitError, AuthenticationError, APIConnectionError, InternalServerError, APIStatusError,
                    PermissionDeniedError, BadRequestError)

from ai_fallback import AIUnavailable, ParserRouter, cooldown, seconds
import report_parser
os.environ.setdefault('TS_MIN_INTERVAL','0')
from schemas import Report
from parser_wire import compact_report
from test_rules import SYMBAT


def api_error(kind=RateLimitError, status=429, code='rate_limit_exceeded', headers=None):
    response = httpx.Response(status, request=httpx.Request('POST', 'https://ts.ree.kz/api/ai/v1/chat/completions'), headers=headers)
    return kind('private provider message must not be forwarded', response=response, body={'code': code})


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_quota_switches_immediately_skips_primary_and_returns_after_cooldown(self):
        now = [100.0]
        router = ParserRouter(clock=lambda: now[0])
        first = AsyncMock(side_effect=[api_error(code='insufficient_quota'), {'source': 'primary'}])
        second = AsyncMock(return_value={'source': 'reserve'})
        providers = [('primary', first), ('backup', second)]
        self.assertEqual(await router.parse(providers), {'source': 'reserve'})
        self.assertEqual(await router.parse(providers), {'source': 'reserve'})
        self.assertEqual(first.await_count, 1)
        now[0] += 1801
        self.assertEqual(await router.parse(providers), {'source': 'primary'})
        self.assertEqual(second.await_count, 2)

    async def test_outage_and_connection_error_use_reserve(self):
        for exc in (api_error(InternalServerError, 503), APIConnectionError(request=httpx.Request('POST', 'https://ts.ree.kz'))):
            router = ParserRouter()
            reserve = AsyncMock(return_value=SYMBAT)
            result = await router.parse([('primary', AsyncMock(side_effect=exc)), ('backup', reserve)])
            self.assertEqual(result, SYMBAT)
            reserve.assert_awaited_once()

    async def test_invalid_json_refusal_and_bad_credentials_are_not_bypassed(self):
        for exc in (ValueError('invalid schema/refusal'), api_error(AuthenticationError, 401)):
            backup = AsyncMock()
            with self.subTest(error=type(exc).__name__), self.assertRaises(type(exc)):
                await ParserRouter().parse([('primary', AsyncMock(side_effect=exc)), ('backup', backup)])
            backup.assert_not_awaited()

    async def test_both_limited_stop_without_repeated_calls_or_raw_error(self):
        primary, backup = AsyncMock(side_effect=api_error()), AsyncMock(side_effect=api_error())
        router = ParserRouter()
        for _ in range(2):
            with self.assertRaises(AIUnavailable) as error:
                await router.parse([('primary', primary), ('backup', backup)])
            self.assertNotIn('private', str(error.exception))
        self.assertEqual(primary.await_count, 1)
        self.assertEqual(backup.await_count, 1)

    async def test_single_model_limit_gives_safe_message(self):
        with self.assertRaisesRegex(AIUnavailable, 'временно недоступен') as error:
            await ParserRouter().parse([('primary', AsyncMock(side_effect=api_error()))])
        self.assertNotIn('private', str(error.exception))

    async def test_shared_rate_limit_waits_instead_of_calling_backup(self):
        now=[10.0]
        router=ParserRouter(clock=lambda:now[0],stop_on_rate_limit=True)
        first,second=AsyncMock(side_effect=api_error(code='rate_limited',headers={'retry-after':'7'})),AsyncMock(return_value={'ok':1})
        with self.assertRaises(AIUnavailable) as raised:
            await router.parse([('primary',first),('backup',second)])
        second.assert_not_awaited()
        self.assertEqual(int(raised.exception.retry_after),7)
        with self.assertRaises(AIUnavailable):
            await router.parse([('primary',first),('backup',second)])
        first.assert_awaited_once()
        now[0]+=8
        first.side_effect=None;first.return_value={'ok':2}
        self.assertEqual(await router.parse([('primary',first),('backup',second)]),{'ok':2})

    async def test_repeated_rate_limit_backs_off_to_minute_then_doubles_and_resets_on_success(self):
        now=[10.0]
        router=ParserRouter(clock=lambda:now[0],stop_on_rate_limit=True,rate_limit_pause=60.0)
        failing=AsyncMock(side_effect=api_error(code='rate_limited',headers={'retry-after':'2'}))
        waits=[]
        for _ in range(4):
            with self.assertRaises(AIUnavailable) as raised:
                await router.parse([('primary',failing)])
            waits.append(int(raised.exception.retry_after))
            now[0]+=waits[-1]+1
        self.assertEqual(waits,[60,120,240,300])
        failing.side_effect=None;failing.return_value={'ok':1}
        self.assertEqual(await router.parse([('primary',failing)]),{'ok':1})
        failing.side_effect=api_error(code='rate_limited',headers={'retry-after':'2'})
        with self.assertRaises(AIUnavailable) as raised:
            await router.parse([('primary',failing)])
        self.assertEqual(int(raised.exception.retry_after),60)

    async def test_pacer_runs_ai_requests_one_at_a_time_with_min_interval(self):
        import asyncio
        pacer=report_parser.RequestPacer()
        active=[];peak=[0];starts=[]
        async def call():
            async with pacer.slot():
                active.append(1);peak[0]=max(peak[0],len(active));starts.append(asyncio.get_running_loop().time())
                await asyncio.sleep(0.01);active.pop()
        with patch.dict(os.environ,{'TS_MIN_INTERVAL':'0.05'}):
            await asyncio.gather(*(call() for _ in range(4)))
        self.assertEqual(peak[0],1)
        self.assertTrue(all(b-a>=0.045 for a,b in zip(starts,starts[1:])),starts)

    async def test_gateway_balance_budget_and_model_errors_switch_to_backup_and_pause_primary(self):
        for status, code, kind in ((402, 'insufficient_balance', APIStatusError), (503, 'budget_exhausted', InternalServerError),
                                   (403, 'model_not_allowed', PermissionDeniedError)):
            with self.subTest(code=code):
                now = [10.0]
                router = ParserRouter(clock=lambda: now[0])
                first, second = AsyncMock(side_effect=api_error(kind, status, code)), AsyncMock(return_value={'ok': 1})
                providers = [('primary', first), ('backup', second)]
                self.assertEqual(await router.parse(providers), {'ok': 1})
                self.assertEqual(await router.parse(providers), {'ok': 1})
                self.assertEqual(first.await_count, 1)
                now[0] += 1801
                await router.parse(providers)
                self.assertEqual(first.await_count, 2)

    async def test_gateway_rate_limit_uses_retry_after_until_midnight(self):
        self.assertEqual(cooldown(api_error(code='rate_limited', headers={'retry-after': '5400'})), 5400)

    async def test_bad_request_and_invalid_key_still_not_bypassed(self):
        for status, code, kind in ((400, 'bad_request', BadRequestError), (401, 'invalid_api_key', AuthenticationError)):
            backup = AsyncMock()
            with self.subTest(code=code), self.assertRaises(kind):
                await ParserRouter().parse([('primary', AsyncMock(side_effect=api_error(kind, status, code))), ('backup', backup)])
            backup.assert_not_awaited()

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
        with patch.dict(os.environ, {'TS_API_KEY': 'test'}), \
             patch.object(report_parser, '_router', ParserRouter()), \
             patch.object(report_parser, 'BACKUP_MODEL', 'reserve-model'), \
             patch.object(report_parser, 'parse_primary', new=primary), patch.object(report_parser, 'parse_backup', new=backup):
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
        with patch.dict(os.environ, {'TS_API_KEY': 'test'}), \
             patch.object(report_parser, '_router', ParserRouter()), \
             patch.object(report_parser, 'BACKUP_MODEL', 'reserve-model'), \
             patch.object(report_parser, 'parse_primary', new=primary), patch.object(report_parser, 'parse_backup', new=backup):
            result = await report_parser.parse_report('Отчёт')
        self.assertEqual(result['questions'], parsed['questions'])
        backup.assert_not_awaited()


def completion(raw, finish='stop', model=None):
    return {'id': 'chatcmpl-test', 'object': 'chat.completion', 'created': 1, 'model': model or report_parser.MODEL,
            'choices': [{'index': 0, 'finish_reason': finish, 'message': {'role': 'assistant', 'content': raw}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 10, 'total_tokens': 20, 'cost_coins': 1}}


class BackupSDKTests(unittest.IsolatedAsyncioTestCase):
    async def test_backup_model_uses_same_prompt_schema_and_no_tools(self):
        from openai import AsyncOpenAI
        captured = []
        def handler(request):
            self.assertEqual(request.url.path, '/api/ai/v1/chat/completions')
            captured.append(json.loads(request.content))
            return httpx.Response(200, json=completion(json.dumps(compact_report(SYMBAT)), model='reserve-model'))
        async with AsyncOpenAI(api_key='test', base_url=report_parser.BASE_URL, max_retries=0,
                               http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))) as sdk:
            with patch.object(report_parser, 'client', return_value=sdk), patch.object(report_parser, 'BACKUP_MODEL', 'reserve-model'):
                result = await report_parser.parse_backup([{'role': 'user', 'content': 'Отчёт как данные'}])
        self.assertEqual(result, Report.model_validate(SYMBAT).model_dump())
        sent = captured[0]
        self.assertEqual(sent['model'], 'reserve-model')
        self.assertEqual(sent['messages'], [{'role': 'system', 'content': report_parser.SYSTEM_PROMPT},
                                            {'role': 'user', 'content': 'Отчёт как данные'}])
        self.assertNotIn('tools', sent)

    async def test_failover_between_models_of_one_key_keeps_memory_and_history(self):
        from openai import AsyncOpenAI
        sent = []
        def handler(request):
            self.assertEqual(request.headers['authorization'], 'Bearer test-key')
            body = json.loads(request.content)
            sent.append(body)
            if body['model'] == report_parser.MODEL:
                return httpx.Response(402, json={'error': {'message': 'Не хватает монет', 'type': 'error', 'code': 'insufficient_balance'}})
            return httpx.Response(200, json=completion(json.dumps(compact_report(SYMBAT)), model=body['model']))
        async with AsyncOpenAI(api_key='test-key', base_url=report_parser.BASE_URL, max_retries=0,
                               http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler))) as sdk:
            with patch.dict(os.environ, {'TS_API_KEY': 'test-key'}), patch.object(report_parser, '_router', ParserRouter()), \
                 patch.object(report_parser, 'client', return_value=sdk), patch.object(report_parser, 'BACKUP_MODEL', 'reserve-model'):
                parsed = await report_parser.parse_report('Ответ', history=[{'role': 'user', 'content': 'Отчёт'}, {'role': 'assistant', 'content': 'Уточнение?'}],
                                                          memories=[{'trigger': 'термин', 'rule': 'Пояснение абонемента', 'kind': 'terminology'}])
        self.assertEqual(parsed, Report.model_validate(SYMBAT).model_dump())
        self.assertEqual([m['model'] for m in sent], [report_parser.MODEL, 'reserve-model'])
        self.assertEqual(sent[0]['messages'], sent[1]['messages'])
        self.assertIn('Пояснение абонемента', sent[1]['messages'][1]['content'])

    async def test_same_model_is_not_used_as_its_own_reserve(self):
        first, second = AsyncMock(side_effect=api_error()), AsyncMock()
        with patch.dict(os.environ, {'TS_API_KEY': 'k'}), patch.object(report_parser, 'BACKUP_MODEL', report_parser.MODEL), \
             patch.object(report_parser, '_router', ParserRouter()), patch.object(report_parser, 'parse_primary', new=first), \
             patch.object(report_parser, 'parse_backup', new=second):
            with self.assertRaises(AIUnavailable):
                await report_parser.parse_report('Отчёт')
        first.assert_awaited_once()
        second.assert_not_awaited()

    async def test_client_points_to_gateway_and_ignores_openai_environment(self):
        with patch.dict(os.environ, {'TS_API_KEY': 'ts-key', 'TS_BASE_URL': '', 'OPENAI_API_KEY': 'must-not-be-used',
                                     'OPENAI_ORG_ID': 'org', 'OPENAI_PROJECT_ID': 'project',
                                     'OPENAI_BASE_URL': 'https://unused.invalid/v1'}), \
             patch.object(report_parser, '_client', None):
            sdk = report_parser.client()
            self.assertEqual(sdk.api_key, 'ts-key')
            self.assertIsNone(sdk.organization)
            self.assertIsNone(sdk.project)
            self.assertEqual(sdk.max_retries, 0)
            self.assertEqual(str(sdk.base_url), 'https://ts.ree.kz/api/ai/v1/')
            await sdk.close()
