from rply import LexerGenerator
import regex as re

# Haskell's string literals (megaparsec ``charLiteral``) may contain raw
# newlines and tabs (plutus-conformance builtin/parser/string/string-07).
TEXT_REGEX = re.compile(r'"(([^"]|(?<!\\)(\\\\)*\\")*(?<!\\)(\\\\)*)"')


def strip_comments(s: str):
    # find all occurrences of -- outside of strings and remove everything after it until the end of the line

    changed = True
    while changed:
        all_strings = [x for x in re.finditer(TEXT_REGEX, s)]
        all_comments = reversed(
            list(
                re.finditer(
                    r"--[^\n]*$", s, flags=re.RegexFlag.MULTILINE, overlapped=True
                )
            )
        )
        changed = False
        for comment in all_comments:
            # check if the comment is inside a string
            inside_string = False
            for string in all_strings:
                if string.start() < comment.start() < string.end():
                    inside_string = True
                    break
            if not inside_string:
                # remove the comment
                s = s[: comment.start()] + s[comment.end() :]
                changed = True
                break

    return s


TOKENS = {
    "PROGRAM": r"\bprogram\b",
    "LAMBDA": r"\blam\b",
    "FORCE": r"\bforce\b",
    "DELAY": r"\bdelay\b",
    "BUILTIN": r"\bbuiltin\b",
    "CON": r"\bcon\b",
    "ERROR": r"\berror\b",
    "CONSTRT": r"\bconstr\b",
    "CASE": r"\bcase\b",
    "PAREN_OPEN": r"\(",
    "PAREN_CLOSE": r"\)",
    "BRACK_OPEN": r"\[",
    "BRACK_CLOSE": r"\]",
    # there may be an escaped " inside the string (marked by an uneven number of \ before it)
    # the " at the end must be preceded by an even number of \ -- it is not escaped
    "TEXT": TEXT_REGEX.pattern,
    "COMMA": r",",
    "DOT": r"\.",
    # Lex.decimal / Lex.signed: ASCII digits only (Python's \d also matches
    # other Unicode digits, which plutus-core rejects).
    "NUMBER": r"[-\+]?[0-9]+\b",
    "BOOL": r"\b(True|False)\b",
    "I": r"\bI\b",
    "B": r"\bB\b",
    "LIST": r"\bList\b",
    "MAP": r"\bMap\b",
    "CONSTR": r"\bConstr\b",
    "HEX_BLS_G1": r"\b0[Xx][0-9abcdefABCDEF]{96}\b",
    "HEX_BLS_G2": r"\b0[Xx][0-9abcdefABCDEF]{192}\b",
    "HEX": r"#([0-9abcdefABCDEF][0-9abcdefABCDEF])*",
    # Haskell UPLC output uses hyphenated names like x-0, f-1, j_1-0.
    # Allow hyphens within identifiers (but not at the start).
    "NAME_NON_SPECIAL": r"[\w_~'][\w\d_~'!#-]*",
}


class Lexer:
    def __init__(self):
        self.lexer = LexerGenerator()

    def _add_tokens(self):
        for k, v in TOKENS.items():
            self.lexer.add(k, v)
        self.lexer.ignore(r"\s+")

    def get_lexer(self):
        self._add_tokens()
        return self.lexer.build()
