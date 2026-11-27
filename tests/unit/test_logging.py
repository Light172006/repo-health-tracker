import logging
import sys

import pytest

from app.logging_config import setup_logging


def test_setup_logging_configures_stdout_and_level(capsys: pytest.CaptureFixture[str]) -> None:
    setup_logging("debug")

    root_logger = logging.getLogger()
    assert root_logger.level == logging.DEBUG
    assert len(root_logger.handlers) == 1
    handler = root_logger.handlers[0]
    assert isinstance(handler, logging.StreamHandler)
    assert handler.stream is sys.stdout

    test_logger = logging.getLogger("test.logging")
    test_logger.debug("hello stdout")

    captured = capsys.readouterr()
    assert "DEBUG | test.logging | hello stdout" in captured.out
    assert captured.err == ""
