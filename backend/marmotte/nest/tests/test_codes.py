from marmotte.nest.utils.codes import CODE_ALPHABET
from marmotte.nest.utils.codes import hash_token
from marmotte.nest.utils.codes import make_code
from marmotte.nest.utils.codes import normalize_code
from marmotte.nest.utils.codes import normalize_nest_name


class TestCodes:
    def test_drawn_codes_only_use_the_alphabet(self) -> None:
        """A drawn code has the asked length and only signs that cannot be mistaken for one another."""
        # WHEN
        codes = [make_code(6) for _ in range(1000)]
        # THEN
        assert all(len(code) == 6 for code in codes)
        assert set("".join(codes)) <= set(CODE_ALPHABET)

    def test_typed_code_ignores_case_spaces_and_dashes(self) -> None:
        """What is typed is compared without its case, spaces or dashes."""
        # WHEN / THEN
        assert normalize_code(" abc-2 3k ") == "ABC23K"

    def test_token_is_hashed_with_sha256(self) -> None:
        """A token is kept as its SHA-256 in hexadecimal."""
        # WHEN / THEN
        assert hash_token("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"

    def test_nest_name_ignores_case_accents_and_outer_spaces(self) -> None:
        """Two ways to type the name of a nest give the same value."""
        # WHEN / THEN
        assert normalize_nest_name("  Le Térrier ") == normalize_nest_name("le terrier")
