"""Claude как основной ИИ: запрос, разбор ответа и переключение на шлюз. Без сети и реальных ключей."""
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ.setdefault('TS_MIN_INTERVAL', '0')
import report_parser
from ai_fallback import AIUnavailable, ParserRouter, ProviderDeclined, cooldown, retryable
from parser_wire import CompactReport, compact_report
from schemas import Report
from test_rules import SYMBAT


def claude_error(status, message='private provider message must not be forwarded', name='APIStatusError'):
    """Ошибка с теми же признаками, что у SDK anthropic (модуль и status_code), без зависимости от httpx2."""
    cls = type(name, (Exception,), {'__module__': 'anthropic._exceptions'})
    exc = cls(message)
    exc.status_code, exc.message, exc.response, exc.body = status, message, None, None
    return exc


def claude_response(text, stop_reason='end_turn'):
    return SimpleNamespace(stop_reason=stop_reason, content=[
        SimpleNamespace(type='thinking', thinking=''), SimpleNamespace(type='text', text=text)])


class FakeClaude:
    def __init__(self, response):
        self.sent = []
        async def create(**request):
            self.sent.append(request)
            return response
        self.messages = SimpleNamespace(create=create)


class ClaudeRequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_request_uses_strict_schema_cached_instructions_and_merged_messages(self):
        fake = FakeClaude(claude_response(json.dumps(compact_report(SYMBAT))))
        with patch.object(report_parser, 'claude_client', return_value=fake), \
             patch.dict(os.environ, {'CLAUDE_EFFORT': ''}):
            result = await report_parser.parse_claude([
                {'role': 'user', 'content': 'Справка'}, {'role': 'user', 'content': 'Отчёт'}])
        self.assertEqual(result, Report.model_validate(SYMBAT).model_dump())
        sent = fake.sent[0]
        self.assertEqual(sent['model'], report_parser.CLAUDE_MODEL)
        self.assertEqual(sent['system'], [{'type': 'text', 'text': report_parser.SYSTEM, 'cache_control': {'type': 'ephemeral'}}])
        self.assertEqual(sent['messages'], [{'role': 'user', 'content': 'Справка\n\nОтчёт'}])
        self.assertEqual(sent['output_config']['effort'], 'medium')
        self.assertEqual(sent['output_config']['format'], {'type': 'json_schema', 'schema': CompactReport.model_json_schema()})
        self.assertNotIn('tools', sent)
        self.assertNotIn('temperature', sent)

    async def test_effort_setting_is_limited_to_known_levels(self):
        with patch.dict(os.environ, {'CLAUDE_EFFORT': 'HIGH'}):
            self.assertEqual(report_parser.claude_effort(), 'high')
        with patch.dict(os.environ, {'CLAUDE_EFFORT': 'turbo'}):
            self.assertEqual(report_parser.claude_effort(), 'medium')

    async def test_refusal_moves_to_next_ai(self):
        fake = FakeClaude(claude_response('', stop_reason='refusal'))
        with patch.object(report_parser, 'claude_client', return_value=fake):
            with self.assertRaises(ProviderDeclined):
                await report_parser.parse_claude([{'role': 'user', 'content': 'Отчёт'}])
        self.assertTrue(retryable(ProviderDeclined('x')))

    async def test_truncated_or_invalid_answer_is_not_guessed(self):
        for response in (claude_response('{"name":', stop_reason='max_tokens'), claude_response('{"name": 5}')):
            with patch.object(report_parser, 'claude_client', return_value=FakeClaude(response)):
                with self.assertRaises(ValueError):
                    await report_parser.parse_claude([{'role': 'user', 'content': 'Отчёт'}])


class ClaudeRoutingTests(unittest.IsolatedAsyncioTestCase):
    def test_claude_errors_that_switch_to_gateway(self):
        for status in (408, 429, 500, 529, 401, 403, 404):
            self.assertTrue(retryable(claude_error(status)), status)
        self.assertTrue(retryable(claude_error(None, name='APIConnectionError')))
        self.assertTrue(retryable(claude_error(400, 'Your credit balance is too low to access the Anthropic API.')))
        self.assertFalse(retryable(claude_error(400, 'messages: invalid request')))
        self.assertEqual(cooldown(claude_error(401)), 1800.0)
        self.assertEqual(cooldown(claude_error(400, 'Your credit balance is too low')), 1800.0)

    async def test_claude_limit_falls_back_to_gateway_and_gateway_limit_spares_claude(self):
        now = [10.0]
        router = ParserRouter(clock=lambda: now[0], stop_on_rate_limit=True, rate_limit_pause=60.0,
                              shared_limit={'primary', 'backup'})
        claude = AsyncMock(side_effect=claude_error(429))
        primary, backup = AsyncMock(return_value={'source': 'alem'}), AsyncMock(return_value={'source': 'gpt-oss'})
        providers = [('claude', claude), ('primary', primary), ('backup', backup)]
        self.assertEqual(await router.parse(providers), {'source': 'alem'})
        backup.assert_not_awaited()

        # Шлюз упёрся в общий лимит: запасная модель того же ключа не пробуется, но Claude после паузы — да.
        gateway_limit = type('RateLimitError', (Exception,), {'__module__': 'openai._exceptions'})('limit')
        gateway_limit.status_code, gateway_limit.code, gateway_limit.response, gateway_limit.body = 429, 'rate_limited', None, None
        primary.side_effect = gateway_limit
        claude.side_effect = claude_error(500)
        now[0] += 120
        with self.assertRaises(AIUnavailable):
            await router.parse(providers)
        backup.assert_not_awaited()
        self.assertGreater(router.blocked_until['backup'], now[0] + 50)
        now[0] += 31
        claude.side_effect = None
        claude.return_value = {'source': 'claude'}
        self.assertEqual(await router.parse(providers), {'source': 'claude'})
        self.assertEqual(primary.await_count, 2)

    async def test_providers_order_depends_on_configured_keys(self):
        seen = []
        async def fake_parse(providers):
            seen.append([name for name, _ in providers])
            return Report.model_validate(SYMBAT).model_dump()
        env = {'ANTHROPIC_API_KEY': 'test', 'TS_API_KEY': 'test', 'CLAUDE_ENABLED': ''}
        with patch.object(report_parser, '_router', SimpleNamespace(parse=fake_parse)), \
             patch.object(report_parser, 'BACKUP_MODEL', 'alem/gpt-oss'):
            with patch.dict(os.environ, env):
                await report_parser.parse_report('Отчёт')
            with patch.dict(os.environ, {**env, 'TS_API_KEY': ''}):
                await report_parser.parse_report('Отчёт')
            with patch.dict(os.environ, {**env, 'ANTHROPIC_API_KEY': ''}):
                await report_parser.parse_report('Отчёт')
            with patch.dict(os.environ, {**env, 'ANTHROPIC_API_KEY': '', 'CLAUDE_ENABLED': '1'}):
                await report_parser.parse_report('Отчёт')
        self.assertEqual(seen, [['claude', 'primary', 'backup'], ['claude'], ['primary', 'backup'],
                                ['claude', 'primary', 'backup']])


if __name__ == '__main__':
    unittest.main()
