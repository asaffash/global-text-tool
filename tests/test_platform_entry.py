import unittest
from unittest.mock import Mock, patch

import main


class PlatformEntryTests(unittest.TestCase):
    def test_macos_runs_global_listener_by_default(self):
        mac_module = Mock()
        mac_module.run_global_listener.return_value = 0
        with patch.object(main.sys, "platform", "darwin"), patch.object(
            main.sys, "argv", ["main.py"]
        ), patch.dict("sys.modules", {"macos.global_tool": mac_module}):
            main.main()
        mac_module.run_global_listener.assert_called_once_with(main.HOTKEY)

    def test_macos_exits_nonzero_when_listener_fails(self):
        mac_module = Mock()
        mac_module.run_global_listener.return_value = 1
        with patch.object(main.sys, "platform", "darwin"), patch.object(
            main.sys, "argv", ["main.py"]
        ), patch.dict("sys.modules", {"macos.global_tool": mac_module}):
            with self.assertRaises(SystemExit) as ctx:
                main.main()
        self.assertEqual(ctx.exception.code, 1)

    def test_window_flag_opens_local_window(self):
        window = Mock()
        with patch.object(main.sys, "platform", "darwin"), patch.object(
            main.sys, "argv", ["main.py", "--window"]
        ), patch.dict("sys.modules", {"text_window": window}):
            main.main()
        window.main.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
