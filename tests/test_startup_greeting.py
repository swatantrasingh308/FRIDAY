"""Exercise the launch turn without a live API key or audio stream."""

import unittest
from unittest.mock import AsyncMock, Mock, patch

from actions import web_search
from main import FridayLive


class StartupGreetingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.friday = FridayLive.__new__(FridayLive)
        self.friday._startup_handled = False
        self.friday._awake = True
        self.friday.ui = Mock()
        self.friday.ui._win.isVisible.return_value = True
        self.friday.session = Mock(send_client_content=AsyncMock())
        self.enabled = self.enterContext(patch("main.get_brief_enabled", return_value=True))

    async def test_greeting_only_once_even_after_reconnect(self):
        send = self.friday.session.send_client_content
        with patch.object(web_search, "_news") as news:
            await self.friday._send_startup_greeting()
            send.assert_awaited_once()
            self.assertTrue(send.await_args.kwargs["turn_complete"])
            turn = send.await_args.kwargs["turns"]
            self.assertEqual(turn["role"], "user")
            self.assertEqual(len(turn["parts"]), 1)
            text = turn["parts"][0]["text"]
            self.assertTrue(text.startswith("[STARTUP_GREETING]"))
            self.assertEqual(text.splitlines()[-1], "Hello Swat, what's up for today? How can I help you?")
            self.assertNotRegex(text.lower(), r"news|headline|briefing|summary")
            self.friday.session = Mock(send_client_content=AsyncMock())
            await self.friday._send_startup_greeting()
            self.friday.session.send_client_content.assert_not_called()
            self.friday.ui.show_content.assert_not_called()
            news.assert_not_called()

    async def test_quiet_launch_stays_quiet_after_reconnect(self):
        for awake, visible, enabled in [(False, True, True), (True, False, True), (True, True, False)]:
            with self.subTest(awake=awake, visible=visible, enabled=enabled):
                self.friday._startup_handled = False
                self.friday._awake = awake
                self.friday.ui._win.isVisible.return_value = visible
                self.enabled.return_value = enabled
                await self.friday._send_startup_greeting()
                self.friday._awake = True
                self.friday.ui._win.isVisible.return_value = True
                self.enabled.return_value = True
                await self.friday._send_startup_greeting()
                self.friday.session.send_client_content.assert_not_called()

    def test_news_is_still_available_on_request(self):
        with patch.object(web_search, "_news", return_value="Headlines") as news:
            result = web_search.web_search({"query": "world news", "mode": "news"})
            news.assert_called_once_with("world news")
            self.assertEqual(result, "Headlines")
