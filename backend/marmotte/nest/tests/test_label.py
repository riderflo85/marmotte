import logging
from pathlib import Path

import pytest
from django.core.management import CommandError
from django.core.management import call_command
from pytest_django import Settings

from marmotte.nest.utils.label import LABEL_CODE_FILE_NAME
from marmotte.nest.utils.label import check_label_code
from marmotte.nest.utils.label import create_label_code


@pytest.fixture
def data_dir(settings: Settings, tmp_path: Path) -> Path:
    """Give the label code a data folder of its own."""
    settings.DATA_DIR = tmp_path
    return tmp_path


class TestLabelCode:
    def test_created_code_is_accepted_however_it_is_typed(self, data_dir: Path) -> None:
        """The code that was given back opens, in lower case and with a dash too."""
        # WHEN
        code = create_label_code()
        # THEN
        assert len(code) == 10
        assert check_label_code(code)
        assert check_label_code(f"{code[:5]}-{code[5:]}".lower())
        assert not check_label_code("2222222222" if code != "2222222222" else "3333333333")

    def test_file_is_private_and_does_not_hold_the_code(self, data_dir: Path) -> None:
        """Only a hash is kept, in a file that its owner alone can read, with no temporary file left behind."""
        # WHEN
        code = create_label_code()
        # THEN
        path = data_dir / LABEL_CODE_FILE_NAME
        assert code not in path.read_text()
        assert path.stat().st_mode & 0o777 == 0o600
        assert list(data_dir.iterdir()) == [path]

    def test_existing_code_is_kept(self, data_dir: Path) -> None:
        """A second creation is refused and the first code still opens."""
        # GIVEN
        code = create_label_code()
        # WHEN / THEN
        with pytest.raises(FileExistsError):
            create_label_code()
        assert check_label_code(code)
        assert len(list(data_dir.iterdir())) == 1

    def test_replace_gives_a_new_code(self, data_dir: Path) -> None:
        """With ``replace``, the new code opens and the old one no longer does."""
        # GIVEN
        old = create_label_code()
        # WHEN
        new = create_label_code(replace=True)
        # THEN
        assert check_label_code(new)
        assert not check_label_code(old)

    def test_without_a_file_nothing_opens(self, data_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
        """With no label code yet, every code is refused and the log says why, without the code."""
        # WHEN
        with caplog.at_level(logging.WARNING):
            accepted = check_label_code("ABCDEFGHJK")
        # THEN
        assert not accepted
        assert "create_label_code" in caplog.text
        assert "ABCDEFGHJK" not in caplog.text

    @pytest.mark.parametrize("damaged", [b"pbkdf2_sha256$1000000$salt", b"\xff\xfe", b"", b"pbkdf2_sh", b"\x00" * 64])
    def test_a_damaged_file_opens_nothing(
        self, data_dir: Path, caplog: pytest.LogCaptureFixture, damaged: bytes
    ) -> None:
        """A truncated or unreadable file refuses every code, and the log says how to repair it, without its content."""
        # GIVEN
        (data_dir / LABEL_CODE_FILE_NAME).write_bytes(damaged)
        # WHEN
        accepted = check_label_code("ABCDEFGHJK")
        # THEN
        assert not accepted
        assert "create_label_code --replace" in caplog.text
        assert "salt" not in caplog.text


class TestCreateLabelCodeCommand:
    def test_prints_the_code_once_and_refuses_to_overwrite(
        self, data_dir: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The command shows the new code; run again without ``--replace``, it refuses."""
        # WHEN
        call_command("create_label_code")
        # THEN
        code = capsys.readouterr().out.split()[-1]
        assert check_label_code(code)
        with pytest.raises(CommandError, match="--replace"):
            call_command("create_label_code")
        call_command("create_label_code", "--replace")
        assert check_label_code(capsys.readouterr().out.split()[-1])
        assert not check_label_code(code)
